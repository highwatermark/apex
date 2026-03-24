"""APEX-1 ML Signal Tool — reads autoresearch output with decay detection."""

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger("apex")

ML_SIGNAL_PATH = Path(__file__).parent.parent / "state" / "ml_signals.json"
SIGNAL_PERF_PATH = Path(__file__).parent.parent / "state" / "signal_performance.json"


def get_ml_signals() -> dict:
    """
    Read autoresearch ML output from the signal file.

    Schema expected: { ticker, direction, confidence, timestamp }

    Freshness check: reject signal if timestamp > 4 hours old.

    Decay check: read signal_performance.json and compute:
      - If ml_signal.win_rate < 0.40 over 10+ trades:
          decay_severity = 'high', weight_adj = -0.15
          recommendation = 'Reduce ML weight. Require UW confirmation.'
      - If ml_signal.win_rate < 0.50 over 10+ trades:
          decay_severity = 'medium', weight_adj = -0.08

    Return: {
      "signals": [...],
      "decay_flag": bool,
      "decay_severity": null | 'medium' | 'high',
      "weight_adj": float,
      "recommendation": str,
      "stale": bool
    }

    Never crash if file missing — return signals:[], stale:true.
    Claude will reason about reduced signal coverage.
    """
    result = {
        "signals": [],
        "decay_flag": False,
        "decay_severity": None,
        "weight_adj": 0.0,
        "recommendation": "",
        "stale": False,
    }

    # Read ML signal file
    try:
        if not ML_SIGNAL_PATH.exists():
            result["stale"] = True
            result["recommendation"] = "ML signal file not found. Operating without ML signals."
            return result

        data = json.loads(ML_SIGNAL_PATH.read_text())

        # Handle multiple formats:
        # - New format: {"signals": [...], "generated_at": "..."}
        # - Legacy list: [{"ticker": ..., "confidence": ...}, ...]
        # - Legacy single: {"ticker": ..., "confidence": ...}
        if isinstance(data, dict) and "signals" in data:
            signals = data["signals"]
        elif isinstance(data, list):
            signals = data
        else:
            signals = [data]

        # Freshness check
        now = datetime.now(timezone.utc)
        fresh_signals = []
        for sig in signals:
            ts = sig.get("timestamp")
            if ts:
                try:
                    sig_time = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                except (ValueError, AttributeError):
                    try:
                        sig_time = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                    except (ValueError, AttributeError):
                        sig_time = now  # Can't parse, treat as fresh

                age_hours = (now - sig_time).total_seconds() / 3600
                if age_hours > 4:
                    continue  # Skip stale signal
            fresh_signals.append(sig)

        if not fresh_signals and signals:
            result["stale"] = True
            result["recommendation"] = "All ML signals are stale (>4h old). Operating without ML signals."
        else:
            result["signals"] = fresh_signals

    except (json.JSONDecodeError, Exception) as e:
        logger.error(f"ML signal read error: {e}")
        result["stale"] = True
        result["recommendation"] = f"ML signal read error: {e}"

    # Decay check from signal performance
    try:
        if SIGNAL_PERF_PATH.exists():
            perf = json.loads(SIGNAL_PERF_PATH.read_text())
            ml = perf.get("ml_signal", {})
            trades = ml.get("trades") or 0
            win_rate = ml.get("win_rate")

            if trades >= 10 and win_rate is not None:
                if win_rate < 0.40:
                    result["decay_flag"] = True
                    result["decay_severity"] = "high"
                    result["weight_adj"] = -0.15
                    result["recommendation"] = (
                        "ML signal decay HIGH: win rate {:.1%} over {} trades. "
                        "Reduce ML weight by 15%. Require UW confirmation for all trades."
                    ).format(win_rate, trades)
                elif win_rate < 0.50:
                    result["decay_flag"] = True
                    result["decay_severity"] = "medium"
                    result["weight_adj"] = -0.08
                    result["recommendation"] = (
                        "ML signal decay MEDIUM: win rate {:.1%} over {} trades. "
                        "Reduce ML weight by 8%."
                    ).format(win_rate, trades)
    except Exception as e:
        logger.error(f"ML decay check error: {e}")

    return result
