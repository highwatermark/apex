"""Council Runner — orchestrates reviewer calls, parses verdicts, saves artifacts."""

import anthropic
import json
import logging
import re
from datetime import datetime
from pathlib import Path

from council.config import (
    COUNCIL_MODEL,
    COUNCIL_MAX_TOKENS,
    PROMPTS_DIR,
    VERDICTS_DIR,
    REVIEW_GATES,
    VERDICT_APPROVE,
    VERDICT_CONCERN,
    VERDICT_BLOCK,
    VERDICT_SEVERITY,
)

logger = logging.getLogger("apex.council")

VERDICTS_DIR.mkdir(exist_ok=True)


class CouncilRunner:
    """Runs reviewer panels and consolidates verdicts."""

    def __init__(self):
        self.client = anthropic.Anthropic()

    def run_review(self, gate: str, context: dict) -> dict:
        """
        Run all reviewers for a gate. Returns consolidated verdict.

        Args:
            gate: One of 'pre_trade', 'post_trade', 'daily', 'evolution'
            context: Dict of relevant data for reviewers to assess

        Returns:
            {
                "gate": str,
                "verdict": "APPROVE"|"CONCERN"|"BLOCK",
                "reviewers": [
                    {"name": str, "verdict": str, "reasoning": str, "flags": list, "conditions": list}
                ],
                "blocking_reasons": list,  # Non-empty only if BLOCK
                "concerns": list,          # Non-empty only if CONCERN+
                "timestamp": str,
            }
        """
        reviewer_names = REVIEW_GATES.get(gate, [])
        if not reviewer_names:
            return {
                "gate": gate,
                "verdict": VERDICT_APPROVE,
                "reviewers": [],
                "blocking_reasons": [],
                "concerns": [],
                "timestamp": datetime.now().isoformat(),
            }

        reviewer_results = []
        for name in reviewer_names:
            result = self._call_reviewer(name, context)
            reviewer_results.append(result)

        consolidated = self._consolidate(gate, reviewer_results)

        # Save verdict artifact
        self._save_verdict(consolidated)

        return consolidated

    def _call_reviewer(self, name: str, context: dict) -> dict:
        """Call a single reviewer via Claude API with its specialized prompt."""
        prompt_path = PROMPTS_DIR / f"{name}.md"
        if not prompt_path.exists():
            logger.error(f"Reviewer prompt not found: {prompt_path}")
            return {
                "name": name,
                "verdict": VERDICT_APPROVE,
                "reasoning": f"Reviewer prompt missing for {name}. Defaulting to APPROVE.",
                "flags": [],
                "conditions": [],
            }

        system_prompt = prompt_path.read_text()

        # Build the user message with full context
        user_message = (
            "Review the following and return your verdict.\n\n"
            f"```json\n{json.dumps(context, indent=2, default=str)}\n```"
        )

        try:
            response = self.client.messages.create(
                model=COUNCIL_MODEL,
                max_tokens=COUNCIL_MAX_TOKENS,
                system=system_prompt,
                messages=[{"role": "user", "content": user_message}],
            )

            raw_text = ""
            for block in response.content:
                if hasattr(block, "text"):
                    raw_text += block.text

            return self._parse_reviewer_response(name, raw_text)

        except Exception as e:
            logger.error(f"Council reviewer {name} failed: {e}")
            # Fail-open: if the reviewer crashes, don't block trading
            return {
                "name": name,
                "verdict": VERDICT_CONCERN,
                "reasoning": f"Reviewer {name} errored: {str(e)[:200]}. Proceeding with caution.",
                "flags": [f"reviewer_error:{name}"],
                "conditions": [],
            }

    def _parse_reviewer_response(self, name: str, raw_text: str) -> dict:
        """
        Parse structured verdict from reviewer response.
        Expected format in the response:
            VERDICT: APPROVE|CONCERN|BLOCK
            REASONING: ...
            FLAGS: flag1, flag2
            CONDITIONS: condition1, condition2
        """
        verdict = VERDICT_APPROVE
        reasoning = raw_text.strip()
        flags = []
        conditions = []

        # Extract VERDICT line
        verdict_match = re.search(
            r"VERDICT:\s*(APPROVE|CONCERN|BLOCK)", raw_text, re.IGNORECASE
        )
        if verdict_match:
            verdict = verdict_match.group(1).upper()

        # Extract REASONING block
        reasoning_match = re.search(
            r"REASONING:\s*(.+?)(?=\n(?:FLAGS|CONDITIONS|VERDICT):|$)",
            raw_text,
            re.DOTALL | re.IGNORECASE,
        )
        if reasoning_match:
            reasoning = reasoning_match.group(1).strip()

        # Extract FLAGS
        flags_match = re.search(
            r"FLAGS:\s*(.+?)(?=\n(?:REASONING|CONDITIONS|VERDICT):|$)",
            raw_text,
            re.DOTALL | re.IGNORECASE,
        )
        if flags_match:
            raw_flags = flags_match.group(1).strip()
            flags = [f.strip().strip("-•* ") for f in raw_flags.split("\n") if f.strip() and f.strip() != "none"]

        # Extract CONDITIONS
        conditions_match = re.search(
            r"CONDITIONS:\s*(.+?)(?=\n(?:REASONING|FLAGS|VERDICT):|$)",
            raw_text,
            re.DOTALL | re.IGNORECASE,
        )
        if conditions_match:
            raw_conds = conditions_match.group(1).strip()
            conditions = [c.strip().strip("-•* ") for c in raw_conds.split("\n") if c.strip() and c.strip() != "none"]

        return {
            "name": name,
            "verdict": verdict,
            "reasoning": reasoning[:1000],  # Cap for storage
            "flags": flags,
            "conditions": conditions,
        }

    def _consolidate(self, gate: str, results: list) -> dict:
        """Consolidate multiple reviewer verdicts. Worst verdict wins."""
        worst_verdict = VERDICT_APPROVE
        blocking_reasons = []
        concerns = []

        for r in results:
            severity = VERDICT_SEVERITY.get(r["verdict"], 0)
            if severity > VERDICT_SEVERITY.get(worst_verdict, 0):
                worst_verdict = r["verdict"]

            if r["verdict"] == VERDICT_BLOCK:
                blocking_reasons.append(f"[{r['name']}] {r['reasoning'][:300]}")
            elif r["verdict"] == VERDICT_CONCERN:
                concerns.append(f"[{r['name']}] {r['reasoning'][:300]}")

        return {
            "gate": gate,
            "verdict": worst_verdict,
            "reviewers": results,
            "blocking_reasons": blocking_reasons,
            "concerns": concerns,
            "timestamp": datetime.now().isoformat(),
        }

    def _save_verdict(self, verdict: dict):
        """Save verdict to JSON file for audit trail."""
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        gate = verdict["gate"]
        filename = f"{ts}_{gate}.json"
        path = VERDICTS_DIR / filename
        try:
            path.write_text(json.dumps(verdict, indent=2, default=str))
            logger.info(f"Council verdict saved: {filename} -> {verdict['verdict']}")
        except Exception as e:
            logger.error(f"Failed to save verdict: {e}")
