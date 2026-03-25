"""Test hardcoded safety guardrails in the execution layer."""
import json
from unittest.mock import patch, MagicMock


def test_drawdown_blocks_live_orders():
    """Live orders must be rejected when daily drawdown >= 8%."""
    from tools.alpaca import place_option_order

    mock_account = {"equity": 180.0}  # $200 start, now $180 = -10%
    mock_state = {"live_capital_start_usd": 200.0, "paper_capital_start_usd": 800.0}

    with patch("tools.alpaca.get_account", return_value=mock_account), \
         patch("tools.memory.read_state", return_value=mock_state), \
         patch("tools.alpaca.get_positions", return_value=[]), \
         patch.dict("os.environ", {"LIVE_TRADING_ENABLED": "true"}):
        result = place_option_order(
            contract_symbol="SPY260327C00655000",
            quantity=1,
            limit_price=0.35,
            is_paper=False,
        )

    assert result["order_placed"] is False
    assert "drawdown" in result["error"].lower()


def test_drawdown_blocks_paper_orders_too():
    """Paper orders must ALSO be rejected when drawdown >= 8%."""
    from tools.alpaca import place_option_order

    mock_account = {"equity": 700.0}  # $800 start, now $700 = -12.5%
    mock_state = {"live_capital_start_usd": 200.0, "paper_capital_start_usd": 800.0}

    with patch("tools.alpaca.get_account", return_value=mock_account), \
         patch("tools.memory.read_state", return_value=mock_state), \
         patch("tools.alpaca.get_positions", return_value=[]):
        result = place_option_order(
            contract_symbol="SPY260327C00655000",
            quantity=1,
            limit_price=0.35,
            is_paper=True,
        )

    assert result["order_placed"] is False
    assert "drawdown" in result["error"].lower()


def test_position_limit_blocks_fourth_order_total():
    """Orders must be rejected when 3 TOTAL positions open across both accounts."""
    from tools.alpaca import place_option_order

    mock_paper_positions = [
        {"symbol": "SPY260327C00655000", "qty": 1},
        {"symbol": "NVDA260327C00145000", "qty": 1},
    ]
    mock_live_positions = [
        {"symbol": "AAPL260327C00200000", "qty": 1},
    ]
    mock_state = {"live_capital_start_usd": 200.0, "paper_capital_start_usd": 800.0}

    def mock_get_positions(is_paper=True):
        return mock_paper_positions if is_paper else mock_live_positions

    with patch("tools.alpaca.get_positions", side_effect=mock_get_positions), \
         patch("tools.memory.read_state", return_value=mock_state), \
         patch("tools.alpaca.get_account", return_value={"equity": 800.0}), \
         patch.dict("os.environ", {"LIVE_TRADING_ENABLED": "true"}):
        result = place_option_order(
            contract_symbol="MSFT260327C00400000",
            quantity=1,
            limit_price=0.30,
            is_paper=True,
        )

    assert result["order_placed"] is False
    assert "position" in result["error"].lower() or "max" in result["error"].lower()


def test_dte_below_minimum_rejected():
    """Orders with DTE < 3 must be rejected."""
    from tools.alpaca import place_option_order
    from datetime import datetime, timedelta

    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%y%m%d")
    symbol = f"SPY{tomorrow}C00655000"

    with patch("tools.alpaca.get_positions", return_value=[]), \
         patch("tools.memory.read_state", return_value={"live_capital_start_usd": 200.0, "paper_capital_start_usd": 800.0}), \
         patch("tools.alpaca.get_account", return_value={"equity": 800.0}):
        result = place_option_order(
            contract_symbol=symbol,
            quantity=1,
            limit_price=0.35,
            is_paper=True,
        )

    assert result["order_placed"] is False
    assert "dte" in result["error"].lower() or "DTE" in result["error"]


def test_premium_exceeds_live_max_rejected():
    """Live orders exceeding $40 premium must be rejected."""
    from tools.alpaca import place_option_order
    from datetime import datetime, timedelta

    # Use a date 10 days out so DTE check passes
    future = (datetime.now() + timedelta(days=10)).strftime("%y%m%d")
    symbol = f"SPY{future}C00655000"

    with patch("tools.alpaca.get_positions", return_value=[]), \
         patch("tools.memory.read_state", return_value={"live_capital_start_usd": 200.0, "paper_capital_start_usd": 800.0}), \
         patch("tools.alpaca.get_account", return_value={"equity": 200.0}), \
         patch.dict("os.environ", {"LIVE_TRADING_ENABLED": "true"}):
        result = place_option_order(
            contract_symbol=symbol,
            quantity=1,
            limit_price=0.50,  # $50 > $40 max
            is_paper=False,
        )

    assert result["order_placed"] is False
    assert "premium" in result["error"].lower() or "exceeds" in result["error"].lower()


def test_close_all_closes_both_account_types():
    """close_all_positions with no args should close both paper and live."""
    from tools.alpaca import close_all_positions
    close_calls = []

    def mock_close(symbol, is_paper=True, exit_reason=""):
        close_calls.append({"symbol": symbol, "is_paper": is_paper})
        return {"closed": True, "pnl_dollar": 0}

    paper_positions = [MagicMock(symbol="SPY260327C00655000")]
    live_positions = [MagicMock(symbol="NVDA260327C00145000")]

    def mock_get_client(is_paper=True):
        mock_client = MagicMock()
        mock_client.get_all_positions.return_value = paper_positions if is_paper else live_positions
        return mock_client

    with patch("tools.alpaca.close_position", side_effect=mock_close), \
         patch("tools.alpaca._get_client", side_effect=mock_get_client), \
         patch.dict("os.environ", {"LIVE_TRADING_ENABLED": "true"}):
        result = close_all_positions()  # No is_paper arg = close both

    paper_calls = [c for c in close_calls if c["is_paper"] is True]
    live_calls = [c for c in close_calls if c["is_paper"] is False]
    assert len(paper_calls) > 0, "Paper positions were not closed"
    assert len(live_calls) > 0, "Live positions were not closed"
    assert result["positions_closed"] == 2
