"""APEX-1 Alpaca Execution Layer — order placement, position management, safety limits."""

import os
import re
import json
import sqlite3
import logging
from datetime import datetime, timedelta
from pathlib import Path

from alpaca.trading.client import TradingClient
from alpaca.trading.requests import (
    MarketOrderRequest,
    LimitOrderRequest,
)
from alpaca.trading.enums import OrderSide, TimeInForce, OrderType, AssetClass
from dotenv import load_dotenv

# OCC symbol format: 1-6 uppercase letters + 6-digit date (YYMMDD) + C/P + 8-digit strike
# e.g. SPY260327C00655000
_OCC_PATTERN = re.compile(r'^[A-Z]{1,6}\d{6}[CP]\d{8}$')

load_dotenv(Path(__file__).parent.parent / ".env")

logger = logging.getLogger("apex")

# Safety limits — hardcoded, never overridden by Claude's reasoning
MAX_LIVE_POSITION_USD = 40.00   # max premium per trade in live mode
MAX_PAPER_POSITION_USD = 160.00
MIN_DTE = 3                     # never buy options expiring in < 3 days
ALLOWED_DIRECTIONS = ["call"]   # calls only in v1
MAX_OPEN_POSITIONS = 3          # max total open positions across BOTH accounts
DAILY_DRAWDOWN_LIMIT = 0.08     # 8% daily drawdown halt

DB_PATH = Path(__file__).parent.parent / "db" / "trades.db"


def _get_client(is_paper: bool = True) -> TradingClient:
    """Get Alpaca trading client. Forces paper if LIVE_TRADING_ENABLED != true."""
    if not os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true":
        is_paper = True
    return TradingClient(
        api_key=os.getenv("ALPACA_API_KEY"),
        secret_key=os.getenv("ALPACA_SECRET_KEY"),
        paper=is_paper,
    )


def _log_trade_entry(trade_data: dict):
    """Log trade entry to SQLite."""
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO trades (
                date, ticker, contract_symbol, direction, entry_price,
                quantity, premium_paid, signal_sources, conviction_score,
                uw_score, uw_sweep_concentration, ml_confidence, ml_decay_flag,
                momentum_aligned, is_paper, entry_time, regime_at_entry
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            trade_data.get("uw_score"),
            trade_data.get("uw_sweep_concentration"),
            trade_data.get("ml_confidence"),
            trade_data.get("ml_decay_flag", 0),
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
        # Get quantity from entry record for premium_received calculation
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
    strike price (scaled by 1000, zero-padded).  This is the format Alpaca's order
    placement API expects, so every symbol returned by get_option_chain must pass
    this check.

    Audit finding C-05 note: yfinance *also* returns symbols in OCC format, so in
    practice there is no format mismatch between the yfinance fallback and Alpaca
    order placement.  This validator is retained as a defence-in-depth guardrail.
    """
    if not symbol:
        return False
    return bool(_OCC_PATTERN.match(symbol))


def _get_chain_from_alpaca(ticker: str, expiry_date: str) -> list:
    """
    Fetch option chain from Alpaca API.

    Symbols returned here are guaranteed to be in the same OCC format that
    place_option_order() sends to Alpaca, eliminating any format mismatch.
    The Alpaca contract endpoint does not return live bid/ask or IV; those
    fields are populated from close_price where available and estimated
    otherwise.  Claude should treat bid/ask as approximate when this source
    is used.

    Because option expiries are on specific weekdays, the requested expiry_date
    may not exist exactly.  We search a ±4-day window and snap to the closest
    available expiry, matching the behaviour of the yfinance fallback.

    Returns an empty list (not an error dict) if the Alpaca option contracts
    endpoint is unavailable or returns no results, so the caller can fall
    through to yfinance.
    """
    try:
        from alpaca.trading.requests import GetOptionContractsRequest

        target_dt = datetime.strptime(expiry_date, "%Y-%m-%d").date()
        window_start = (target_dt - timedelta(days=4)).isoformat()
        window_end = (target_dt + timedelta(days=4)).isoformat()

        client = _get_client(is_paper=True)
        request_params = GetOptionContractsRequest(
            underlying_symbols=[ticker],
            expiration_date_gte=window_start,
            expiration_date_lte=window_end,
        )
        response = client.get_option_contracts(request_params)
        raw_contracts = response.option_contracts if hasattr(response, "option_contracts") else []

        if not raw_contracts:
            logger.info(
                f"Alpaca returned 0 contracts for {ticker} in window "
                f"{window_start} – {window_end}"
            )
            return []

        # Snap to the closest expiry date among the returned contracts
        available_expiries = {
            c.expiration_date for c in raw_contracts
            if hasattr(c.expiration_date, "toordinal")
        }
        if not available_expiries:
            return []

        closest_expiry = min(available_expiries, key=lambda d: abs((d - target_dt).days))
        logger.info(
            f"Alpaca closest expiry for {ticker}: {closest_expiry} "
            f"(requested {expiry_date})"
        )

        results = []
        for contract in raw_contracts:
            if getattr(contract, "expiration_date", None) != closest_expiry:
                continue

            symbol = str(contract.symbol)
            if not _validate_occ_symbol(symbol):
                logger.warning(f"Alpaca returned non-OCC symbol {symbol!r}; skipping")
                continue

            direction = _extract_direction(symbol)
            if direction != "call":
                continue  # calls only in v1

            strike = float(contract.strike_price) if contract.strike_price else 0.0
            oi_raw = contract.open_interest
            oi = int(float(oi_raw)) if oi_raw is not None else 0
            close_raw = contract.close_price
            close_price = float(close_raw) if close_raw is not None else 0.0

            # Alpaca does not provide live bid/ask via this endpoint;
            # use close_price as a mid approximation when available.
            mid = close_price
            bid = round(mid * 0.95, 2) if mid > 0 else 0.0
            ask = round(mid * 1.05, 2) if mid > 0 else 0.0

            expiry_str = closest_expiry.strftime("%Y-%m-%d")

            results.append({
                "contract_symbol": symbol,
                "strike": strike,
                "bid": bid,
                "ask": ask,
                "mid": mid,
                "spread": round(ask - bid, 2),
                "estimated_delta": 0.0,   # enriched below in get_option_chain
                "iv": 0.0,
                "open_interest": oi,
                "volume": 0,
                "expiry": expiry_str,
                "in_the_money": False,
                "source": "alpaca",
            })

        logger.info(f"Alpaca chain: {len(results)} call contracts for {ticker}")
        return results

    except ImportError:
        logger.warning("GetOptionContractsRequest not available in this alpaca-py version")
        return []
    except AttributeError as e:
        logger.warning(f"Alpaca option contracts API not available: {e}")
        return []
    except Exception as e:
        logger.warning(f"Alpaca option chain unavailable for {ticker}: {e}")
        return []


def _get_chain_from_yfinance(ticker: str, expiry_date: str) -> list:
    """
    Fetch option chain from yfinance.

    yfinance returns contractSymbol values in OCC format (e.g. SPY260327C00655000),
    which is the same format Alpaca's order placement API expects.  Audit finding
    C-05 noted a potential mismatch; investigation confirms the formats are identical
    in the current yfinance version, so this fallback is safe.

    All returned symbols are validated against the OCC regex before inclusion.
    """
    try:
        import yfinance as yf

        tk = yf.Ticker(ticker)
        expirations = tk.options

        if not expirations:
            return [{"error": f"No options available for {ticker}"}]

        # Find the closest available expiry to the requested date
        closest = min(expirations, key=lambda x: abs(
            datetime.strptime(x, "%Y-%m-%d").date() -
            datetime.strptime(expiry_date, "%Y-%m-%d").date()
        ))

        chain = tk.option_chain(closest)
        calls = chain.calls

        if calls.empty:
            return [{"error": f"No call options for {ticker} expiring {closest}"}]

        # Get current price for delta estimation
        hist = tk.history(period="1d")
        current_price = float(hist["Close"].iloc[-1]) if not hist.empty else 0

        results = []
        for _, row in calls.iterrows():
            symbol = row.get("contractSymbol", "")
            if not _validate_occ_symbol(symbol):
                logger.warning(f"yfinance returned non-OCC symbol {symbol!r}; skipping")
                continue

            strike = float(row.get("strike", 0))
            bid = float(row.get("bid", 0))
            ask = float(row.get("ask", 0))
            mid = round((bid + ask) / 2, 2)
            iv_raw = row.get("impliedVolatility", 0)
            iv = float(iv_raw) if iv_raw is not None and iv_raw == iv_raw else 0.0  # NaN guard
            oi_raw = row.get("openInterest", 0)
            oi = int(float(oi_raw)) if oi_raw is not None and oi_raw == oi_raw else 0
            vol_raw = row.get("volume", 0)
            vol = int(float(vol_raw)) if vol_raw is not None and vol_raw == vol_raw else 0

            moneyness = current_price / strike if strike > 0 else 0
            try:
                chain_dte = (datetime.strptime(closest, "%Y-%m-%d").date() - datetime.now().date()).days
            except Exception:
                chain_dte = 7
            estimated_delta = _estimate_delta(moneyness, iv, chain_dte)

            results.append({
                "contract_symbol": symbol,
                "strike": strike,
                "bid": bid,
                "ask": ask,
                "mid": mid,
                "spread": round(ask - bid, 2),
                "estimated_delta": estimated_delta,
                "iv": round(iv, 4),
                "open_interest": oi,
                "volume": vol,
                "expiry": closest,
                "in_the_money": row.get("inTheMoney", False),
                "source": "yfinance",
            })

        results.sort(key=lambda x: abs(x["estimated_delta"] - 0.42))
        logger.info(f"yfinance chain: {len(results)} call contracts for {ticker}")
        return results

    except Exception as e:
        logger.error(f"_get_chain_from_yfinance error for {ticker}: {e}")
        return [{"error": str(e), "ticker": ticker}]


def get_option_chain(ticker: str, expiry_date: str) -> list:
    """
    Return available options contracts for a ticker and expiry.
    Includes: contract_symbol, strike, bid, ask, mid, delta,
              iv, open_interest, volume.
    Claude uses this to select the specific contract before placing an order.
    Target delta 0.30-0.55, slightly OTM.

    Implementation strategy (C-05 fix):
      1. Try Alpaca API first — symbols are guaranteed to match order placement format.
      2. Fall back to yfinance if Alpaca is unavailable or returns nothing.
         yfinance also uses OCC format, so the fallback is format-safe.
      3. All returned symbols are validated against the OCC regex before inclusion.
    """
    # --- Attempt 1: Alpaca ---
    alpaca_results = _get_chain_from_alpaca(ticker, expiry_date)
    if alpaca_results and "error" not in alpaca_results[0]:
        # Enrich delta estimates using current price if available
        try:
            import yfinance as yf
            hist = yf.Ticker(ticker).history(period="1d")
            current_price = float(hist["Close"].iloc[-1]) if not hist.empty else 0
            if current_price > 0:
                for contract in alpaca_results:
                    strike = contract["strike"]
                    moneyness = current_price / strike if strike > 0 else 0
                    try:
                        contract_dte = (datetime.strptime(contract["expiry"], "%Y-%m-%d").date() - datetime.now().date()).days
                    except Exception:
                        contract_dte = 7
                    contract["estimated_delta"] = _estimate_delta(moneyness, contract["iv"], contract_dte)
        except Exception:
            pass  # delta estimates remain 0.0; non-critical

        alpaca_results.sort(key=lambda x: abs(x["estimated_delta"] - 0.42))
        return alpaca_results

    # --- Attempt 2: yfinance fallback ---
    logger.info(f"Falling back to yfinance for {ticker} option chain")
    return _get_chain_from_yfinance(ticker, expiry_date)


def _estimate_delta(moneyness: float, iv: float, dte: int = 7) -> float:
    """Black-Scholes delta for a call option.

    Args:
        moneyness: S/K ratio (1.0 = ATM, >1.0 = ITM, <1.0 = OTM)
        iv: Implied volatility (e.g., 0.30 for 30%)
        dte: Days to expiration
    """
    if moneyness <= 0 or dte <= 0 or iv <= 0:
        return 0.5 if moneyness > 0 else 0.0  # Fallback

    from scipy.stats import norm
    import math

    S = moneyness  # Normalized: S/K
    K = 1.0
    T = dte / 365.0
    r = 0.05  # Risk-free rate approximation
    sigma = iv

    try:
        d1 = (math.log(S / K) + (r + sigma**2 / 2) * T) / (sigma * math.sqrt(T))
        return round(float(norm.cdf(d1)), 3)
    except (ValueError, ZeroDivisionError):
        return 0.5


def place_option_order(
    contract_symbol: str,
    quantity: int,
    limit_price: float,
    is_paper: bool = True,
    signal_sources: str = "",
    conviction_score: float = 0.0,
    uw_score: float = None,
    uw_sweep_concentration: int = None,
    ml_confidence: float = None,
    ml_decay_flag: bool = False,
    momentum_aligned: bool = None,
    regime_at_entry: str = "",
) -> dict:
    """
    Place an ASK-side limit order for an options contract.

    Safety checks before placing:
      - Extract DTE from contract_symbol. Reject if DTE < MIN_DTE.
      - Extract direction from contract_symbol. Reject if not in ALLOWED_DIRECTIONS.
      - Compute total premium = limit_price * quantity * 100.
        If is_paper=False AND total_premium > MAX_LIVE_POSITION_USD -> reject with error.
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
                start_capital = state.get("paper_capital_start_usd", 800.0)
            else:
                start_capital = state.get("live_capital_start_usd", 200.0)
            account = get_account(is_paper=is_paper)
            current_equity = account.get("equity", start_capital)
            drawdown = (start_capital - current_equity) / start_capital if start_capital > 0 else 0
            if drawdown >= DAILY_DRAWDOWN_LIMIT:
                mode = "PAPER" if is_paper else "LIVE"
                msg = (f"Daily drawdown {drawdown:.1%} >= {DAILY_DRAWDOWN_LIMIT:.0%} limit. "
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

        # For options on Alpaca, we submit a limit order on the option symbol
        order_data = LimitOrderRequest(
            symbol=contract_symbol,
            qty=quantity,
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            time_in_force=TimeInForce.DAY,
            limit_price=limit_price,
        )

        order = client.submit_order(order_data)

        # Extract ticker from contract symbol
        ticker = _extract_ticker(contract_symbol)

        # Log to database
        trade_id = _log_trade_entry({
            "ticker": ticker,
            "contract_symbol": contract_symbol,
            "direction": direction,
            "entry_price": limit_price,
            "quantity": quantity,
            "premium_paid": total_premium,
            "signal_sources": signal_sources,
            "conviction_score": conviction_score,
            "uw_score": uw_score,
            "uw_sweep_concentration": uw_sweep_concentration,
            "ml_confidence": ml_confidence,
            "ml_decay_flag": 1 if ml_decay_flag else 0,
            "momentum_aligned": 1 if momentum_aligned else 0 if momentum_aligned is not None else None,
            "is_paper": is_paper,
            "regime_at_entry": regime_at_entry,
        })

        # Telegram audit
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
    Send Telegram audit message with P&L.
    Return final P&L.
    """
    try:
        if not os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true":
            is_paper = True

        client = _get_client(is_paper)

        # Get current position data before closing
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

        # Close the position
        client.close_position(contract_symbol)

        # Log to database
        _log_trade_exit(
            contract_symbol=contract_symbol,
            exit_price=current_price,
            pnl_dollar=unrealized_pl,
            pnl_pct=unrealized_plpc,
            exit_reason=exit_reason,
        )

        # Telegram audit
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
    Calls close_position for each open position.
    Returns summary: positions_closed, total_pnl.

    When is_paper is None (default): closes paper positions always, and also
    closes live positions if LIVE_TRADING_ENABLED=true. Returns combined summary.
    When is_paper is explicitly True or False: only closes that account (backward compat).
    """
    try:
        live_enabled = os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true"

        # Determine which accounts to close
        if is_paper is None:
            # Close both: paper always, live only if enabled
            accounts_to_close = [True]
            if live_enabled:
                accounts_to_close.append(False)
        else:
            # Explicit value: close only the requested account
            # If live not enabled, force paper regardless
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
        # OCC format: SYMBOL + YYMMDD + C/P + STRIKE(8 digits)
        # Find the date portion — it's 6 digits before C or P
        match = re.search(r'(\d{6})[CP]', contract_symbol)
        if match:
            date_str = match.group(1)
            expiry = datetime.strptime(date_str, "%y%m%d").date()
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
