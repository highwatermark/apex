"""Council configuration — reviewer gates, thresholds, verdict levels."""

from pathlib import Path

# Paths
COUNCIL_DIR = Path(__file__).parent
PROMPTS_DIR = COUNCIL_DIR / "prompts"
VERDICTS_DIR = COUNCIL_DIR / "verdicts"

# Model — Haiku for cost efficiency (council reviews are focused single-prompt tasks)
COUNCIL_MODEL = "claude-haiku-4-5-20251001"
COUNCIL_MAX_TOKENS = 2048

# Which reviewers run at each gate
# Risk Officer, Signal Auditor, and Performance Analyst are now inline prompt skills
# (see prompts/trading.md and prompts/postmarket.md)
REVIEW_GATES = {
    "post_trade": ["trade_reviewer"],
    "evolution": ["evolution_validator"],
}

# Verdict levels (ordered by severity)
VERDICT_APPROVE = "APPROVE"     # Proceed as planned
VERDICT_CONCERN = "CONCERN"     # Proceed with logged concern
VERDICT_BLOCK = "BLOCK"         # Do not proceed — binding

# Consolidation rule: worst verdict wins
VERDICT_SEVERITY = {
    VERDICT_APPROVE: 0,
    VERDICT_CONCERN: 1,
    VERDICT_BLOCK: 2,
}
