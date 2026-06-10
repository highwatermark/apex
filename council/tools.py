"""Council Tools — agent-call reviewers for decisions requiring independent perspective.

Only Trade Reviewer and Evolution Validator remain as agent calls.
Risk Gate, Signal Gate, and Daily Analyst are now inline prompt skills
(see prompts/trading.md and prompts/postmarket.md).
"""

import logging

from council.runner import CouncilRunner

logger = logging.getLogger("apex.council")

_runner = None


def _get_runner() -> CouncilRunner:
    global _runner
    if _runner is None:
        _runner = CouncilRunner()
    return _runner


def council_post_trade_review(
    ticker: str,
    contract_symbol: str,
    entry_price: float,
    exit_price: float,
    pnl_dollar: float,
    pnl_pct: float,
    exit_reason: str,
    signal_sources: str = "",
    regime_at_entry: str = "",
    momentum_at_entry: str = "",
    duration_minutes: int = None,
    signal_performance: dict = None,
) -> dict:
    """
    Run post-trade council review (Trade Reviewer).
    Call this after every trade closes to assess execution quality.
    Separate API call because the agent cannot objectively grade its own trades.

    Returns:
        {
            "verdict": "APPROVE"|"CONCERN"|"BLOCK",
            "reviewers": [...],
            "concerns": [...],
        }
    """
    context = {
        "review_type": "post_trade",
        "trade_result": {
            "ticker": ticker,
            "contract_symbol": contract_symbol,
            "entry_price": entry_price,
            "exit_price": exit_price,
            "pnl_dollar": pnl_dollar,
            "pnl_pct": pnl_pct,
            "exit_reason": exit_reason,
            "duration_minutes": duration_minutes,
        },
        "trade_context": {
            "signal_sources": signal_sources,
            "regime_at_entry": regime_at_entry,
            "momentum_at_entry": momentum_at_entry,
        },
        "signal_performance": signal_performance or {},
    }

    runner = _get_runner()
    result = runner.run_review("post_trade", context)

    logger.info(f"Council post-trade [{ticker}]: {result['verdict']}")
    return result


def council_evolution_review(
    cycle_number: int,
    current_weights: dict,
    proposed_weights: dict,
    weight_change_reasoning: str,
    trades_last_5_days: list = None,
    signal_performance: dict = None,
    pattern_promotions: list = None,
    pattern_demotions: list = None,
    hypothesis: str = "",
    total_trades_all_time: int = 0,
) -> dict:
    """
    Run evolution council review (Evolution Validator).
    Call this during evolution session BEFORE applying weight changes.
    Separate API call because the proposer cannot validate its own proposal.
    If verdict is BLOCK, do not apply the proposed changes.

    Returns:
        {
            "verdict": "APPROVE"|"CONCERN"|"BLOCK",
            "blocking_reasons": [...],
            "concerns": [...],
            "proceed": bool
        }
    """
    context = {
        "review_type": "evolution",
        "cycle_number": cycle_number,
        "weights": {
            "current": current_weights,
            "proposed": proposed_weights,
            "reasoning": weight_change_reasoning,
        },
        "evidence": {
            "trades_last_5_days": trades_last_5_days or [],
            "total_trades_all_time": total_trades_all_time,
        },
        "signal_performance": signal_performance or {},
        "pattern_changes": {
            "promotions": pattern_promotions or [],
            "demotions": pattern_demotions or [],
        },
        "hypothesis": hypothesis,
    }

    runner = _get_runner()
    result = runner.run_review("evolution", context)

    result["proceed"] = result["verdict"] != "BLOCK"

    logger.info(
        f"Council evolution [cycle {cycle_number}]: {result['verdict']} "
        f"({len(result.get('blocking_reasons', []))} blocks)"
    )

    return result
