"""APEX-1 Memory Tools — read/write all state files with locking and validation."""

import json
from datetime import datetime
from pathlib import Path
from filelock import FileLock

STATE_DIR = Path(__file__).parent.parent / "state"
_LOCK = FileLock(STATE_DIR / ".apex_state.lock", timeout=10)
_PATTERN_LOCK = FileLock(STATE_DIR / ".pattern_library.lock", timeout=10)
_SIGNAL_LOCK = FileLock(STATE_DIR / ".signal_performance.lock", timeout=10)

VALID_STATE_KEYS = {
    "day_number", "live_capital_start_usd", "live_capital_current_usd",
    "paper_capital_start_usd", "paper_capital_current_usd", "signal_weights",
    "open_positions", "last_regime", "trading_days_since_evolution",
    "evolution_cycle_count", "last_hypothesis", "daily_pnl_history",
    "total_trades", "total_wins", "agent_notes", "last_updated",
    "halt_until_tomorrow",
}

DEEP_MERGE_KEYS = {"signal_weights"}


def read_state() -> dict:
    """Read working memory. Always call this first in every session."""
    with _LOCK:
        return json.loads((STATE_DIR / "apex_state.json").read_text())


def write_state(updates: dict) -> dict:
    """Merge updates into working memory with locking, deep merge, and validation."""
    unknown_keys = set(updates.keys()) - VALID_STATE_KEYS
    warnings = []
    if unknown_keys:
        warnings.append(f"Unknown keys rejected: {list(unknown_keys)}")
        updates = {k: v for k, v in updates.items() if k in VALID_STATE_KEYS}

    with _LOCK:
        state = json.loads((STATE_DIR / "apex_state.json").read_text())
        for key, value in updates.items():
            if key in DEEP_MERGE_KEYS and isinstance(value, dict) and isinstance(state.get(key), dict):
                state[key].update(value)  # Deep merge: preserves existing keys
            else:
                state[key] = value
        state["last_updated"] = datetime.now().isoformat()
        (STATE_DIR / "apex_state.json").write_text(json.dumps(state, indent=2))

    result = {"status": "ok", "updated_fields": list(updates.keys())}
    if warnings:
        result["warnings"] = warnings
        result["rejected_keys"] = list(unknown_keys)
    return result


def read_patterns() -> dict:
    """Read pattern library — patterns Claude has discovered."""
    with _PATTERN_LOCK:
        return json.loads((STATE_DIR / "pattern_library.json").read_text())


def write_pattern(pattern: dict) -> dict:
    """Write a newly discovered trading pattern to permanent memory."""
    with _PATTERN_LOCK:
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
    """Read rolling attribution stats per signal source."""
    with _SIGNAL_LOCK:
        return json.loads((STATE_DIR / "signal_performance.json").read_text())


def update_signal_performance(source: str, won: bool, return_pct: float) -> dict:
    """Update rolling win rate for a signal source after a trade closes."""
    with _SIGNAL_LOCK:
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
