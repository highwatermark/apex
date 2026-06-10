"""APEX-1 Alpaca Execution Layer — order placement, position management, safety limits.

All market data comes from Alpaca (no external vendors). Option chains are
enumerated from the contracts endpoint (open interest + EOD close) and priced
with real-time OPRA quotes (Algo Trader Plus); greeks/IV are computed locally via
tools.blackscholes. If a live quote is unavailable the EOD close is used as a
clearly-flagged fallback.
"""

import os
import re
import sqlite3
import logging
from datetime import datetime, timedelta
from pathlib import Path

from alpaca.trading.client import TradingClient
from alpaca.trading.requests import LimitOrderRequest, GetOptionContractsRequest
from alpaca.trading.enums import OrderSide, TimeInForce, OrderType
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.historical.option import OptionHistoricalDataClient
from alpaca.data.requests import StockLatestTradeRequest, OptionLatestQuoteRequest
from dotenv import load_dotenv

from config import (
    MAX_LIVE_POSITION_USD,
    MAX_PAPER_POSITION_USD,
    MIN_DTE,
    ALLOWED_DIRECTIONS,
    MAX_OPEN_POSITIONS,
    DAILY_DRAWDOWN_LIMIT_PCT,
    RISK_FRACTION,
    MIN_CONTRACTS,
    MAX_CONTRACTS,
    STOP_LOSS_PCT,
    RISK_FREE_RATE,
)
from tools.blackscholes import call_delta, implied_vol_call

# OCC symbol format: 1-6 uppercase letters + 6-digit date (YYMMDD) + C/P + 8-digit strike
# e.g. SPY260327C00655000
_OCC_PATTERN = re.compile(r'^[A-Z]{1,6}\d{6}[CP]\d{8}$')

load_dotenv(Path(__file__).parent.parent / ".env")

logger = logging.getLogger("apex")

DB_PATH = Path(__file__).parent.parent / "db" / "trades.db"

_data_client = None
_option_data_client = None


def _get_client(is_paper: bool = True) -> TradingClient:
    """Get Alpaca trading client. Forces paper if LIVE_TRADING_ENABLED != true."""
    if not os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true":
        is_paper = True
    return TradingClient(
        api_key=os.getenv("ALPACA_API_KEY"),
        secret_key=os.getenv("ALPACA_SECRET_KEY"),
        paper=is_paper,
    )


def _get_data_client() -> StockHistoricalDataClient:
    """Get (cached) Alpaca market-data client. Market data is account-agnostic."""
    global _data_client
    if _data_client is None:
        _data_client = StockHistoricalDataClient(
            api_key=os.getenv("ALPACA_API_KEY"),
            secret_key=os.getenv("ALPACA_SECRET_KEY"),
        )
    return _data_client


def _get_option_data_client() -> OptionHistoricalDataClient:
    """Get (cached) Alpaca option market-data client for real-time OPRA quotes."""
    global _option_data_client
    if _option_data_client is None:
        _option_data_client = OptionHistoricalDataClient(
            api_key=os.getenv("ALPACA_API_KEY"),
            secret_key=os.getenv("ALPACA_SECRET_KEY"),
        )
    return _option_data_client


def _fetch_option_quotes(symbols: list) -> dict:
    """Batch-fetch latest option quotes (real-time OPRA on Algo Trader Plus).

    Returns {symbol: {"bid": float, "ask": float}} for symbols with a usable
    two-sided quote. Empty dict on failure (caller falls back to EOD close).
    """
    if not symbols:
        return {}
    try:
        client = _get_option_data_client()
        req = OptionLatestQuoteRequest(symbol_or_symbols=symbols)
        raw = client.get_option_latest_quote(req)
        quotes = {}
        for sym, q in raw.items():
            bid = float(getattr(q, "bid_price", 0) or 0)
            ask = float(getattr(q, "ask_price", 0) or 0)
            if bid > 0 and ask > 0 and ask >= bid:
                quotes[sym] = {"bid": bid, "ask": ask}
        return quotes
    except Exception as e:
        logger.warning(f"Option quote fetch failed ({len(symbols)} symbols): {e}")
        return {}


def get_spot_price(ticker: str) -> float:
    """Return the latest trade price for an underlying via Alpaca. 0.0 on failure."""
    try:
        client = _get_data_client()
        req = StockLatestTradeRequest(symbol_or_symbols=ticker)
        trade = client.get_stock_latest_trade(req)
        return float(trade[ticker].price)
    except Exception as e:
        logger.error(f"get_spot_price error for {ticker}: {e}")
        return 0.0


def _log_trade_entry(trade_data: dict):
    """Log trade entry to SQLite (generic signal schema — GEX + momentum)."""
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO trades (
                date, ticker, contract_symbol, direction, entry_price,
                quantity, premium_paid, signal_sources, conviction_score,
                signal_confidence, gex_net, gamma_regime,
                momentum_aligned, is_paper, entry_time, regime_at_entry
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            trade_data.get("date", datetime.now().strftime("%Y-%m-%d")),
            trade_data.get("ticker", ""),
            trade_data.get("contract_symbol", ""),
            trade_data.get("direction", "call"),
            trade_data.get("entry_price", 0),
            trade_data.get("quantity", 0),
            trade_data.get("premium_paid", 0),
            trade_data.get("signal_sources", ""),
            trade_data.get("conviction_score"),
            trade_data.get("signal_confidence"),
            trade_data.get("gex_net"),
            trade_data.get("gamma_regime", ""),
            trade_data.get("momentum_aligned"),
            1 if trade_data.get("is_paper", True) else 0,
            datetime.now().isoformat(),
            trade_data.get("regime_at_entry", ""),
        ))
        trade_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return trade_id
    except Exception as e:
        logger.error(f"DB trade entry error: {e}")
        return None


def _log_trade_exit(contract_symbol: str, exit_price: float, pnl_dollar: float,
                    pnl_pct: float, exit_reason: str):
    """Update trade record with exit data. Uses subquery for SQLite compatibility."""
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute(
            "SELECT quantity FROM trades WHERE contract_symbol = ? AND exit_price IS NULL ORDER BY id DESC LIMIT 1",
            (contract_symbol,)
        )
        row = cursor.fetchone()
        qty = row[0] if row else 1
        premium_received = exit_price * qty * 100

        cursor.execute("""
            UPDATE trades SET
                exit_price = ?,
                premium_received = ?,
                pnl_dollar = ?,
                pnl_pct = ?,
                exit_reason = ?,
                exit_time = ?
            WHERE id = (
                SELECT id FROM trades
                WHERE contract_symbol = ? AND exit_price IS NULL
                ORDER BY id DESC LIMIT 1
            )
        """, (
            exit_price, premium_received, pnl_dollar, pnl_pct,
            exit_reason, datetime.now().isoformat(), contract_symbol,
        ))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"DB trade exit error: {e}")


def _send_audit(message: str):
    """Send Telegram audit message for trade actions."""
    try:
        from tools.telegram import send_telegram
        send_telegram(message)
    except Exception as e:
        logger.error(f"Telegram audit failed: {e}")


def get_account(is_paper: bool = True) -> dict:
    """
    Return current account state: equity, buying_power, cash,
    portfolio_value, is_paper. Claude calls this at the start of
    every trading session to know exactly what it has to work with.
    """
    try:
        client = _get_client(is_paper)
        account = client.get_account()
        return {
            "equity": float(account.equity),
            "buying_power": float(account.buying_power),
            "cash": float(account.cash),
            "portfolio_value": float(account.portfolio_value),
            "is_paper": is_paper or not os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true",
            "status": account.status,
            "currency": account.currency,
        }
    except Exception as e:
        logger.error(f"get_account error: {e}")
        return {"error": str(e), "is_paper": is_paper}


def get_positions(is_paper: bool = True) -> list:
    """
    Return all open positions: symbol, qty, market_value,
    unrealized_pl, unrealized_plpc, avg_entry_price.
    Claude calls this in every monitor session to check P&L
    against stop (-40%) and target (+80%) thresholds.
    """
    try:
        client = _get_client(is_paper)
        positions = client.get_all_positions()
        result = []
        for pos in positions:
            result.append({
                "symbol": pos.symbol,
                "qty": int(pos.qty),
                "market_value": float(pos.market_value) if pos.market_value else 0,
                "unrealized_pl": float(pos.unrealized_pl) if pos.unrealized_pl else 0,
                "unrealized_plpc": float(pos.unrealized_plpc) if pos.unrealized_plpc else 0,
                "avg_entry_price": float(pos.avg_entry_price) if pos.avg_entry_price else 0,
                "current_price": float(pos.current_price) if pos.current_price else 0,
                "asset_class": str(pos.asset_class) if pos.asset_class else "unknown",
            })
        return result
    except Exception as e:
        logger.error(f"get_positions error: {e}")
        return [{"error": str(e)}]


def _validate_occ_symbol(symbol: str) -> bool:
    """
    Return True if symbol matches OCC option format (e.g. SPY260327C00655000).

    OCC format: 1–6 uppercase letters (root) + 6-digit date YYMMDD + C/P + 8-digit
    strike price (scaled by 1000, zero-padded). This is the format Alpaca's order
    placement API expects, so every symbol returned by get_option_chain must pass
    this check before it can be traded.
    """
    if not symbol:
        return False
    return bool(_OCC_PATTERN.match(symbol))


# Strike band around spot to consider for calls (ATM up to ~10% OTM, where the
# 0.30-0.55 delta target lives), and a cap on how many to price with live quotes.
_CHAIN_STRIKE_LO = 0.98
_CHAIN_STRIKE_HI = 1.10
_CHAIN_MAX_QUOTED = 60


def get_option_chain(ticker: str, expiry_date: str) -> list:
    """
    Return CALL contracts for a ticker near a target expiry, sourced from Alpaca.
    Each contract includes: contract_symbol, strike, bid, ask, mid, estimated_delta,
    iv, open_interest, expiry, source.

    Pricing:
      - Contracts (symbols, strikes, open interest, EOD close) come from the Alpaca
        contracts endpoint.
      - For the tradable strike band around spot, bid/ask come from real-time OPRA
        quotes (Algo Trader Plus). If a live quote is missing, the EOD close is used
        as a fallback and the contract's `source` is set to "alpaca_close".
      - IV is solved locally from the mid; delta is computed from spot/strike/DTE/IV.

    Claude uses this to select a contract before placing an order
    (target delta 0.30-0.55, slightly OTM).
    """
    try:
        target_dt = datetime.strptime(expiry_date, "%Y-%m-%d").date()
        window_start = (target_dt - timedelta(days=4)).isoformat()
        window_end = (target_dt + timedelta(days=4)).isoformat()

        client = _get_client(is_paper=True)
        request_params = GetOptionContractsRequest(
            underlying_symbols=[ticker],
            type="call",
            expiration_date_gte=window_start,
            expiration_date_lte=window_end,
            limit=500,
        )
        response = client.get_option_contracts(request_params)
        raw_contracts = response.option_contracts if hasattr(response, "option_contracts") else []
    except Exception as e:
        logger.error(f"get_option_chain error for {ticker}: {e}")
        return [{"error": str(e), "ticker": ticker}]

    if not raw_contracts:
        return [{"error": f"No contracts for {ticker} near {expiry_date}", "ticker": ticker}]

    available_expiries = {
        c.expiration_date for c in raw_contracts
        if getattr(c, "expiration_date", None) is not None
    }
    if not available_expiries:
        return [{"error": f"No dated contracts for {ticker}", "ticker": ticker}]
    closest_expiry = min(available_expiries, key=lambda d: abs((d - target_dt).days))

    spot = get_spot_price(ticker)
    dte = (closest_expiry - datetime.now().date()).days
    T = max(dte, 0) / 365.0

    # Build the tradable band, then cap to the strikes nearest spot for quoting.
    band = []
    for contract in raw_contracts:
        if getattr(contract, "expiration_date", None) != closest_expiry:
            continue
        symbol = str(contract.symbol)
        if not _validate_occ_symbol(symbol):
            logger.warning(f"Alpaca returned non-OCC symbol {symbol!r}; skipping")
            continue
        strike = float(contract.strike_price) if contract.strike_price else 0.0
        if strike <= 0:
            continue
        if spot > 0 and not (spot * _CHAIN_STRIKE_LO <= strike <= spot * _CHAIN_STRIKE_HI):
            continue
        oi = int(float(contract.open_interest)) if contract.open_interest is not None else 0
        close_price = float(contract.close_price) if contract.close_price is not None else 0.0
        band.append({"symbol": symbol, "strike": strike, "oi": oi, "close": close_price})

    if not band:
        return [{"error": f"No in-band call strikes for {ticker} @ {closest_expiry}", "ticker": ticker}]

    band.sort(key=lambda c: abs(c["strike"] - spot) if spot > 0 else c["strike"])
    band = band[:_CHAIN_MAX_QUOTED]

    quotes = _fetch_option_quotes([c["symbol"] for c in band])

    results = []
    for c in band:
        symbol, strike, oi, close_price = c["symbol"], c["strike"], c["oi"], c["close"]
        q = quotes.get(symbol)
        if q:
            bid, ask = q["bid"], q["ask"]
            mid = round((bid + ask) / 2, 2)
            source = "alpaca_opra"
        elif close_price > 0:
            mid = close_price
            bid = round(mid * 0.95, 2)
            ask = round(mid * 1.05, 2)
            source = "alpaca_close"
        else:
            continue  # no price at all — unusable

        iv = implied_vol_call(mid, spot, strike, T, RISK_FREE_RATE) if (spot > 0 and T > 0) else 0.0
        delta = call_delta(spot, strike, T, iv, RISK_FREE_RATE) if (spot > 0 and iv > 0) else 0.0

        results.append({
            "contract_symbol": symbol,
            "strike": strike,
            "bid": round(bid, 2),
            "ask": round(ask, 2),
            "mid": round(mid, 2),
            "spread": round(ask - bid, 2),
            "estimated_delta": round(delta, 3),
            "iv": round(iv, 4),
            "open_interest": oi,
            "expiry": closest_expiry.strftime("%Y-%m-%d"),
            "in_the_money": spot > strike if spot > 0 else False,
            "source": source,
        })

    if not results:
        return [{"error": f"No usable quotes for {ticker} @ {closest_expiry}", "ticker": ticker}]

    results.sort(key=lambda x: abs(x["estimated_delta"] - 0.42))
    live = sum(1 for r in results if r["source"] == "alpaca_opra")
    logger.info(f"Alpaca chain: {len(results)} calls for {ticker} @ {closest_expiry} ({live} live-quoted)")
    return results


def _estimate_delta(moneyness: float, iv: float, dte: int = 7) -> float:
    """Black-Scholes call delta from normalized moneyness (S/K). Thin wrapper kept
    for the contract-selection path and unit tests."""
    return round(call_delta(S=moneyness, K=1.0, T=max(dte, 0) / 365.0, sigma=iv, r=RISK_FREE_RATE), 3)


def suggest_position_size(limit_price: float, is_paper: bool = True) -> dict:
    """
    Recommend a contract quantity using compounding-aware fixed-fractional sizing.

    Risk per trade = RISK_FRACTION x current equity. The -40% stop defines the
    dollar risk per contract (limit_price x 100 x |STOP_LOSS_PCT|), so:
        contracts = risk_budget / risk_per_contract
    The result is clamped to [MIN_CONTRACTS, MAX_CONTRACTS] and then to whatever
    the MAX_*_POSITION_USD premium ceiling allows — the ceiling is the binding
    backstop and is never exceeded.
    """
    if not os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true":
        is_paper = True

    if limit_price <= 0:
        return {"error": "limit_price must be positive", "recommended_quantity": 0}

    account = get_account(is_paper=is_paper)
    equity = account.get("equity", 0.0)
    if not equity:
        return {"error": "Cannot read equity for sizing", "recommended_quantity": 0}

    risk_budget = RISK_FRACTION * equity
    risk_per_contract = limit_price * 100 * abs(STOP_LOSS_PCT)
    raw_qty = int(risk_budget // risk_per_contract) if risk_per_contract > 0 else 0
    qty = max(MIN_CONTRACTS, min(raw_qty, MAX_CONTRACTS))

    # Clamp to the hard premium ceiling (the binding backstop)
    premium_ceiling = MAX_PAPER_POSITION_USD if is_paper else MAX_LIVE_POSITION_USD
    max_qty_by_ceiling = int(premium_ceiling // (limit_price * 100))
    ceiling_bound = max_qty_by_ceiling < qty
    qty = min(qty, max_qty_by_ceiling)

    return {
        "recommended_quantity": max(qty, 0),
        "equity": round(equity, 2),
        "risk_budget": round(risk_budget, 2),
        "risk_per_contract": round(risk_per_contract, 2),
        "premium_ceiling": premium_ceiling,
        "ceiling_is_binding": ceiling_bound or qty == max_qty_by_ceiling,
        "note": ("Premium ceiling binds — raise MAX_*_POSITION_USD deliberately after "
                 "the paper validation gate to let sizing compound." if ceiling_bound else
                 "Fractional sizing within ceiling."),
    }


def place_option_order(
    contract_symbol: str,
    quantity: int,
    limit_price: float,
    is_paper: bool = True,
    signal_sources: str = "",
    conviction_score: float = 0.0,
    signal_confidence: float = None,
    gex_net: float = None,
    gamma_regime: str = "",
    momentum_aligned: bool = None,
    regime_at_entry: str = "",
) -> dict:
    """
    Place an ASK-side limit order for a CALL options contract.

    Hardcoded safety checks before placing (none overridable by the model):
      - Total open positions across accounts < MAX_OPEN_POSITIONS.
      - Daily drawdown < DAILY_DRAWDOWN_LIMIT_PCT.
      - DTE >= MIN_DTE (extracted from contract_symbol).
      - Direction in ALLOWED_DIRECTIONS (calls only).
      - Total premium <= MAX_PAPER/LIVE_POSITION_USD.

    Signal metadata (signal_sources, signal_confidence, gex_net, gamma_regime,
    momentum_aligned, regime_at_entry) is logged to the trade journal for
    attribution but does NOT influence the safety checks.
    """
    try:
        # Safety: force paper if not live enabled
        if not os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true":
            is_paper = True

        # === HARDCODED SAFETY: Position count limit (TOTAL across both accounts) ===
        try:
            paper_positions = get_positions(is_paper=True)
            live_positions = []
            if os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true":
                live_positions = get_positions(is_paper=False)
            paper_count = len([p for p in paper_positions if "error" not in p])
            live_count = len([p for p in live_positions if "error" not in p])
            total_open = paper_count + live_count
            if total_open >= MAX_OPEN_POSITIONS:
                msg = (f"Max {MAX_OPEN_POSITIONS} total positions reached "
                       f"({total_open} open: {paper_count} paper + {live_count} live). "
                       f"Order rejected.")
                _send_audit(f"[APEX-1 BLOCKED] {msg}")
                return {"error": msg, "order_placed": False}
        except Exception as e:
            logger.error(f"Position count check failed: {e}")
            return {"error": f"Cannot verify position count: {e}", "order_placed": False}

        # === HARDCODED SAFETY: Daily drawdown limit (applies to BOTH paper and live) ===
        try:
            from tools.memory import read_state as _safe_read_state
            state = _safe_read_state()
            if is_paper:
                start_capital = state.get("paper_capital_start_usd", 0.0)
            else:
                start_capital = state.get("live_capital_start_usd", 0.0)
            account = get_account(is_paper=is_paper)
            current_equity = account.get("equity", start_capital)
            drawdown = (start_capital - current_equity) / start_capital if start_capital > 0 else 0
            if drawdown >= DAILY_DRAWDOWN_LIMIT_PCT:
                mode = "PAPER" if is_paper else "LIVE"
                msg = (f"Daily drawdown {drawdown:.1%} >= {DAILY_DRAWDOWN_LIMIT_PCT:.0%} limit. "
                       f"{mode} trading halted. Equity: ${current_equity:.2f}")
                _send_audit(f"[APEX-1 RISK HALT] {msg}")
                return {"error": msg, "order_placed": False}
        except Exception as e:
            logger.error(f"Drawdown check failed: {e}")
            return {"error": f"Cannot verify drawdown: {e}", "order_placed": False}

        # Extract DTE from contract symbol (format: TICKER YYMMDD C/P STRIKE)
        dte = _extract_dte(contract_symbol)
        if dte is not None and dte < MIN_DTE:
            return {
                "error": f"DTE {dte} below minimum {MIN_DTE}. Order rejected.",
                "order_placed": False,
            }

        # Extract direction
        direction = _extract_direction(contract_symbol)
        if direction not in ALLOWED_DIRECTIONS:
            return {
                "error": f"Direction '{direction}' not allowed. Only {ALLOWED_DIRECTIONS} permitted.",
                "order_placed": False,
            }

        # Total premium check
        total_premium = limit_price * quantity * 100
        max_allowed = MAX_PAPER_POSITION_USD if is_paper else MAX_LIVE_POSITION_USD
        if total_premium > max_allowed:
            return {
                "error": f"Total premium ${total_premium:.2f} exceeds max ${max_allowed:.2f}. Order rejected.",
                "order_placed": False,
            }

        # Place the order
        client = _get_client(is_paper)
        order_data = LimitOrderRequest(
            symbol=contract_symbol,
            qty=quantity,
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            time_in_force=TimeInForce.DAY,
            limit_price=limit_price,
        )
        order = client.submit_order(order_data)

        ticker = _extract_ticker(contract_symbol)

        trade_id = _log_trade_entry({
            "ticker": ticker,
            "contract_symbol": contract_symbol,
            "direction": direction,
            "entry_price": limit_price,
            "quantity": quantity,
            "premium_paid": total_premium,
            "signal_sources": signal_sources,
            "conviction_score": conviction_score,
            "signal_confidence": signal_confidence,
            "gex_net": gex_net,
            "gamma_regime": gamma_regime,
            "momentum_aligned": 1 if momentum_aligned else 0 if momentum_aligned is not None else None,
            "is_paper": is_paper,
            "regime_at_entry": regime_at_entry,
        })

        mode = "PAPER" if is_paper else "LIVE"
        _send_audit(
            f"[APEX-1 ORDER] {mode}\n"
            f"{contract_symbol} x{quantity}\n"
            f"Limit: ${limit_price:.2f} | Total: ${total_premium:.2f}\n"
            f"Signals: {signal_sources}\n"
            f"Status: {order.status}"
        )

        return {
            "order_id": str(order.id),
            "status": str(order.status),
            "contract_symbol": contract_symbol,
            "quantity": quantity,
            "limit_price": limit_price,
            "total_premium": total_premium,
            "is_paper": is_paper,
            "order_placed": True,
            "trade_db_id": trade_id,
        }

    except Exception as e:
        logger.error(f"place_option_order error: {e}")
        _send_audit(f"[APEX-1 ORDER FAILED] {contract_symbol}: {e}")
        return {"error": str(e), "order_placed": False}


def close_position(contract_symbol: str, is_paper: bool = True, exit_reason: str = "") -> dict:
    """
    Close a specific position at market price.
    Log exit to trades.db: exit_price, pnl_dollar, pnl_pct, exit_reason.
    Send Telegram audit message with P&L. Return final P&L.
    """
    try:
        if not os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true":
            is_paper = True

        client = _get_client(is_paper)

        positions = client.get_all_positions()
        pos_data = None
        for pos in positions:
            if pos.symbol == contract_symbol:
                pos_data = pos
                break

        if pos_data is None:
            return {"error": f"No open position found for {contract_symbol}", "closed": False}

        entry_price = float(pos_data.avg_entry_price)
        current_price = float(pos_data.current_price) if pos_data.current_price else 0
        unrealized_pl = float(pos_data.unrealized_pl) if pos_data.unrealized_pl else 0
        unrealized_plpc = float(pos_data.unrealized_plpc) if pos_data.unrealized_plpc else 0
        qty = int(pos_data.qty)

        client.close_position(contract_symbol)

        _log_trade_exit(
            contract_symbol=contract_symbol,
            exit_price=current_price,
            pnl_dollar=unrealized_pl,
            pnl_pct=unrealized_plpc,
            exit_reason=exit_reason,
        )

        mode = "PAPER" if is_paper else "LIVE"
        pnl_emoji = "+" if unrealized_pl >= 0 else ""
        _send_audit(
            f"[APEX-1 CLOSE] {mode}\n"
            f"{contract_symbol} x{qty}\n"
            f"Entry: ${entry_price:.2f} -> Exit: ${current_price:.2f}\n"
            f"P&L: {pnl_emoji}${unrealized_pl:.2f} ({pnl_emoji}{unrealized_plpc:.1%})\n"
            f"Reason: {exit_reason}"
        )

        return {
            "contract_symbol": contract_symbol,
            "exit_price": current_price,
            "pnl_dollar": unrealized_pl,
            "pnl_pct": unrealized_plpc,
            "exit_reason": exit_reason,
            "closed": True,
            "is_paper": is_paper,
        }

    except Exception as e:
        logger.error(f"close_position error for {contract_symbol}: {e}")
        return {"error": str(e), "closed": False}


def close_all_positions(is_paper: bool = None) -> dict:
    """
    Close all open positions. Used for force-close at 3:45pm ET.

    When is_paper is None (default): closes paper positions always, and also
    closes live positions if LIVE_TRADING_ENABLED=true. Returns combined summary.
    When is_paper is explicitly True or False: only closes that account.
    """
    try:
        live_enabled = os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true"

        if is_paper is None:
            accounts_to_close = [True]
            if live_enabled:
                accounts_to_close.append(False)
        else:
            if not live_enabled:
                is_paper = True
            accounts_to_close = [is_paper]

        total_pnl = 0.0
        closed = 0
        errors = []

        for account_is_paper in accounts_to_close:
            try:
                client = _get_client(account_is_paper)
                positions = client.get_all_positions()
            except Exception as e:
                account_label = "paper" if account_is_paper else "live"
                logger.error(f"close_all_positions: failed to get {account_label} positions: {e}")
                errors.append({"account": account_label, "error": str(e)})
                continue

            for pos in positions:
                result = close_position(pos.symbol, is_paper=account_is_paper, exit_reason="force_close_3:45pm")
                if result.get("closed"):
                    total_pnl += result.get("pnl_dollar", 0)
                    closed += 1
                else:
                    errors.append({"symbol": pos.symbol, "error": result.get("error")})

        if closed == 0 and not errors:
            return {"positions_closed": 0, "total_pnl": 0.0, "message": "No positions to close"}

        return {
            "positions_closed": closed,
            "total_pnl": round(total_pnl, 2),
            "errors": errors if errors else None,
        }

    except Exception as e:
        logger.error(f"close_all_positions error: {e}")
        return {"error": str(e), "positions_closed": 0}


def get_order_status(order_id: str, is_paper: bool = True) -> dict:
    """Check order status: filled, pending, cancelled, rejected."""
    try:
        client = _get_client(is_paper)
        order = client.get_order_by_id(order_id)
        return {
            "order_id": str(order.id),
            "status": str(order.status),
            "symbol": order.symbol,
            "qty": str(order.qty),
            "filled_qty": str(order.filled_qty) if order.filled_qty else "0",
            "limit_price": str(order.limit_price) if order.limit_price else None,
            "filled_avg_price": str(order.filled_avg_price) if order.filled_avg_price else None,
            "created_at": str(order.created_at),
        }
    except Exception as e:
        logger.error(f"get_order_status error: {e}")
        return {"error": str(e), "order_id": order_id}


def cancel_order(order_id: str, is_paper: bool = True) -> dict:
    """Cancel a pending order. Use when an entry hasn't filled within 5 minutes."""
    try:
        client = _get_client(is_paper)
        client.cancel_order_by_id(order_id)
        _send_audit(f"[APEX-1 CANCEL] Order {order_id} cancelled")
        return {"status": "cancelled", "order_id": order_id}
    except Exception as e:
        logger.error(f"cancel_order error: {e}")
        return {"error": str(e), "order_id": order_id}


def _extract_dte(contract_symbol: str) -> int:
    """Extract DTE from OCC option symbol format (e.g., NVDA260328C00145000)."""
    try:
        match = re.search(r'(\d{6})[CP]', contract_symbol)
        if match:
            expiry = datetime.strptime(match.group(1), "%y%m%d").date()
            return (expiry - datetime.now().date()).days
        return None
    except Exception:
        return None


def _extract_direction(contract_symbol: str) -> str:
    """Extract direction (call/put) from OCC option symbol."""
    match = re.search(r'\d{6}([CP])', contract_symbol)
    if match:
        return "call" if match.group(1) == "C" else "put"
    return "unknown"


def _extract_ticker(contract_symbol: str) -> str:
    """Extract ticker from OCC option symbol."""
    match = re.match(r'^([A-Z]+)\d', contract_symbol)
    return match.group(1) if match else contract_symbol
