"""APEX-1 Signal Engine — GEX + momentum, fully owned and computed from Alpaca.

Replaces the old Unusual Whales scorer and the ML-signal reader. Two layers:

  Structural (leading)  : the dealer-gamma map from tools.gex — regime, zero-gamma
                          flip, call/put walls.
  Trigger (confirming)  : momentum/volume/structure from tools.market.

generate_signals() runs pre-market (8:15am via scheduler), scores each universe
ticker, and writes state/signals.json. get_signals() is the in-session tool the
agent calls; it applies a freshness check and performance-decay gating.

Calls only. Long-call setups:
  - negative_gamma_breakout : negative GEX, spot above the flip, momentum up
                              (dealers amplify → trend continuation higher)
  - positive_gamma_drift    : positive GEX, spot below the call wall with room,
                              momentum up (drift up toward the call-wall magnet)
"""

import json
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from config import GEX_UNIVERSE
from tools.gex import compute_gex
from tools.market import get_price_data

logger = logging.getLogger("apex")

SIGNAL_PATH = Path(__file__).parent.parent / "state" / "signals.json"
SIGNAL_PERF_PATH = Path(__file__).parent.parent / "state" / "signal_performance.json"

MIN_CONFIDENCE = 0.45      # below this, not a tradable candidate
TARGET_DTE = 7             # preferred days-to-expiry for the call (3-7 DTE band)
FRESHNESS_HOURS = 4        # signals older than this are stale


def _score_candidate(gex: dict, price: dict) -> dict | None:
    """Combine a gamma map and momentum read into a scored long-call candidate.

    Returns a signal dict, or None if there is no valid long setup.
    """
    if "error" in gex or "error" in price:
        return None

    spot = gex.get("spot", 0.0)
    regime = gex.get("gamma_regime")
    flip = gex.get("zero_gamma_flip")
    call_wall = gex.get("call_wall")

    mom_5m = price.get("momentum_5m")
    mom_1h = price.get("momentum_1h")
    momentum_up = (mom_5m == "aligned") or (mom_1h == "aligned")
    above_sma20 = price.get("above_sma20", False)
    orb = price.get("opening_range_breakout", False)
    vol_ratio = price.get("volume_ratio", 0.0)

    setup = None
    confidence = 0.0

    if regime == "negative" and flip and spot > flip and momentum_up:
        setup = "negative_gamma_breakout"
        confidence += 0.30
    elif regime == "positive" and call_wall and spot < call_wall * 0.995 and momentum_up:
        setup = "positive_gamma_drift"
        confidence += 0.20
    else:
        return None  # no long setup

    # Trigger confirmation
    if mom_5m == "aligned":
        confidence += 0.10
    if mom_1h == "aligned":
        confidence += 0.10
    if orb:
        confidence += 0.15
    if vol_ratio and vol_ratio > 1.5:
        confidence += 0.10
    if above_sma20:
        confidence += 0.10

    # Penalty: little room left to the call wall (capped upside)
    if call_wall and spot >= call_wall * 0.997:
        confidence -= 0.15

    confidence = round(max(0.0, min(1.0, confidence)), 3)
    if confidence < MIN_CONFIDENCE:
        return None

    sources = ["gex_breakout" if setup == "negative_gamma_breakout" else "gex_drift"]
    if momentum_up:
        sources.append("momentum")

    return {
        "ticker": gex["ticker"],
        "direction": "call",
        "confidence": confidence,
        "setup": setup,
        "signal_sources": ",".join(sources),
        "gamma_regime": regime,
        "net_gex": gex.get("net_gex"),
        "spot": spot,
        "zero_gamma_flip": flip,
        "call_wall": call_wall,
        "put_wall": gex.get("put_wall"),
        "momentum_5m": mom_5m,
        "momentum_1h": mom_1h,
        "opening_range_breakout": orb,
        "volume_ratio": vol_ratio,
        "above_sma20": above_sma20,
        "target_dte": TARGET_DTE,
        "target_expiry": (date.today() + timedelta(days=TARGET_DTE)).isoformat(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def generate_signals() -> dict:
    """Score every universe ticker, write state/signals.json, return a summary."""
    logger.info("Signal engine: building GEX + momentum candidates...")
    candidates = []
    for ticker in GEX_UNIVERSE:
        gex = compute_gex(ticker)
        price = get_price_data(ticker)
        sig = _score_candidate(gex, price)
        if sig:
            candidates.append(sig)

    candidates.sort(key=lambda x: x["confidence"], reverse=True)

    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "universe": GEX_UNIVERSE,
        "min_confidence": MIN_CONFIDENCE,
        "signals_accepted": len(candidates),
        "signals": candidates,
    }
    SIGNAL_PATH.write_text(json.dumps(output, indent=2, default=str))
    logger.info(f"Signal engine: wrote {len(candidates)} candidates to {SIGNAL_PATH}")

    return {
        "status": "ok",
        "signals_accepted": len(candidates),
        "top_signals": [
            {"ticker": s["ticker"], "setup": s["setup"], "confidence": s["confidence"]}
            for s in candidates[:5]
        ],
    }


def _decay_check() -> dict:
    """Read signal_performance and flag decay on the gamma/momentum sources.

    high  : any active source win_rate < 0.40 over 10+ trades.
    medium: any active source win_rate < 0.50 over 10+ trades.
    """
    result = {"decay_flag": False, "decay_severity": None, "recommendation": ""}
    try:
        if not SIGNAL_PERF_PATH.exists():
            return result
        perf = json.loads(SIGNAL_PERF_PATH.read_text())
        worst = None
        for source, s in perf.items():
            trades = (s or {}).get("trades") or 0
            wr = (s or {}).get("win_rate")
            if trades >= 10 and wr is not None:
                if wr < 0.40:
                    worst = ("high", source, wr, trades)
                    break
                elif wr < 0.50 and worst is None:
                    worst = ("medium", source, wr, trades)
        if worst:
            sev, source, wr, trades = worst
            result["decay_flag"] = True
            result["decay_severity"] = sev
            result["recommendation"] = (
                f"Signal decay {sev.upper()}: {source} win rate {wr:.1%} over {trades} trades. "
                + ("Halt this source until re-validated." if sev == "high"
                   else "Reduce size and require strong momentum confirmation.")
            )
    except Exception as e:
        logger.error(f"Decay check error: {e}")
    return result


def get_signals() -> dict:
    """
    Read today's GEX + momentum candidates with a freshness check and decay gating.

    Returns:
      {
        signals: [...],            # fresh candidates only
        stale: bool,               # true if file missing or all signals > 4h old
        decay_flag, decay_severity, recommendation
      }
    Never raises — on any failure returns an empty, stale result so the agent can
    reason about reduced signal coverage.
    """
    result = {
        "signals": [],
        "stale": False,
        "decay_flag": False,
        "decay_severity": None,
        "recommendation": "",
    }

    try:
        if not SIGNAL_PATH.exists():
            result["stale"] = True
            result["recommendation"] = "Signal file not found. Operating without GEX signals."
            result.update(_decay_check())
            return result

        data = json.loads(SIGNAL_PATH.read_text())
        signals = data.get("signals", []) if isinstance(data, dict) else []

        now = datetime.now(timezone.utc)
        fresh = []
        for sig in signals:
            ts = sig.get("timestamp")
            if ts:
                try:
                    sig_time = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                    if (now - sig_time).total_seconds() / 3600 > FRESHNESS_HOURS:
                        continue
                except (ValueError, AttributeError):
                    pass  # unparseable timestamp — treat as fresh
            fresh.append(sig)

        if not fresh and signals:
            result["stale"] = True
            result["recommendation"] = "All signals are stale (>4h old). Operating without GEX signals."
        else:
            result["signals"] = fresh

    except Exception as e:
        logger.error(f"get_signals error: {e}")
        result["stale"] = True
        result["recommendation"] = f"Signal read error: {e}"

    result.update(_decay_check())
    return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(json.dumps(generate_signals(), indent=2))
