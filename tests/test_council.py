"""Test council review tools."""
from unittest.mock import patch, MagicMock


def _make_runner_result(verdict="APPROVE", extra=None):
    """Build a fake CouncilRunner.run_review result."""
    result = {
        "gate": "pre_trade",
        "verdict": verdict,
        "reviewers": [],
        "blocking_reasons": [],
        "concerns": [],
        "timestamp": "2026-03-22T12:00:00",
    }
    if extra:
        result.update(extra)
    return result


# ---------------------------------------------------------------------------
# council_pre_trade_review
# ---------------------------------------------------------------------------

def test_council_pre_trade_returns_verdict():
    """Council pre-trade review should return a valid verdict dict."""
    from council.tools import council_pre_trade_review

    fake_result = _make_runner_result("APPROVE")
    with patch("council.tools._get_runner") as mock_get_runner:
        mock_runner = MagicMock()
        mock_runner.run_review.return_value = fake_result
        mock_get_runner.return_value = mock_runner

        result = council_pre_trade_review(
            ticker="SPY",
            contract_symbol="SPY260327C00655000",
            quantity=1,
            limit_price=1.50,
            total_premium=150.0,
            regime="RISK_ON",
            signal_performance={},
        )

    assert "verdict" in result
    assert result["verdict"] in ("APPROVE", "CONCERN", "BLOCK")
    assert "proceed" in result
    assert result["proceed"] is True


def test_council_pre_trade_block_sets_proceed_false():
    """BLOCK verdict must set proceed=False."""
    from council.tools import council_pre_trade_review

    fake_result = _make_runner_result(
        "BLOCK",
        {"blocking_reasons": ["Position limit exceeded"]},
    )
    with patch("council.tools._get_runner") as mock_get_runner:
        mock_runner = MagicMock()
        mock_runner.run_review.return_value = fake_result
        mock_get_runner.return_value = mock_runner

        result = council_pre_trade_review(
            ticker="SPY",
            contract_symbol="SPY260327C00655000",
            quantity=5,
            limit_price=2.00,
            total_premium=1000.0,
        )

    assert result["verdict"] == "BLOCK"
    assert result["proceed"] is False


def test_council_pre_trade_concern_sets_proceed_true():
    """CONCERN verdict must still set proceed=True (log but don't block)."""
    from council.tools import council_pre_trade_review

    fake_result = _make_runner_result(
        "CONCERN",
        {"concerns": ["VIX elevated"]},
    )
    with patch("council.tools._get_runner") as mock_get_runner:
        mock_runner = MagicMock()
        mock_runner.run_review.return_value = fake_result
        mock_get_runner.return_value = mock_runner

        result = council_pre_trade_review(
            ticker="NVDA",
            contract_symbol="NVDA260328C00145000",
            quantity=1,
            limit_price=1.20,
            total_premium=120.0,
            vix=22.0,
        )

    assert result["verdict"] == "CONCERN"
    assert result["proceed"] is True


# ---------------------------------------------------------------------------
# council_post_trade_review
# ---------------------------------------------------------------------------

def test_council_post_trade_returns_assessment():
    """Post-trade review should return verdict and reviewer data."""
    from council.tools import council_post_trade_review

    fake_result = _make_runner_result("APPROVE")
    fake_result["gate"] = "post_trade"

    with patch("council.tools._get_runner") as mock_get_runner:
        mock_runner = MagicMock()
        mock_runner.run_review.return_value = fake_result
        mock_get_runner.return_value = mock_runner

        result = council_post_trade_review(
            ticker="SPY",
            contract_symbol="SPY260327C00655000",
            entry_price=1.50,
            exit_price=2.70,
            pnl_dollar=120.0,
            pnl_pct=80.0,
            exit_reason="target_hit",
        )

    assert "verdict" in result
    assert result["verdict"] in ("APPROVE", "CONCERN", "BLOCK")


def test_council_post_trade_losing_trade():
    """Post-trade review on a losing trade should return CONCERN or APPROVE."""
    from council.tools import council_post_trade_review

    fake_result = _make_runner_result(
        "CONCERN",
        {"concerns": ["Stop hit early — review signal quality"]},
    )
    fake_result["gate"] = "post_trade"

    with patch("council.tools._get_runner") as mock_get_runner:
        mock_runner = MagicMock()
        mock_runner.run_review.return_value = fake_result
        mock_get_runner.return_value = mock_runner

        result = council_post_trade_review(
            ticker="TSLA",
            contract_symbol="TSLA260328C00350000",
            entry_price=2.00,
            exit_price=1.20,
            pnl_dollar=-80.0,
            pnl_pct=-40.0,
            exit_reason="stop_hit",
            signal_sources="ml_signal",
        )

    assert result["verdict"] in ("APPROVE", "CONCERN", "BLOCK")
    assert "concerns" in result


# ---------------------------------------------------------------------------
# council_daily_review
# ---------------------------------------------------------------------------

def test_council_daily_review_returns_verdict():
    """Daily review should return a valid verdict dict."""
    from council.tools import council_daily_review

    fake_result = _make_runner_result("APPROVE")
    fake_result["gate"] = "daily"

    with patch("council.tools._get_runner") as mock_get_runner:
        mock_runner = MagicMock()
        mock_runner.run_review.return_value = fake_result
        mock_get_runner.return_value = mock_runner

        result = council_daily_review(
            date="2026-03-22",
            trades_today=[{"ticker": "SPY", "pnl_pct": 80}],
            daily_pnl_dollar=120.0,
            daily_pnl_pct=8.0,
            trades_won=1,
            trades_lost=0,
        )

    assert "verdict" in result
    assert result["verdict"] in ("APPROVE", "CONCERN", "BLOCK")


def test_council_daily_review_consecutive_losses_concern():
    """Multiple consecutive losing days should surface as CONCERN/BLOCK."""
    from council.tools import council_daily_review

    fake_result = _make_runner_result(
        "CONCERN",
        {"concerns": ["3 consecutive losing days — review strategy"]},
    )
    fake_result["gate"] = "daily"

    with patch("council.tools._get_runner") as mock_get_runner:
        mock_runner = MagicMock()
        mock_runner.run_review.return_value = fake_result
        mock_get_runner.return_value = mock_runner

        result = council_daily_review(
            date="2026-03-22",
            trades_today=[],
            daily_pnl_dollar=-30.0,
            daily_pnl_pct=-2.0,
            consecutive_losing_days=3,
        )

    assert result["verdict"] in ("CONCERN", "BLOCK")


# ---------------------------------------------------------------------------
# council_evolution_review
# ---------------------------------------------------------------------------

def test_council_evolution_review_returns_verdict():
    """Evolution review should return verdict and proceed flag."""
    from council.tools import council_evolution_review

    fake_result = _make_runner_result("APPROVE")
    fake_result["gate"] = "evolution"

    with patch("council.tools._get_runner") as mock_get_runner:
        mock_runner = MagicMock()
        mock_runner.run_review.return_value = fake_result
        mock_get_runner.return_value = mock_runner

        result = council_evolution_review(
            cycle_number=3,
            current_weights={"unusual_whales": 0.45, "ml_signal": 0.35, "price_momentum": 0.20},
            proposed_weights={"unusual_whales": 0.50, "ml_signal": 0.30, "price_momentum": 0.20},
            weight_change_reasoning="UW win rate improved to 72% over 12 trades.",
            trades_last_5_days=[],
            signal_performance={},
        )

    assert "verdict" in result
    assert result["verdict"] in ("APPROVE", "CONCERN", "BLOCK")
    assert "proceed" in result


def test_council_evolution_review_block_sets_proceed_false():
    """BLOCK evolution verdict must set proceed=False to prevent overfitting."""
    from council.tools import council_evolution_review

    fake_result = _make_runner_result(
        "BLOCK",
        {"blocking_reasons": ["Sample size too small (n=3). Need >= 10 trades."]},
    )
    fake_result["gate"] = "evolution"

    with patch("council.tools._get_runner") as mock_get_runner:
        mock_runner = MagicMock()
        mock_runner.run_review.return_value = fake_result
        mock_get_runner.return_value = mock_runner

        result = council_evolution_review(
            cycle_number=1,
            current_weights={"unusual_whales": 0.45, "ml_signal": 0.35, "price_momentum": 0.20},
            proposed_weights={"unusual_whales": 0.70, "ml_signal": 0.15, "price_momentum": 0.15},
            weight_change_reasoning="UW did well in 3 trades.",
            total_trades_all_time=3,
        )

    assert result["verdict"] == "BLOCK"
    assert result["proceed"] is False


# ---------------------------------------------------------------------------
# Runner isolation: tools register in ALL_TOOLS
# ---------------------------------------------------------------------------

def test_council_tools_in_all_tools():
    """All 4 council tools must be registered in ALL_TOOLS."""
    from tools import ALL_TOOLS

    names = {t["name"] for t in ALL_TOOLS}
    assert "council_pre_trade_review" in names
    assert "council_post_trade_review" in names
    assert "council_daily_review" in names
    assert "council_evolution_review" in names


def test_council_tools_in_tool_registry():
    """All 4 council tools must be callable via TOOL_REGISTRY."""
    from tools import TOOL_REGISTRY

    assert callable(TOOL_REGISTRY["council_pre_trade_review"])
    assert callable(TOOL_REGISTRY["council_post_trade_review"])
    assert callable(TOOL_REGISTRY["council_daily_review"])
    assert callable(TOOL_REGISTRY["council_evolution_review"])
