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
# council_pre_trade_review and council_daily_review are INLINE SKILLS
# (embedded in prompts/trading.md as Signal Gate + Risk Gate), not agent calls.
# Only council_post_trade_review and council_evolution_review are tool functions.
# ---------------------------------------------------------------------------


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


# council_daily_review is an inline skill (prompts/postmarket.md), not a tool function.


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
    # Only post_trade and evolution are agent calls; pre_trade and daily are inline skills in prompts
    assert "council_post_trade_review" in names
    assert "council_evolution_review" in names


def test_council_tools_in_tool_registry():
    """Council agent-call tools must be callable via TOOL_REGISTRY."""
    from tools import TOOL_REGISTRY

    assert callable(TOOL_REGISTRY["council_post_trade_review"])
    assert callable(TOOL_REGISTRY["council_evolution_review"])
