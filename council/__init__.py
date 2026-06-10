"""APEX-1 Council — gstack-inspired review governance for autonomous trading.

Two-tier review system:
  - Inline skills (Signal Gate, Risk Gate, Daily Analyst): structured checklists
    embedded in session prompts. Zero API cost, same reasoning context.
  - Agent calls (Trade Reviewer, Evolution Validator): separate Claude API calls
    with adversarial prompts. Used where independent perspective matters.
"""

from council.runner import CouncilRunner
from council.tools import (
    council_post_trade_review,
    council_evolution_review,
)

__all__ = [
    "CouncilRunner",
    "council_post_trade_review",
    "council_evolution_review",
]
