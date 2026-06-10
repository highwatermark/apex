"""Test the GEX + momentum signal scoring and the get_signals reader."""

import json
from datetime import datetime, timedelta, timezone


def _gex(regime, spot=100.0, flip=99.0, call_wall=105.0):
    return {
        "ticker": "SPY", "spot": spot, "net_gex": -1e6 if regime == "negative" else 1e6,
        "gamma_regime": regime, "zero_gamma_flip": flip,
        "call_wall": call_wall, "put_wall": 95.0,
    }


def _price(aligned=True, orb=True, vol=2.0, above=True):
    s = "aligned" if aligned else "not_aligned"
    return {
        "ticker": "SPY", "momentum_5m": s, "momentum_1h": s,
        "opening_range_breakout": orb, "volume_ratio": vol, "above_sma20": above,
    }


def test_negative_gamma_breakout_setup():
    from tools.signal import _score_candidate
    sig = _score_candidate(_gex("negative", spot=100, flip=99), _price())
    assert sig is not None
    assert sig["setup"] == "negative_gamma_breakout"
    assert "gex_breakout" in sig["signal_sources"]
    assert sig["confidence"] >= 0.45


def test_positive_gamma_drift_setup():
    from tools.signal import _score_candidate
    sig = _score_candidate(_gex("positive", spot=100, call_wall=105), _price())
    assert sig is not None
    assert sig["setup"] == "positive_gamma_drift"


def test_no_setup_when_below_flip_in_negative_gamma():
    from tools.signal import _score_candidate
    # spot below the flip → no breakout long
    sig = _score_candidate(_gex("negative", spot=98, flip=99), _price())
    assert sig is None


def test_no_setup_without_momentum():
    from tools.signal import _score_candidate
    sig = _score_candidate(_gex("negative", spot=100, flip=99), _price(aligned=False, orb=False))
    assert sig is None


def test_at_call_wall_rejected():
    from tools.signal import _score_candidate
    # spot at the call wall → capped upside, drift setup should not trigger
    sig = _score_candidate(_gex("positive", spot=105, call_wall=105), _price())
    assert sig is None


def test_get_signals_filters_stale(tmp_path):
    import tools.signal as sig_mod
    now = datetime.now(timezone.utc)
    payload = {
        "generated_at": now.isoformat(),
        "signals": [
            {"ticker": "SPY", "confidence": 0.7, "timestamp": now.isoformat()},
            {"ticker": "QQQ", "confidence": 0.6,
             "timestamp": (now - timedelta(hours=6)).isoformat()},  # stale
        ],
    }
    path = tmp_path / "signals.json"
    path.write_text(json.dumps(payload))
    original = sig_mod.SIGNAL_PATH
    sig_mod.SIGNAL_PATH = path
    try:
        result = sig_mod.get_signals()
    finally:
        sig_mod.SIGNAL_PATH = original
    tickers = [s["ticker"] for s in result["signals"]]
    assert tickers == ["SPY"], f"stale signal not filtered: {tickers}"


def test_get_signals_missing_file_is_stale(tmp_path):
    import tools.signal as sig_mod
    original = sig_mod.SIGNAL_PATH
    sig_mod.SIGNAL_PATH = tmp_path / "does_not_exist.json"
    try:
        result = sig_mod.get_signals()
    finally:
        sig_mod.SIGNAL_PATH = original
    assert result["stale"] is True
    assert result["signals"] == []
