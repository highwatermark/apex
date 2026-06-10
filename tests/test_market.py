"""Test market data tools — delta, IV, regime."""

from types import SimpleNamespace
from unittest.mock import patch


def _flat_daily(price=100.0, n=60):
    return [SimpleNamespace(close=price, volume=1_000_000, high=price, low=price,
                            open=price, timestamp=None) for _ in range(n)]


def _regime_with_vol(vol_decimal, spot=101.0):
    """Run get_regime with the vol gauge and bars mocked."""
    with patch("tools.market._bars", return_value=_flat_daily()), \
         patch("tools.market.get_spot_price", return_value=spot), \
         patch("tools.market._spy_vol_gauge", return_value=vol_decimal):
        from tools.market import get_regime
        return get_regime()


def test_regime_risk_on_low_vol():
    """Low vol + price above SMA20 -> RISK_ON."""
    r = _regime_with_vol(0.12)  # implied_vol = 12, below NEUTRAL threshold (17)
    assert r["regime"] == "RISK_ON", r
    assert r["implied_vol"] == 12.0


def test_regime_neutral_mid_vol():
    """Mid vol (>= NEUTRAL threshold) -> NEUTRAL."""
    r = _regime_with_vol(0.20)  # implied_vol = 20, between 17 and 26
    assert r["regime"] == "NEUTRAL", r


def test_regime_risk_off_high_vol():
    """High vol (> RISK_OFF threshold) -> RISK_OFF."""
    r = _regime_with_vol(0.30)  # implied_vol = 30, above 26
    assert r["regime"] == "RISK_OFF", r


def test_regime_vol_unavailable_falls_back_to_trend():
    """If the vol gauge can't be computed, fall back to trend without crashing."""
    r = _regime_with_vol(-1.0, spot=101.0)  # spot above flat SMA20 (100)
    assert r["regime"] in ("RISK_ON", "NEUTRAL")
    assert r["implied_vol"] == -1.0


def test_black_scholes_delta_atm():
    """ATM call delta should be approximately 0.50."""
    from tools.alpaca import _estimate_delta
    delta = _estimate_delta(1.0, 0.3, 7)  # ATM, 30% IV, 7 DTE
    assert 0.45 <= delta <= 0.58, f"ATM delta should be ~0.50, got {delta}"

def test_black_scholes_delta_otm():
    """5% OTM call should have lower delta than ATM (Black-Scholes is steep near expiry)."""
    from tools.alpaca import _estimate_delta
    delta = _estimate_delta(0.95, 0.3, 7)  # 5% OTM
    # True BS value at 7 DTE / 30% IV ≈ 0.117 — well below ATM 0.50
    assert delta < 0.45, f"5% OTM delta should be below 0.45, got {delta}"
    assert delta > 0.0, f"5% OTM delta should be positive, got {delta}"

def test_black_scholes_delta_itm():
    """5% ITM call should have higher delta than ATM (Black-Scholes is steep near expiry)."""
    from tools.alpaca import _estimate_delta
    delta = _estimate_delta(1.05, 0.3, 7)  # 5% ITM
    # True BS value at 7 DTE / 30% IV ≈ 0.888 — well above ATM 0.50
    assert delta > 0.55, f"5% ITM delta should be above 0.55, got {delta}"
    assert delta <= 1.0, f"5% ITM delta should be at most 1.0, got {delta}"

def test_black_scholes_delta_deep_otm():
    """20% OTM should have very low delta."""
    from tools.alpaca import _estimate_delta
    delta = _estimate_delta(0.80, 0.3, 7)
    assert delta < 0.15, f"20% OTM delta should be <0.15, got {delta}"

def test_delta_with_zero_iv():
    """Zero IV should not crash."""
    from tools.alpaca import _estimate_delta
    delta = _estimate_delta(1.0, 0.0, 7)
    assert isinstance(delta, float)

def test_delta_with_zero_dte():
    """Zero DTE should not crash."""
    from tools.alpaca import _estimate_delta
    delta = _estimate_delta(1.0, 0.3, 0)
    assert isinstance(delta, float)
