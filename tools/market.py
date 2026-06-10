"""APEX-1 Market Tools — regime, price/momentum, earnings blackout. Alpaca-only.

No external market-data vendor. Volatility regime is derived from SPY's ATM
implied volatility (solved locally from the option chain) rather than the VIX
index, which Alpaca does not expose. VIXY is included as secondary context.
"""

import logging
from datetime import date as date_type, datetime, timedelta

import pytz

from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

from config import REGIME_TARGET_DTE, REGIME_VOL_RISKOFF, REGIME_VOL_NEUTRAL
from tools.alpaca import _get_data_client, get_spot_price, get_option_chain

logger = logging.getLogger("apex")


def _bars(ticker: str, timeframe, start_days_ago: int) -> list:
    """Fetch OHLCV bars for a ticker from Alpaca. Returns a list of Bar objects."""
    try:
        client = _get_data_client()
        start = datetime.now() - timedelta(days=start_days_ago)
        req = StockBarsRequest(symbol_or_symbols=ticker, timeframe=timeframe, start=start)
        barset = client.get_stock_bars(req)
        return list(barset[ticker]) if ticker in barset.data else []
    except Exception as e:
        logger.error(f"_bars error for {ticker} ({timeframe}): {e}")
        return []


def _spy_vol_gauge() -> float:
    """SPY ~30-day at-the-money implied vol (decimal, e.g. 0.18) — the VIX replacement.

    Targets a 30-day tenor to match VIX's 30-day constant-maturity definition (the
    dominant calibration gap versus a short-dated read). It is skew-free ATM IV, so
    it sits slightly below true VIX; the regime thresholds in config compensate.
    Returns -1.0 if it cannot be computed. (`get_option_chain` snaps to the nearest
    available expiry within a few days of the 30-day target.)
    """
    spot = get_spot_price("SPY")
    if spot <= 0:
        return -1.0
    target_expiry = (date_type.today() + timedelta(days=REGIME_TARGET_DTE)).isoformat()
    chain = get_option_chain("SPY", target_expiry)
    if not chain or "error" in chain[0]:
        return -1.0
    near = [c["iv"] for c in chain
            if c.get("iv", 0) > 0 and abs(c["strike"] - spot) <= spot * 0.01]
    if not near:
        near = [c["iv"] for c in chain if c.get("iv", 0) > 0]
    if not near:
        return -1.0
    near.sort()
    return near[len(near) // 2]  # median


def get_regime() -> dict:
    """
    Classify current market regime. Call this first in pre-market.
    Returns: regime ('RISK_ON'|'NEUTRAL'|'RISK_OFF'), implied_vol (SPY ~30-day ATM
    IV as a VIX-like number), vixy, spy_price, sma_20, sma_50, spy_vs_sma20_pct,
    spy_vs_sma50_pct.

    Logic (implied_vol = SPY ~30-day ATM IV x 100; thresholds in config, tunable):
      implied_vol > REGIME_VOL_RISKOFF                       -> RISK_OFF
      implied_vol >= REGIME_VOL_NEUTRAL OR spy below sma20    -> NEUTRAL
      otherwise                                               -> RISK_ON
    """
    try:
        daily = _bars("SPY", TimeFrame.Day, 130)
        if len(daily) < 50:
            return {"error": "Insufficient SPY history", "regime": "UNKNOWN"}

        closes = [float(b.close) for b in daily]
        spy_price = get_spot_price("SPY") or closes[-1]
        sma_20 = sum(closes[-20:]) / 20
        sma_50 = sum(closes[-50:]) / 50

        atm_iv = _spy_vol_gauge()
        implied_vol = round(atm_iv * 100, 2) if atm_iv > 0 else -1.0

        vixy_spot = get_spot_price("VIXY")  # context only; NOT used in classification

        spy_vs_sma20_pct = round((spy_price - sma_20) / sma_20 * 100, 2)
        spy_vs_sma50_pct = round((spy_price - sma_50) / sma_50 * 100, 2)

        if implied_vol < 0:
            # Vol unavailable — fall back to trend-only, stay conservative
            regime = "RISK_ON" if spy_price > sma_20 else "NEUTRAL"
            vol_note = "Implied vol unavailable — regime from trend only."
        elif implied_vol > REGIME_VOL_RISKOFF:
            regime = "RISK_OFF"
            vol_note = ""
        elif implied_vol >= REGIME_VOL_NEUTRAL or spy_price < sma_20:
            regime = "NEUTRAL"
            vol_note = ""
        else:
            regime = "RISK_ON"
            vol_note = ""

        et = pytz.timezone("America/New_York")
        now_et = datetime.now(et)
        is_market_hours = (
            now_et.weekday() < 5
            and (now_et.hour > 9 or (now_et.hour == 9 and now_et.minute >= 30))
            and now_et.hour < 16
        )

        return {
            "regime": regime,
            "implied_vol": implied_vol,            # SPY ATM IV, VIX-comparable
            "vixy": round(vixy_spot, 2) if vixy_spot else None,
            "spy_price": round(spy_price, 2),
            "sma_20": round(sma_20, 2),
            "sma_50": round(sma_50, 2),
            "spy_vs_sma20_pct": spy_vs_sma20_pct,
            "spy_vs_sma50_pct": spy_vs_sma50_pct,
            "data_source": "live" if is_market_hours else "previous_close",
            "note": vol_note or ("" if is_market_hours else "Data from previous close."),
        }
    except Exception as e:
        logger.error(f"get_regime error: {e}")
        return {"error": str(e), "regime": "UNKNOWN"}


def get_price_data(ticker: str) -> dict:
    """
    Return momentum + structure data for a ticker, from Alpaca bars.
    Includes: current_price, sma_20, sma_50, volume_ratio (vs 20d avg),
              momentum_5m ('aligned'|'not_aligned'|'unknown'),
              momentum_1h ('aligned'|'not_aligned'|'unknown'),
              opening_range_breakout (bool — price broke the first 15m high on volume),
              above_sma20, above_sma50.
    """
    try:
        daily = _bars(ticker, TimeFrame.Day, 130)
        if len(daily) < 20:
            return {"error": f"Insufficient history for {ticker}", "ticker": ticker}

        closes = [float(b.close) for b in daily]
        volumes = [float(b.volume) for b in daily]
        current_price = get_spot_price(ticker) or closes[-1]
        sma_20 = sum(closes[-20:]) / 20
        sma_50 = sum(closes[-min(50, len(closes)):]) / min(50, len(closes))

        avg_vol_20 = sum(volumes[-20:]) / 20
        today_vol = volumes[-1]
        volume_ratio = round(today_vol / avg_vol_20, 2) if avg_vol_20 > 0 else 0

        # Intraday 5-minute momentum + opening range
        intraday = _bars(ticker, TimeFrame(5, TimeFrameUnit.Minute), 2)
        if len(intraday) >= 2:
            momentum_5m = "aligned" if float(intraday[-1].close) > float(intraday[-2].close) else "not_aligned"
        else:
            momentum_5m = "unknown"

        # 1-hour momentum
        hourly = _bars(ticker, TimeFrame.Hour, 7)
        if len(hourly) >= 2:
            momentum_1h = "aligned" if float(hourly[-1].close) > float(hourly[-2].close) else "not_aligned"
        else:
            momentum_1h = "unknown"

        # Opening range breakout: price above the first 15 min (3x 5m bars) high on volume
        orb = False
        if len(intraday) >= 3:
            # take the first 3 bars of the most recent session
            session_day = intraday[-1].timestamp.date()
            session_bars = [b for b in intraday if b.timestamp.date() == session_day]
            if len(session_bars) >= 3:
                orb_high = max(float(b.high) for b in session_bars[:3])
                orb = current_price > orb_high and volume_ratio > 1.5

        return {
            "ticker": ticker,
            "current_price": round(current_price, 2),
            "sma_20": round(sma_20, 2),
            "sma_50": round(sma_50, 2),
            "volume_ratio": volume_ratio,
            "momentum_5m": momentum_5m,
            "momentum_1h": momentum_1h,
            "opening_range_breakout": orb,
            "above_sma20": current_price > sma_20,
            "above_sma50": current_price > sma_50,
        }
    except Exception as e:
        logger.error(f"get_price_data error for {ticker}: {e}")
        return {"error": str(e), "ticker": ticker}


# ETFs and indexes don't have earnings — never blackout these.
ETFS_NO_EARNINGS = frozenset({
    "SPY", "QQQ", "IWM", "DIA", "VOO", "VTI", "VXUS",
    "XLF", "XLE", "XLK", "XLV", "XLI", "XLU", "XLB", "XLC", "XLY", "XLP", "XLRE",
    "GLD", "SLV", "TLT", "HYG", "EEM", "EFA", "UNG", "USO",
    "VXX", "UVXY", "SVXY", "VIXY",
    "SQQQ", "TQQQ", "SPXU", "SPXL", "UPRO", "TNA", "LABU",
    "SPXW", "SPX", "NDX", "XSP",
    "ARKK", "ARKG", "ARKF", "ARKW",
    "SMH", "SOXX", "XBI", "IBB", "KRE", "XHB",
})


def get_earnings_blackout(tickers: list) -> dict:
    """
    Return earnings-blackout status for each ticker.

    ETFs/indexes have no earnings and are always exempt. The core GEX universe is
    ETFs, so this is the normal path. Single-name underlyings are treated as
    fail-closed (blackout=True): APEX-1 does not yet wire a forward-earnings data
    source after removing yfinance, so single names are conservatively skipped
    until one is added (see plan). This is deliberate, not an oversight.
    """
    results = {}
    for ticker in tickers:
        if ticker.upper() in ETFS_NO_EARNINGS:
            results[ticker] = {
                "next_earnings": "N/A (ETF)",
                "days_until": None,
                "blackout": False,
            }
        else:
            results[ticker] = {
                "next_earnings": "unknown",
                "days_until": None,
                "blackout": True,  # FAIL-CLOSED for single names
                "note": "No forward-earnings source wired for single names — skipped for safety.",
            }
    return results
