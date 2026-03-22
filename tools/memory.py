"""APEX-1 Memory Tools — read/write all state files."""

import json
from datetime import datetime
from pathlib import Path

STATE_DIR = Path(__file__).parent.parent / "state"


def read_state() -> dict:
    """Read working memory. Always call this first in every session."""
    with open(STATE_DIR / "apex_state.json") as f:
        return json.load(f)


def write_state(updates: dict) -> dict:
    """
    Merge updates into working memory and persist to disk.
    Call at the end of every session with all capital, position,
    and notes changes. This is how memory survives across wake-ups.
    """
    state = json.loads((STATE_DIR / "apex_state.json").read_text())
    state.update(updates)
    state["last_updated"] = datetime.now().isoformat()
    (STATE_DIR / "apex_state.json").write_text(json.dumps(state, indent=2))
    return {"status": "ok", "updated_fields": list(updates.keys())}


def read_patterns() -> dict:
    """
    Read pattern library — patterns Claude has discovered and written.
    Check this before every trade to see if today's setup matches a known pattern.
    """
    with open(STATE_DIR / "pattern_library.json") as f:
        return json.load(f)


def write_pattern(pattern: dict) -> dict:
    """
    Write a newly discovered trading pattern to permanent memory.
    Only call when you have at least 5 historical trades supporting it.
    Required fields: observation, win_rate, sample_size, avg_return_pct, confidence.
    """
    lib = json.loads((STATE_DIR / "pattern_library.json").read_text())
    pattern["id"] = f"p{lib['total_patterns'] + 1:03d}"
    pattern["created_at"] = datetime.now().isoformat()
    if "active" not in pattern:
        pattern["active"] = True
    if "last_seen" not in pattern:
        pattern["last_seen"] = datetime.now().strftime("%Y-%m-%d")
    lib["patterns"].append(pattern)
    lib["total_patterns"] += 1
    lib["last_updated"] = datetime.now().isoformat()
    (STATE_DIR / "pattern_library.json").write_text(json.dumps(lib, indent=2))
    return {"status": "ok", "pattern_id": pattern["id"]}


def read_signal_performance() -> dict:
    """
    Read rolling attribution stats per signal source.
    Use this in every evolution cycle and postmarket session.
    """
    with open(STATE_DIR / "signal_performance.json") as f:
        return json.load(f)


def update_signal_performance(source: str, won: bool, return_pct: float) -> dict:
    """
    Update rolling win rate for a signal source after a trade closes.
    Call this in postmarket for every closed trade.
    source: 'unusual_whales' | 'ml_signal' | 'price_momentum' |
            'dual_source_uw_ml' | 'triple_source_all'
    """
    perf = json.loads((STATE_DIR / "signal_performance.json").read_text())
    if source not in perf:
        return {"error": f"Unknown source: {source}", "status": "failed"}
    s = perf[source]
    s["trades"] = (s["trades"] or 0) + 1
    s["wins"] = (s["wins"] or 0) + (1 if won else 0)
    s["win_rate"] = round(s["wins"] / s["trades"], 3)
    prev = s["avg_return_pct"] or 0
    s["avg_return_pct"] = round(
        (prev * (s["trades"] - 1) + return_pct) / s["trades"], 2
    )
    (STATE_DIR / "signal_performance.json").write_text(json.dumps(perf, indent=2))
    return {"status": "ok", "source": source, "new_win_rate": s["win_rate"]}
