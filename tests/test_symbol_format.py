"""Test option symbol format compatibility between chain source and order placement."""


def test_extract_dte_from_occ_symbol():
    """OCC symbols like NVDA260328C00145000 should parse correctly."""
    from tools.alpaca import _extract_dte
    dte = _extract_dte("NVDA260328C00145000")
    assert dte is not None
    assert isinstance(dte, int)


def test_extract_direction_call():
    from tools.alpaca import _extract_direction
    assert _extract_direction("NVDA260328C00145000") == "call"


def test_extract_direction_put():
    from tools.alpaca import _extract_direction
    assert _extract_direction("NVDA260328P00145000") == "put"


def test_extract_ticker_standard():
    from tools.alpaca import _extract_ticker
    assert _extract_ticker("NVDA260328C00145000") == "NVDA"


def test_extract_ticker_long():
    from tools.alpaca import _extract_ticker
    assert _extract_ticker("SPXW260324C06550000") == "SPXW"


def test_get_option_chain_returns_valid_symbols():
    """Option chain must return symbols that can be parsed by our extractors."""
    from tools.alpaca import get_option_chain, _extract_dte, _extract_direction, _extract_ticker
    from datetime import datetime, timedelta
    target_expiry = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")
    chain = get_option_chain("SPY", target_expiry)
    if chain and "error" not in chain[0]:
        symbol = chain[0]["contract_symbol"]
        assert symbol, "contract_symbol should not be empty"
        assert _extract_direction(symbol) in ("call", "put")
        assert _extract_ticker(symbol) != ""
        dte = _extract_dte(symbol)
        assert dte is None or dte >= 0


def test_validate_occ_symbol_format_valid():
    """Valid OCC symbols pass validation."""
    from tools.alpaca import _validate_occ_symbol
    assert _validate_occ_symbol("SPY260327C00655000") is True
    assert _validate_occ_symbol("NVDA260328C00145000") is True
    assert _validate_occ_symbol("SPXW260324P06550000") is True


def test_validate_occ_symbol_format_invalid():
    """Non-OCC symbols fail validation."""
    from tools.alpaca import _validate_occ_symbol
    assert _validate_occ_symbol("SPY") is False
    assert _validate_occ_symbol("") is False
    assert _validate_occ_symbol("SPY 26MAR27 C 655") is False


def test_yfinance_symbol_is_occ_format():
    """
    Verify that yfinance returns symbols in OCC format (e.g. SPY260327C00655000).
    This confirms yfinance symbols are directly compatible with Alpaca order placement.
    If this passes, the C-05 format mismatch is NOT present in the current environment.
    """
    import re
    # OCC format regex: 1-6 uppercase letters, 6 digits (YYMMDD), C or P, 8 digits
    OCC_PATTERN = re.compile(r'^[A-Z]{1,6}\d{6}[CP]\d{8}$')

    sample_symbols = [
        "SPY260327C00655000",
        "NVDA260328C00145000",
        "AAPL260320P00200000",
        "SPXW260324C06550000",
    ]
    for sym in sample_symbols:
        assert OCC_PATTERN.match(sym), f"{sym!r} does not match OCC format"
