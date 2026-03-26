"""APEX-1 Market Tools — regime classification, price data, earnings blackout."""

import logging
import time
from datetime import date as date_type, datetime, timedelta

import numpy as np
import pytz
import yfinance as yf

logger = logging.getLogger("apex")

_last_yf_call_time = 0.0


def _rate_limit_yf():
    global _last_yf_call_time
    elapsed = time.time() - _last_yf_call_time
    if elapsed < 0.3:
        time.sleep(0.3 - elapsed)
    _last_yf_call_time = time.time()


def get_regime() -> dict:
    """
    Classify current market regime. Call this first in pre-market.
    Returns: regime ('RISK_ON'|'NEUTRAL'|'RISK_OFF'), vix, spy_price,
             spy_vs_sma20_pct, spy_vs_sma50_pct.

    Logic:
      VIX > 28                          -> RISK_OFF
      VIX 20-28 OR spy below sma20      -> NEUTRAL
      VIX < 20 AND spy above sma20      -> RISK_ON
    """
    try:
        # Get VIX
        _rate_limit_yf()
        vix_ticker = yf.Ticker("^VIX")
        vix_hist = vix_ticker.history(period="1d")
        if vix_hist.empty:
            return {"error": "Could not fetch VIX data", "regime": "UNKNOWN"}
        vix = float(vix_hist["Close"].iloc[-1])

        # Get SPY with enough history for SMA50
        _rate_limit_yf()
        spy = yf.Ticker("SPY")
        spy_hist = spy.history(period="3mo")
        if len(spy_hist) < 50:
            return {"error": "Insufficient SPY history", "regime": "UNKNOWN"}

        spy_price = float(spy_hist["Close"].iloc[-1])
        sma_20 = float(spy_hist["Close"].tail(20).mean())
        sma_50 = float(spy_hist["Close"].tail(50).mean())

        spy_vs_sma20_pct = round((spy_price - sma_20) / sma_20 * 100, 2)
        spy_vs_sma50_pct = round((spy_price - sma_50) / sma_50 * 100, 2)

        # Regime classification
        if vix > 28:
            regime = "RISK_OFF"
        elif vix >= 20 or spy_price < sma_20:
            regime = "NEUTRAL"
        else:
            regime = "RISK_ON"

        et = pytz.timezone("America/New_York")
        now_et = datetime.now(et)
        market_open = now_et.hour >= 9 and now_et.minute >= 30
        market_close = now_et.hour >= 16
        is_market_hours = market_open and not market_close and now_et.weekday() < 5

        return {
            "regime": regime,
            "vix": round(vix, 2),
            "spy_price": round(spy_price, 2),
            "sma_20": round(sma_20, 2),
            "sma_50": round(sma_50, 2),
            "spy_vs_sma20_pct": spy_vs_sma20_pct,
            "spy_vs_sma50_pct": spy_vs_sma50_pct,
            "data_source": "live" if is_market_hours else "previous_close",
            "note": "" if is_market_hours else "Data from previous close. Verify against premarket activity.",
        }
    except Exception as e:
        logger.error(f"get_regime error: {e}")
        return {"error": str(e), "regime": "UNKNOWN"}


def get_price_data(ticker: str) -> dict:
    """
    Return momentum + structure data for a ticker.
    Includes: current_price, sma_20, sma_50, volume_ratio (vs 20d avg),
              momentum_5m ('aligned'|'not_aligned'),
              momentum_1h ('aligned'|'not_aligned'),
              iv_rank (0-100, estimated from option chain range),
              opening_range_breakout (bool — did price break 15m ORB high with volume?)
    """
    try:
        _rate_limit_yf()
        tk = yf.Ticker(ticker)

        # Daily data for SMAs and volume
        daily = tk.history(period="3mo")
        if len(daily) < 20:
            return {"error": f"Insufficient history for {ticker}"}

        current_price = float(daily["Close"].iloc[-1])
        sma_20 = float(daily["Close"].tail(20).mean())
        sma_50 = float(daily["Close"].tail(min(50, len(daily))).mean())

        # Volume ratio
        avg_vol_20 = float(daily["Volume"].tail(20).mean())
        today_vol = float(daily["Volume"].iloc[-1])
        volume_ratio = round(today_vol / avg_vol_20, 2) if avg_vol_20 > 0 else 0

        # Intraday momentum from 5m bars
        intraday = tk.history(period="1d", interval="5m")
        if len(intraday) >= 2:
            last_5m_close = float(intraday["Close"].iloc[-1])
            prev_5m_close = float(intraday["Close"].iloc[-2])
            momentum_5m = "aligned" if last_5m_close > prev_5m_close else "not_aligned"
        else:
            momentum_5m = "unknown"

        # 1h momentum from hourly bars
        hourly = tk.history(period="5d", interval="1h")
        if len(hourly) >= 2:
            last_1h = float(hourly["Close"].iloc[-1])
            prev_1h = float(hourly["Close"].iloc[-2])
            momentum_1h = "aligned" if last_1h > prev_1h else "not_aligned"
        else:
            momentum_1h = "unknown"

        # Opening range breakout — check if current price > first 15min high
        orb = False
        if len(intraday) >= 3:
            orb_high = float(intraday["High"].iloc[:3].max())  # First 15 mins (3x 5m bars)
            orb = current_price > orb_high and volume_ratio > 1.5

        # IV chain percentile estimate from option chain (NOT historical IV rank)
        iv_chain_percentile = _estimate_iv_rank(tk)

        return {
            "ticker": ticker,
            "current_price": round(current_price, 2),
            "sma_20": round(sma_20, 2),
            "sma_50": round(sma_50, 2),
            "volume_ratio": volume_ratio,
            "momentum_5m": momentum_5m,
            "momentum_1h": momentum_1h,
            "iv_chain_percentile": iv_chain_percentile,
            "opening_range_breakout": orb,
            "above_sma20": current_price > sma_20,
            "above_sma50": current_price > sma_50,
        }
    except Exception as e:
        logger.error(f"get_price_data error for {ticker}: {e}")
        return {"error": str(e), "ticker": ticker}


def _estimate_iv_rank(tk) -> int:
    """Estimate IV chain percentile from option chain implied volatilities.

    NOTE: This is NOT a historical IV rank. It measures where the median IV
    sits within the cross-strike IV range of the nearest expiry chain.
    A true historical IV rank would require 52-week IV history, which is not
    available here. This metric is exposed as 'iv_chain_percentile' to avoid
    confusion with the standard definition of IV rank.
    """
    try:
        expirations = tk.options
        if not expirations:
            return -1

        # Use nearest expiration
        chain = tk.option_chain(expirations[0])
        calls = chain.calls
        if calls.empty or "impliedVolatility" not in calls.columns:
            return -1

        ivs = calls["impliedVolatility"].dropna()
        if len(ivs) < 3:
            return -1

        current_iv = float(ivs.median())
        # Where current (median) IV sits within the cross-strike IV range of this chain
        iv_min = float(ivs.min())
        iv_max = float(ivs.max())
        if iv_max == iv_min:
            return 50
        rank = int((current_iv - iv_min) / (iv_max - iv_min) * 100)
        return max(0, min(100, rank))
    except Exception:
        return -1


# ETFs and indexes don't have earnings — never blackout these
ETFS_NO_EARNINGS = frozenset({
    "SPY", "QQQ", "IWM", "DIA", "VOO", "VTI", "VXUS",
    "XLF", "XLE", "XLK", "XLV", "XLI", "XLU", "XLB", "XLC", "XLY", "XLP", "XLRE",
    "GLD", "SLV", "TLT", "HYG", "EEM", "EFA", "UNG", "USO",
    "VXX", "UVXY", "SVXY",
    "SQQQ", "TQQQ", "SPXU", "SPXL", "UPRO", "TNA", "LABU",
    "SPXW", "SPX", "NDX", "XSP",
    "ARKK", "ARKG", "ARKF", "ARKW",
    "SMH", "SOXX", "XBI", "IBB", "KRE", "XHB",
})


def get_earnings_blackout(tickers: list) -> dict:
    """
    Return next earnings date for each ticker.
    Flag as blackout=True if earnings within 3 calendar days.
    Never trade a blacked-out ticker.
    ETFs are always exempt (they don't have earnings).
    """
    results = {}
    now = datetime.now()

    for ticker in tickers:
        # ETFs don't have earnings — always safe
        if ticker.upper() in ETFS_NO_EARNINGS:
            results[ticker] = {
                "next_earnings": "N/A (ETF)",
                "days_until": None,
                "blackout": False,
            }
            continue

        try:
            _rate_limit_yf()
            tk = yf.Ticker(ticker)
            cal = tk.calendar
            if cal is not None and not (hasattr(cal, 'empty') and cal.empty):
                # yfinance returns calendar as a dict or DataFrame
                if isinstance(cal, dict):
                    earnings_date = cal.get("Earnings Date")
                    if isinstance(earnings_date, list) and len(earnings_date) > 0:
                        earnings_date = earnings_date[0]
                else:
                    # DataFrame format
                    if "Earnings Date" in cal.columns:
                        earnings_date = cal["Earnings Date"].iloc[0]
                    elif "Earnings Date" in cal.index:
                        earnings_date = cal.loc["Earnings Date"].iloc[0]
                    else:
                        earnings_date = None

                if earnings_date is not None:
                    if isinstance(earnings_date, date_type):
                        ed = earnings_date  # Already a date object
                    elif hasattr(earnings_date, "date"):
                        ed = earnings_date.date()  # datetime → date
                    elif isinstance(earnings_date, str):
                        ed = datetime.strptime(earnings_date, "%Y-%m-%d").date()
                    else:
                        ed = None

                    if ed:
                        days_until = (ed - now.date()).days
                        results[ticker] = {
                            "next_earnings": str(ed),
                            "days_until": days_until,
                            "blackout": abs(days_until) <= 3,
                        }
                        continue

            results[ticker] = {
                "next_earnings": "unknown",
                "days_until": None,
                "blackout": True,  # FAIL-CLOSED
                "note": "Cannot determine earnings date — treating as blackout for safety",
            }
        except Exception as e:
            logger.error(f"Earnings check error for {ticker}: {e}")
            results[ticker] = {
                "next_earnings": "error",
                "days_until": None,
                "blackout": True,  # FAIL-CLOSED
                "error": str(e),
                "note": "Earnings data unavailable — treating as blackout for safety",
            }

    return results
