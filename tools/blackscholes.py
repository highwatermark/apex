"""APEX-1 Black-Scholes math — shared option pricing/greeks/IV solver.

Dependency-free (scipy only). Used by:
  - tools/alpaca.py   → delta estimation for contract selection
  - tools/gex.py      → gamma + implied vol for the dealer-gamma map

Keeping the math in one place avoids the formula drifting between modules.
"""

import math
from scipy.stats import norm


def _d1(S: float, K: float, T: float, sigma: float, r: float) -> float:
    """Black-Scholes d1 term. Caller guarantees S, K, T, sigma > 0."""
    return (math.log(S / K) + (r + sigma ** 2 / 2) * T) / (sigma * math.sqrt(T))


def call_delta(S: float, K: float, T: float, sigma: float, r: float = 0.05) -> float:
    """Delta of a European call. Returns 0.0..1.0, or a sane fallback on bad input."""
    if S <= 0 or K <= 0 or T <= 0 or sigma <= 0:
        return 0.5 if S > 0 else 0.0
    try:
        return float(norm.cdf(_d1(S, K, T, sigma, r)))
    except (ValueError, ZeroDivisionError):
        return 0.5


def call_gamma(S: float, K: float, T: float, sigma: float, r: float = 0.05) -> float:
    """Gamma of a European call (same as put). Returns 0.0 on bad input.

    Gamma = N'(d1) / (S * sigma * sqrt(T)). Identical for calls and puts, so this
    one function serves both legs of the gamma-exposure calculation.
    """
    if S <= 0 or K <= 0 or T <= 0 or sigma <= 0:
        return 0.0
    try:
        d1 = _d1(S, K, T, sigma, r)
        return float(norm.pdf(d1) / (S * sigma * math.sqrt(T)))
    except (ValueError, ZeroDivisionError):
        return 0.0


def _call_price(S: float, K: float, T: float, sigma: float, r: float) -> float:
    """Black-Scholes call price. Used internally by the IV solver."""
    d1 = _d1(S, K, T, sigma, r)
    d2 = d1 - sigma * math.sqrt(T)
    return float(S * norm.cdf(d1) - K * math.exp(-r * T) * norm.cdf(d2))


def implied_vol_call(
    price: float,
    S: float,
    K: float,
    T: float,
    r: float = 0.05,
    lo: float = 0.01,
    hi: float = 5.0,
    tol: float = 1e-4,
    max_iter: int = 60,
) -> float:
    """Solve implied volatility for a call from its market price via bisection.

    Returns the IV in decimal form (0.30 = 30%), or 0.0 if it cannot be solved
    (e.g. price below intrinsic, or a degenerate quote). Bisection is used over
    Newton because it is robust to the wide/stale weekend quotes Alpaca returns.
    """
    if price <= 0 or S <= 0 or K <= 0 or T <= 0:
        return 0.0
    intrinsic = max(0.0, S - K * math.exp(-r * T))
    if price < intrinsic - tol:
        return 0.0  # price below intrinsic — not solvable

    try:
        lo_diff = _call_price(S, K, T, lo, r) - price
        hi_diff = _call_price(S, K, T, hi, r) - price
        if lo_diff * hi_diff > 0:
            return 0.0  # root not bracketed
        for _ in range(max_iter):
            mid = (lo + hi) / 2.0
            diff = _call_price(S, K, T, mid, r) - price
            if abs(diff) < tol:
                return round(mid, 4)
            if diff * lo_diff > 0:
                lo, lo_diff = mid, diff
            else:
                hi = mid
        return round((lo + hi) / 2.0, 4)
    except (ValueError, ZeroDivisionError, OverflowError):
        return 0.0
