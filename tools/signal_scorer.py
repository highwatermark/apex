"""APEX-1 Live Signal Scorer — scores UW flow alerts using autoresearch-optimized parameters.

Bridges autoresearch-momentum's research findings (Sharpe 8.60, 64% WR) into live signals
that APEX-1's get_ml_signals() tool can read.

Performance baselines (from autoresearch-momentum Run 2, promoted config):
  - Test Sharpe: 8.60
  - Win rate: 64.4%
  - Profit factor: 5.03
  - Max drawdown: 1.1%
  - Max consecutive losses: 3

Runs at 8:15am ET via scheduler, writes to state/ml_signals.json.
"""

import json
import logging
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

logger = logging.getLogger("apex")

OUTPUT_PATH = Path(__file__).parent.parent / "state" / "ml_signals.json"
UW_FLOW_URL = "https://api.unusualwhales.com/api/option-trades/flow-alerts"

# OCC symbol parser
_OCC_PATTERN = re.compile(r"^([A-Z]{1,6})(\d{6})([CP])(\d{8})$")

# ============================================================================
# OPTIMIZED PARAMETERS — from autoresearch-momentum Sharpe 8.60 promoted config
# DO NOT change these without re-running the research loop
# ============================================================================

SCORING_WEIGHTS = {
    "sweep": 2, "floor": 0, "opening": 2,
    "vol_oi_tier1": 1, "vol_oi_tier2": 1,
    "premium_tier1": 2, "premium_tier2": 4,
    "direction_tier1": 1, "direction_tier2": 2,
    "singleleg": 1, "block_trade": 1,
    "iv_rank_penalty": -3, "dte_tier1_penalty": -1, "dte_tier2_penalty": -2,
    "earnings_penalty": -2,
}

SCORING_THRESHOLDS = {
    "min_score": 6, "iv_rank": 70,
    "vol_oi_tier1": 1.5, "vol_oi_tier2": 3.0,
    "premium_tier1": 250_000, "premium_tier2": 500_000,
    "direction_tier1": 0.75, "direction_tier2": 0.90,
    "dte_tier1": 14, "dte_tier2": 6,
}

# Tickers that tested negative in research — hard exclude
EXCLUDED_TICKERS = frozenset({
    "TSLA", "MSTR", "SMH", "SNDK", "GOOG", "NVDA",
    # ETFs and indexes excluded from research
    "SPY", "QQQ", "IWM", "DIA", "SPX", "SPXW", "NDX", "XSP",
    "XLF", "XLE", "XLK", "XLV", "XLI", "XLU", "XLB", "XLC", "XLY", "XLP", "XLRE",
    "GLD", "SLV", "TLT", "HYG", "EEM", "EFA", "UNG",
    "VXX", "UVXY", "SVXY", "SQQQ", "TQQQ", "SPXU", "SPXL", "UPRO",
    "AMC", "GME", "BBBY", "MULN", "HYMC", "MMAT", "ATER", "DWAC", "WISH",
})

TICKER_WEIGHTS = {"TSLA": -100, "MSTR": -100, "SMH": -100, "SNDK": -100, "GOOG": -100, "NVDA": -100}

MIN_SCORE = 6
MAX_SCORE = 15  # Theoretical max for confidence normalization


# ============================================================================
# SCORING FUNCTION — ported from autoresearch-momentum/prepare.py:score_signal
# ============================================================================

def score_signal(signal: dict) -> tuple[int, list[str]]:
    """Score a signal using the optimized Sharpe 8.60 parameters.
    Returns (score, breakdown_list).
    """
    w = SCORING_WEIGHTS
    t = SCORING_THRESHOLDS
    score = 0
    breakdown = []

    # Only score CALLs
    if signal.get("option_type", "").upper() != "CALL":
        return 0, ["not_call:blocked"]

    # Reward indicators
    order_type = signal.get("order_type", "").lower()

    if "sweep" in order_type:
        score += w["sweep"]
        breakdown.append(f"sweep:+{w['sweep']}")

    if "floor" in order_type:
        score += w["floor"]
        breakdown.append(f"floor:+{w['floor']}")

    if "open" in order_type:
        score += w["opening"]
        breakdown.append(f"opening:+{w['opening']}")

    # Vol/OI tiers
    vol_oi = signal.get("vol_oi_ratio", 0)
    if vol_oi >= t["vol_oi_tier2"]:
        score += w["vol_oi_tier1"] + w["vol_oi_tier2"]
        breakdown.append(f"vol_oi>={t['vol_oi_tier2']}:+{w['vol_oi_tier1'] + w['vol_oi_tier2']}")
    elif vol_oi >= t["vol_oi_tier1"]:
        score += w["vol_oi_tier1"]
        breakdown.append(f"vol_oi>={t['vol_oi_tier1']}:+{w['vol_oi_tier1']}")

    # Premium tiers
    premium = signal.get("premium", 0)
    if premium >= t["premium_tier2"]:
        score += w["premium_tier2"]
        breakdown.append(f"premium>=${t['premium_tier2']}:+{w['premium_tier2']}")
    elif premium >= t["premium_tier1"]:
        score += w["premium_tier1"]
        breakdown.append(f"premium>=${t['premium_tier1']}:+{w['premium_tier1']}")

    # Directional conviction
    directional_pct = signal.get("directional_pct", 0)
    directional_side = signal.get("directional_side", "")
    if directional_pct >= t["direction_tier2"]:
        score += w["direction_tier2"]
        breakdown.append(f"direction>={t['direction_tier2']}({directional_side}):+{w['direction_tier2']}")
    elif directional_pct >= t["direction_tier1"]:
        score += w["direction_tier1"]
        breakdown.append(f"direction>={t['direction_tier1']}({directional_side}):+{w['direction_tier1']}")

    # Single leg bonus
    if signal.get("has_singleleg") and not signal.get("has_multileg"):
        score += w["singleleg"]
        breakdown.append(f"singleleg:+{w['singleleg']}")

    # Block trade bonus (low trade count = institutional)
    trade_count = signal.get("trade_count", 0)
    if 0 < trade_count < 10:
        score += w["block_trade"]
        breakdown.append(f"block({trade_count}trades):+{w['block_trade']}")

    # Penalty: IV rank
    iv_rank = signal.get("iv_rank", 0)
    if iv_rank > t["iv_rank"]:
        score += w["iv_rank_penalty"]
        breakdown.append(f"iv_rank>{t['iv_rank']}:{w['iv_rank_penalty']}")

    # Penalty: DTE
    dte = signal.get("dte", 0)
    if dte < t["dte_tier2"]:
        score += w["dte_tier2_penalty"]
        breakdown.append(f"dte<{t['dte_tier2']}:{w['dte_tier2_penalty']}")
    elif dte < t["dte_tier1"]:
        score += w["dte_tier1_penalty"]
        breakdown.append(f"dte<{t['dte_tier1']}:{w['dte_tier1_penalty']}")

    # Penalty: near earnings
    next_earnings = signal.get("next_earnings_date", "")
    if next_earnings:
        try:
            earnings_date = date.fromisoformat(next_earnings)
            days_to_earnings = (earnings_date - date.today()).days
            if 0 <= days_to_earnings < 7:
                score += w["earnings_penalty"]
                breakdown.append(f"earnings_in_{days_to_earnings}d:{w['earnings_penalty']}")
        except (ValueError, TypeError):
            pass

    # Ticker-specific weights (research exclusions)
    ticker = signal.get("ticker", "")
    if ticker in TICKER_WEIGHTS:
        tw = TICKER_WEIGHTS[ticker]
        score += tw
        breakdown.append(f"ticker({ticker}):{tw:+d}")

    return score, breakdown


# ============================================================================
# UW FLOW FETCHING — adapted from autoresearch-momentum/download_signals.py
# ============================================================================

def _parse_flow_alert(item: dict) -> dict | None:
    """Parse a UW flow alert into the signal format the scorer expects."""
    ticker = (item.get("ticker", "") or "").upper().strip()
    if not ticker or ticker in EXCLUDED_TICKERS:
        return None

    # Parse OCC symbol for expiry/strike
    occ_sym = item.get("option_chain", "") or ""
    parsed = None
    if occ_sym:
        m = _OCC_PATTERN.match(occ_sym.strip().upper())
        if m:
            t, yymmdd, cp, strike_raw = m.groups()
            try:
                exp = datetime.strptime(yymmdd, "%y%m%d").date()
                parsed = {
                    "option_type": "CALL" if cp == "C" else "PUT",
                    "strike": int(strike_raw) / 1000.0,
                    "expiration": exp.isoformat(),
                }
            except ValueError:
                pass

    if parsed:
        option_type = parsed["option_type"]
        strike = parsed["strike"]
        expiration = parsed["expiration"]
    else:
        option_type = "CALL"
        strike = float(item.get("strike", 0) or 0)
        expiration = item.get("expiry", "") or ""
        if not strike or not expiration:
            return None

    if option_type != "CALL":
        return None

    premium = float(item.get("total_premium", 0) or item.get("premium", 0) or 0)
    if premium <= 0:
        return None

    volume = int(float(item.get("volume", 0) or 0))
    oi = int(float(item.get("open_interest", 0) or 0))
    vol_oi = float(item.get("volume_oi_ratio", 0) or 0)
    if vol_oi <= 0 and oi > 0:
        vol_oi = round(volume / oi, 2)

    try:
        exp_date = date.fromisoformat(expiration)
        dte = (exp_date - date.today()).days
    except (ValueError, TypeError):
        dte = 0

    # DTE filter: 3-14 days
    if dte < 3 or dte > 14:
        return None

    underlying_price = float(item.get("underlying_price", 0) or 0)

    # Order type from flags
    order_parts = []
    if item.get("has_sweep", False):
        order_parts.append("sweep")
    if item.get("has_floor", False):
        order_parts.append("floor")
    if item.get("all_opening_trades", False):
        order_parts.append("open")
    order_type = " ".join(order_parts) if order_parts else "regular"

    # Directional conviction
    ask_prem = float(item.get("total_ask_side_prem", 0) or 0)
    bid_prem = float(item.get("total_bid_side_prem", 0) or 0)
    total_side = ask_prem + bid_prem
    if total_side > 0:
        directional_pct = round(max(ask_prem, bid_prem) / total_side, 4)
    else:
        directional_pct = 0.0
    directional_side = "ASK" if ask_prem >= bid_prem else "BID"

    has_singleleg = bool(item.get("has_singleleg", False))
    has_multileg = bool(item.get("has_multileg", False))
    trade_count = int(float(item.get("trade_count", 0) or 0))
    created_at = item.get("created_at", "") or ""

    return {
        "signal_id": item.get("id", uuid4().hex[:16]),
        "ticker": ticker,
        "strike": strike,
        "expiration": expiration,
        "premium": premium,
        "volume": volume,
        "open_interest": oi,
        "vol_oi_ratio": vol_oi,
        "option_type": option_type,
        "order_type": order_type,
        "underlying_price": underlying_price,
        "iv_rank": 0.0,
        "dte": dte,
        "score": 0,
        "accepted": False,
        "created_at": created_at,
        "directional_pct": directional_pct,
        "directional_side": directional_side,
        "has_singleleg": has_singleleg,
        "has_multileg": has_multileg,
        "trade_count": trade_count,
        "next_earnings_date": item.get("next_earnings_date", "") or "",
        "bid": float(item.get("bid", 0) or 0),
        "ask": float(item.get("ask", 0) or 0),
    }


def fetch_live_flow(min_premium: int = 100_000, limit: int = 200) -> list[dict]:
    """Fetch current UW flow alerts and parse into signal format."""
    api_key = os.getenv("UNUSUAL_WHALES_API_KEY")
    if not api_key:
        logger.error("UW API key not configured for signal scorer")
        return []

    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
    params = {
        "limit": limit,
        "is_call": "true",
        "is_put": "false",
        "is_ask_side": "true",
        "min_premium": min_premium,
    }

    try:
        resp = requests.get(UW_FLOW_URL, headers=headers, params=params, timeout=20)
        resp.raise_for_status()
        items = resp.json().get("data", [])
    except Exception as e:
        logger.error(f"Signal scorer UW fetch failed: {e}")
        return []

    signals = []
    for item in items:
        parsed = _parse_flow_alert(item)
        if parsed:
            signals.append(parsed)

    return signals


# ============================================================================
# MAIN: Score + Filter + Write
# ============================================================================

def score_to_confidence(score: int) -> float:
    """Convert raw score to 0.0-1.0 confidence. Score 6 = 0.60, 10 = 0.85, 12+ = 1.0."""
    if score <= 0:
        return 0.0
    # Linear mapping: MIN_SCORE(6) -> 0.60, MAX_SCORE(15) -> 1.0
    confidence = 0.60 + (score - MIN_SCORE) * (0.40 / (MAX_SCORE - MIN_SCORE))
    return round(min(1.0, max(0.0, confidence)), 3)


def generate_signals() -> dict:
    """Main entry point: fetch live flow, score, filter, write output file.
    Returns summary dict for logging/telegram.
    """
    logger.info("Signal scorer: fetching live UW flow...")
    raw_signals = fetch_live_flow()
    logger.info(f"Signal scorer: {len(raw_signals)} signals after parsing/filtering")

    scored = []
    for sig in raw_signals:
        score, breakdown = score_signal(sig)
        sig["score"] = score
        sig["score_breakdown"] = breakdown
        sig["accepted"] = score >= MIN_SCORE
        if sig["accepted"]:
            scored.append(sig)

    # Sort by score descending
    scored.sort(key=lambda x: x["score"], reverse=True)

    # Convert to APEX-1's expected format
    output_signals = []
    for sig in scored:
        output_signals.append({
            "ticker": sig["ticker"],
            "direction": "call",
            "confidence": score_to_confidence(sig["score"]),
            "score": sig["score"],
            "score_breakdown": sig["score_breakdown"],
            "strike": sig["strike"],
            "expiration": sig["expiration"],
            "dte": sig["dte"],
            "premium": sig["premium"],
            "underlying_price": sig["underlying_price"],
            "vol_oi_ratio": sig["vol_oi_ratio"],
            "directional_pct": sig["directional_pct"],
            "order_type": sig["order_type"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })

    # Write output
    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "signals_fetched": len(raw_signals),
        "signals_accepted": len(output_signals),
        "min_score": MIN_SCORE,
        "signals": output_signals,
    }

    OUTPUT_PATH.write_text(json.dumps(output, indent=2))
    logger.info(
        f"Signal scorer: wrote {len(output_signals)} signals to {OUTPUT_PATH} "
        f"(top: {output_signals[0]['ticker']} score={output_signals[0]['score']} "
        f"conf={output_signals[0]['confidence']})" if output_signals else
        f"Signal scorer: wrote 0 signals to {OUTPUT_PATH}"
    )

    return {
        "status": "ok",
        "signals_fetched": len(raw_signals),
        "signals_accepted": len(output_signals),
        "top_signals": [
            {"ticker": s["ticker"], "score": s["score"], "confidence": s["confidence"]}
            for s in output_signals[:5]
        ],
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = generate_signals()
    print(json.dumps(result, indent=2))
