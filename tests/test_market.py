"""Test market data tools — delta, IV, regime."""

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
