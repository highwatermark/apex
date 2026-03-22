"""Council configuration — reviewer gates, thresholds, verdict levels."""

from pathlib import Path

# Paths
COUNCIL_DIR = Path(__file__).parent
PROMPTS_DIR = COUNCIL_DIR / "prompts"
VERDICTS_DIR = COUNCIL_DIR / "verdicts"

# Model — same as main agent for consistency
COUNCIL_MODEL = "claude-sonnet-4-20250514"
COUNCIL_MAX_TOKENS = 2048

# Which reviewers run at each gate
REVIEW_GATES = {
    "pre_trade": ["risk_officer", "signal_auditor"],
    "post_trade": ["trade_reviewer"],
    "daily": ["performance_analyst"],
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
