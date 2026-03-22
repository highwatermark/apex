"""Council Tools — callable by the main APEX agent during sessions."""

import json
import logging
from pathlib import Path

from council.runner import CouncilRunner

logger = logging.getLogger("apex.council")

_runner = None


def _get_runner() -> CouncilRunner:
    global _runner
    if _runner is None:
        _runner = CouncilRunner()
    return _runner


def council_pre_trade_review(
    ticker: str,
    contract_symbol: str,
    quantity: int,
    limit_price: float,
    total_premium: float,
    is_paper: bool = True,
    signal_sources: str = "",
    uw_score: float = None,
    uw_sweep_count: int = None,
    ml_confidence: float = None,
    ml_decay_flag: bool = False,
    momentum_5m: str = "",
    momentum_1h: str = "",
    regime: str = "",
    vix: float = None,
    daily_pnl_pct: float = None,
    open_positions_count: int = 0,
    live_capital_current: float = None,
    pattern_match: str = "",
    signal_performance: dict = None,
) -> dict:
    """
    Run pre-trade council review (Risk Officer + Signal Auditor).
    Call this BEFORE placing any order. If verdict is BLOCK, do not trade.

    Returns:
        {
            "verdict": "APPROVE"|"CONCERN"|"BLOCK",
            "blocking_reasons": [...],
            "concerns": [...],
            "reviewers": [...],
            "proceed": bool
        }
    """
    context = {
        "review_type": "pre_trade",
        "trade_proposal": {
            "ticker": ticker,
            "contract_symbol": contract_symbol,
            "quantity": quantity,
            "limit_price": limit_price,
            "total_premium": total_premium,
            "is_paper": is_paper,
        },
        "signals": {
            "sources": signal_sources,
            "uw_score": uw_score,
            "uw_sweep_count": uw_sweep_count,
            "ml_confidence": ml_confidence,
            "ml_decay_flag": ml_decay_flag,
            "momentum_5m": momentum_5m,
            "momentum_1h": momentum_1h,
        },
        "market": {
            "regime": regime,
            "vix": vix,
        },
        "account": {
            "daily_pnl_pct": daily_pnl_pct,
            "open_positions_count": open_positions_count,
            "live_capital_current": live_capital_current,
            "is_paper": is_paper,
        },
        "pattern_match": pattern_match,
        "signal_performance": signal_performance or {},
    }

    runner = _get_runner()
    result = runner.run_review("pre_trade", context)

    # Add a simple proceed flag for the agent
    result["proceed"] = result["verdict"] != "BLOCK"

    logger.info(
        f"Council pre-trade [{ticker}]: {result['verdict']} "
        f"({len(result.get('blocking_reasons', []))} blocks, "
        f"{len(result.get('concerns', []))} concerns)"
    )

    return result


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


def council_daily_review(
    date: str,
    trades_today: list = None,
    daily_pnl_dollar: float = None,
    daily_pnl_pct: float = None,
    regime_history: str = "",
    live_capital_start: float = None,
    live_capital_end: float = None,
    paper_pnl: float = None,
    signal_performance: dict = None,
    pattern_library: dict = None,
    trades_won: int = 0,
    trades_lost: int = 0,
    consecutive_losing_days: int = 0,
) -> dict:
    """
    Run daily council review (Performance Analyst).
    Call this during postmarket session.

    Returns:
        {
            "verdict": "APPROVE"|"CONCERN"|"BLOCK",
            "reviewers": [...],
            "concerns": [...],
        }
    """
    context = {
        "review_type": "daily",
        "date": date,
        "daily_summary": {
            "trades_today": trades_today or [],
            "daily_pnl_dollar": daily_pnl_dollar,
            "daily_pnl_pct": daily_pnl_pct,
            "trades_won": trades_won,
            "trades_lost": trades_lost,
            "consecutive_losing_days": consecutive_losing_days,
        },
        "capital": {
            "live_start": live_capital_start,
            "live_end": live_capital_end,
            "paper_pnl": paper_pnl,
        },
        "regime_history": regime_history,
        "signal_performance": signal_performance or {},
        "pattern_library_summary": {
            "total_patterns": (pattern_library or {}).get("total_patterns", 0),
            "active_patterns": len([
                p for p in (pattern_library or {}).get("patterns", [])
                if p.get("active", False)
            ]),
        },
    }

    runner = _get_runner()
    result = runner.run_review("daily", context)

    logger.info(f"Council daily review [{date}]: {result['verdict']}")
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
