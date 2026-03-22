"""Test state file locking, schema validation, and deep merge."""
import json
import threading
from pathlib import Path
from filelock import FileLock


def test_concurrent_writes_do_not_corrupt_file(tmp_path):
    """Concurrent writes must not produce corrupted JSON or crash."""
    import tools.memory as mem

    original_dir = mem.STATE_DIR
    original_lock = mem._LOCK
    mem.STATE_DIR = tmp_path
    mem._LOCK = FileLock(tmp_path / ".apex_state.lock", timeout=10)
    state_file = tmp_path / "apex_state.json"
    state_file.write_text(json.dumps({
        "day_number": 0, "agent_notes": "", "last_updated": "",
        "signal_weights": {"unusual_whales": 0.4, "ml_signal": 0.4, "price_momentum": 0.2},
        "live_capital_start_usd": 200.0, "live_capital_current_usd": 200.0,
        "paper_capital_start_usd": 800.0, "paper_capital_current_usd": 800.0,
        "open_positions": [], "last_regime": "UNKNOWN",
        "trading_days_since_evolution": 0, "evolution_cycle_count": 0,
        "last_hypothesis": "", "daily_pnl_history": [],
        "total_trades": 0, "total_wins": 0,
    }))

    errors = []
    def write_notes(thread_id):
        try:
            for i in range(10):
                mem.write_state({"agent_notes": f"Thread {thread_id} iteration {i}"})
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=write_notes, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    mem.STATE_DIR = original_dir
    mem._LOCK = original_lock

    assert len(errors) == 0, f"Errors during concurrent writes: {errors}"
    final = json.loads(state_file.read_text())
    assert "agent_notes" in final
    assert "signal_weights" in final  # Other fields not lost
    assert final["day_number"] == 0  # Unmodified fields preserved


def test_write_state_deep_merges_signal_weights(tmp_path):
    """Updating one signal weight must not delete others."""
    import tools.memory as mem
    original_dir = mem.STATE_DIR
    original_lock = mem._LOCK
    mem.STATE_DIR = tmp_path
    mem._LOCK = FileLock(tmp_path / ".apex_state.lock", timeout=10)
    state_file = tmp_path / "apex_state.json"
    state_file.write_text(json.dumps({
        "signal_weights": {"unusual_whales": 0.4, "ml_signal": 0.4, "price_momentum": 0.2},
        "last_updated": "", "day_number": 0, "agent_notes": "",
        "live_capital_start_usd": 200.0, "live_capital_current_usd": 200.0,
        "paper_capital_start_usd": 800.0, "paper_capital_current_usd": 800.0,
        "open_positions": [], "last_regime": "UNKNOWN",
        "trading_days_since_evolution": 0, "evolution_cycle_count": 0,
        "last_hypothesis": "", "daily_pnl_history": [],
        "total_trades": 0, "total_wins": 0,
    }))

    mem.write_state({"signal_weights": {"unusual_whales": 0.5}})
    state = json.loads(state_file.read_text())

    mem.STATE_DIR = original_dir
    mem._LOCK = original_lock

    assert "ml_signal" in state["signal_weights"], "ml_signal was lost during partial update"
    assert "price_momentum" in state["signal_weights"], "price_momentum was lost"
    assert state["signal_weights"]["unusual_whales"] == 0.5


def test_write_state_warns_on_unknown_keys(tmp_path):
    """Unknown keys should trigger a warning in the response."""
    import tools.memory as mem
    original_dir = mem.STATE_DIR
    original_lock = mem._LOCK
    mem.STATE_DIR = tmp_path
    mem._LOCK = FileLock(tmp_path / ".apex_state.lock", timeout=10)
    state_file = tmp_path / "apex_state.json"
    state_file.write_text(json.dumps({
        "agent_notes": "", "last_updated": "", "day_number": 0,
        "signal_weights": {"unusual_whales": 0.4, "ml_signal": 0.4, "price_momentum": 0.2},
        "live_capital_start_usd": 200.0, "live_capital_current_usd": 200.0,
        "paper_capital_start_usd": 800.0, "paper_capital_current_usd": 800.0,
        "open_positions": [], "last_regime": "UNKNOWN",
        "trading_days_since_evolution": 0, "evolution_cycle_count": 0,
        "last_hypothesis": "", "daily_pnl_history": [],
        "total_trades": 0, "total_wins": 0,
    }))

    result = mem.write_state({"agent_note": "typo key"})

    mem.STATE_DIR = original_dir
    mem._LOCK = original_lock

    # Should warn about the unknown key, not silently write it
    assert "warnings" in result or "rejected_keys" in result
    state = json.loads(state_file.read_text())
    assert "agent_note" not in state  # Typo key should NOT be in state
