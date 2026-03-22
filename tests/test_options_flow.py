from datetime import datetime, timedelta, timezone


def test_sweep_concentration_only_counts_recent():
    from tools.options_flow import _count_sweeps_in_window
    now = datetime.now(timezone.utc)
    sweeps = [
        {"timestamp": (now - timedelta(minutes=30)).isoformat()},
        {"timestamp": (now - timedelta(minutes=60)).isoformat()},
        {"timestamp": (now - timedelta(hours=3)).isoformat()},
        {"timestamp": (now - timedelta(days=1)).isoformat()},
    ]
    count = _count_sweeps_in_window(sweeps, window_minutes=90)
    assert count == 2, f"Expected 2 recent sweeps, got {count}"
