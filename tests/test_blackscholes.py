"""Test the shared Black-Scholes math: gamma + implied vol solver."""

from tools.blackscholes import call_delta, call_gamma, implied_vol_call, _call_price


def test_gamma_positive_and_peaks_atm():
    """Gamma is positive and largest at-the-money."""
    atm = call_gamma(100, 100, 30 / 365, 0.30)
    otm = call_gamma(100, 120, 30 / 365, 0.30)
    itm = call_gamma(100, 80, 30 / 365, 0.30)
    assert atm > 0
    assert atm > otm and atm > itm, "ATM gamma should exceed OTM/ITM gamma"


def test_gamma_bad_input_returns_zero():
    assert call_gamma(0, 100, 0.1, 0.3) == 0.0
    assert call_gamma(100, 100, 0, 0.3) == 0.0
    assert call_gamma(100, 100, 0.1, 0.0) == 0.0


def test_implied_vol_round_trips():
    """A price generated at a known sigma should solve back to that sigma."""
    S, K, T, r, sigma = 100, 100, 30 / 365, 0.05, 0.30
    price = _call_price(S, K, T, sigma, r)
    solved = implied_vol_call(price, S, K, T, r)
    assert abs(solved - sigma) < 0.01, f"Expected ~{sigma}, solved {solved}"


def test_implied_vol_unsolvable_returns_zero():
    """Price below intrinsic or degenerate inputs return 0.0, never crash."""
    assert implied_vol_call(0, 100, 100, 0.1) == 0.0
    assert implied_vol_call(-5, 100, 100, 0.1) == 0.0
    # price far below intrinsic for deep ITM call
    assert implied_vol_call(0.01, 200, 100, 0.1) == 0.0


def test_delta_monotonic():
    """Delta increases with moneyness."""
    otm = call_delta(95, 100, 30 / 365, 0.3)
    atm = call_delta(100, 100, 30 / 365, 0.3)
    itm = call_delta(105, 100, 30 / 365, 0.3)
    assert otm < atm < itm
