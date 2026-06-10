"""Test the GEX engine: leg building, signed net gamma, flip scan, compute_gex."""

from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import patch


def _contract(strike, oi, close, ctype, dte=7):
    exp = date.today() + timedelta(days=dte)
    cp = "C" if ctype == "call" else "P"
    sym = f"SPY{exp.strftime('%y%m%d')}{cp}{int(strike*1000):08d}"
    return SimpleNamespace(
        strike_price=str(strike), open_interest=str(oi), close_price=str(close),
        expiration_date=exp, type=ctype, symbol=sym,
        open_interest_date=date.today() - timedelta(days=1),
    )


def test_build_legs_filters_band_and_zero_oi():
    from tools.gex import _build_legs
    spot = 100.0
    contracts = [
        _contract(100, 500, 2.0, "call"),    # in band, valid
        _contract(101, 0, 2.0, "call"),       # zero OI → excluded
        _contract(130, 500, 0.5, "call"),     # out of band → excluded
        _contract(99, 400, 2.0, "put"),       # in band put, valid
    ]
    legs = _build_legs(contracts, spot)
    strikes = sorted(l["strike"] for l in legs)
    assert strikes == [99.0, 100.0], f"unexpected legs: {strikes}"


def test_net_gamma_sign_convention():
    """Calls add positive dealer gamma; puts subtract."""
    from tools.gex import _net_gamma_at
    call_leg = [{"type": "call", "strike": 100, "oi": 1000, "iv": 0.3, "T": 7 / 365}]
    put_leg = [{"type": "put", "strike": 100, "oi": 1000, "iv": 0.3, "T": 7 / 365}]
    assert _net_gamma_at(call_leg, 100) > 0
    assert _net_gamma_at(put_leg, 100) < 0


def test_compute_gex_end_to_end_mocked():
    """compute_gex returns a coherent map with mocked Alpaca inputs."""
    contracts = [
        _contract(98, 800, 3.0, "put"),
        _contract(100, 1200, 2.0, "call"),
        _contract(102, 1500, 1.2, "call"),
    ]
    with patch("tools.gex.get_spot_price", return_value=100.0), \
         patch("tools.gex._fetch_contracts", return_value=contracts):
        from tools.gex import compute_gex
        result = compute_gex("SPY")

    assert result["ticker"] == "SPY"
    assert result["spot"] == 100.0
    assert result["gamma_regime"] in ("positive", "negative")
    assert result["call_wall"] in (100.0, 102.0)
    assert result["n_legs"] == 3


def test_compute_gex_no_spot_errors():
    with patch("tools.gex.get_spot_price", return_value=0.0):
        from tools.gex import compute_gex
        assert "error" in compute_gex("SPY")
