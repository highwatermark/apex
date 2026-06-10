"""Test compounding-aware fractional position sizing and its ceiling backstop."""

from unittest.mock import patch


def test_fractional_size_clamped_by_paper_ceiling():
    """On a large account, the $160 paper ceiling binds and caps quantity."""
    from tools.alpaca import suggest_position_size
    with patch("tools.alpaca.get_account", return_value={"equity": 128000.0}):
        result = suggest_position_size(limit_price=1.50, is_paper=True)
    # ceiling: floor(160 / (1.50*100)) = floor(160/150) = 1
    assert result["recommended_quantity"] == 1
    assert result["ceiling_is_binding"] is True


def test_fractional_size_when_ceiling_not_binding():
    """With a cheap contract and small equity, fractional math drives the size."""
    from tools.alpaca import suggest_position_size
    with patch("tools.alpaca.get_account", return_value={"equity": 2000.0}):
        # risk budget = 1% * 2000 = $20; risk/contract = 0.10*100*0.40 = $4 -> 5 contracts
        # ceiling: floor(160 / (0.10*100)) = 16, so fractional (5) binds, not ceiling
        result = suggest_position_size(limit_price=0.10, is_paper=True)
    assert result["recommended_quantity"] == 5
    assert result["ceiling_is_binding"] is False


def test_zero_price_rejected():
    from tools.alpaca import suggest_position_size
    result = suggest_position_size(limit_price=0.0, is_paper=True)
    assert result["recommended_quantity"] == 0
    assert "error" in result


def test_never_exceeds_max_contracts():
    """Even with huge equity and cheap contracts, MAX_CONTRACTS caps the raw size."""
    from tools.alpaca import suggest_position_size
    from config import MAX_CONTRACTS
    with patch("tools.alpaca.get_account", return_value={"equity": 1_000_000.0}):
        result = suggest_position_size(limit_price=0.05, is_paper=True)
    # whatever the fractional/ceiling interplay, never above MAX_CONTRACTS
    assert result["recommended_quantity"] <= MAX_CONTRACTS
