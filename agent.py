"""APEX-1 Agentic Loop — Claude reasons, decides, and executes through tool calls."""

import anthropic
import json
import argparse
import logging
import sys
from pathlib import Path
from datetime import datetime
from logging.handlers import RotatingFileHandler

import pytz
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

from tools import ALL_TOOLS, TOOL_REGISTRY

# Logging setup
LOG_DIR = Path(__file__).parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    handlers=[
        RotatingFileHandler(LOG_DIR / "apex.log", maxBytes=10*1024*1024, backupCount=5),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("apex")

client = anthropic.Anthropic()
ET = pytz.timezone("America/New_York")

# Model routing — use the cheapest model that can handle the reasoning complexity
# Sonnet: complex reasoning (signal analysis, trade decisions, reflection, evolution)
# Haiku: simple/mechanical tasks (position monitoring, force close)
SESSION_MODELS = {
    "premarket":   "claude-sonnet-4-20250514",   # Complex: multi-source signal analysis, stance reasoning
    "trading":     "claude-sonnet-4-20250514",   # Complex: Signal Gate + Risk Gate checklists, contract selection
    "monitor":     "claude-haiku-4-5-20251001",  # Simple: read positions, compare to -40%/+80% thresholds
    "force_close": "claude-haiku-4-5-20251001",  # Simple: close everything unconditionally
    "postmarket":  "claude-sonnet-4-20250514",   # Complex: reflection, signal attribution, pattern discovery
    "evolution":   "claude-sonnet-4-20250514",   # Complex: statistical reasoning, weight optimization
}


def load_system_prompt() -> str:
    """Load the system prompt that defines APEX-1's identity and rules."""
    return (Path(__file__).parent / "prompts" / "system.md").read_text()


def load_session_prompt(session_type: str, context: dict) -> str:
    """Load and format a session-specific prompt template."""
    template = (Path(__file__).parent / "prompts" / f"{session_type}.md").read_text()
    return template.format(**context)


def execute_tool(tool_name: str, tool_input: dict, dry_run: bool = False) -> str:
    """Execute a tool call. In dry_run mode, mock execution-side tools."""
    execution_tools = {
        "place_option_order", "close_position", "close_all_positions", "cancel_order"
    }

    if dry_run and tool_name in execution_tools:
        return json.dumps({
            "status": "dry_run",
            "tool": tool_name,
            "input": tool_input,
            "order_placed": False,
            "message": f"[DRY RUN] {tool_name} would have been called with: {json.dumps(tool_input)[:200]}",
        })

    if tool_name not in TOOL_REGISTRY:
        return json.dumps({"error": f"Unknown tool: {tool_name}", "status": "failed"})

    func = TOOL_REGISTRY[tool_name]
    try:
        result = func(**tool_input)
        return json.dumps(result, default=str)
    except Exception as e:
        error = {"error": str(e), "tool": tool_name, "status": "failed"}
        logger.error(f"Tool error: {error}")
        return json.dumps(error)


def run_agent_session(
    session_type: str,
    context: dict,
    max_turns: int = 40,
    dry_run: bool = False,
):
    """
    Run one full agent session.
    Claude loops — calling tools, processing results — until stop_reason == 'end_turn'.
    max_turns is a safety ceiling only. Claude decides when it's done.
    """
    model = SESSION_MODELS.get(session_type, "claude-sonnet-4-20250514")
    system = load_system_prompt()
    initial_message = load_session_prompt(session_type, context)
    messages = [{"role": "user", "content": initial_message}]

    mode_label = "[DRY RUN] " if dry_run else ""
    model_short = "haiku" if "haiku" in model else "sonnet"
    logger.info(
        f"{mode_label}Starting {session_type} session [{model_short}] — "
        f"{context.get('date', '')} {context.get('time', '')}"
    )

    for turn in range(max_turns):
        try:
            response = client.messages.create(
                model=model,
                max_tokens=4096,
                system=system,
                tools=ALL_TOOLS,
                messages=messages,
            )
        except Exception as e:
            error_str = str(e)
            logger.error(f"API call failed on turn {turn + 1}: {error_str}")

            # Detect credit exhaustion — stop immediately, don't retry
            if "credit balance is too low" in error_str:
                logger.error("ANTHROPIC CREDITS EXHAUSTED — halting all sessions until credits refilled")
                try:
                    from tools.telegram import send_telegram
                    send_telegram("APEX-1 HALTED: Anthropic API credits exhausted. Refill at console.anthropic.com.")
                except Exception:
                    pass
                break

            try:
                from tools.telegram import send_telegram
                send_telegram(f"APEX-1 API ERROR in {session_type} (turn {turn+1}): {error_str[:200]}")
            except Exception:
                pass
            break

        # Log Claude's reasoning text
        for block in response.content:
            if hasattr(block, "text") and block.text:
                text_preview = block.text[:500]
                logger.info(f"Claude: {text_preview}{'...' if len(block.text) > 500 else ''}")

        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "end_turn":
            logger.info(f"Session complete — {turn + 1} turns.")
            break

        if response.stop_reason == "tool_use":
            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    tool_input_str = json.dumps(block.input)[:150]
                    logger.info(f"-> {block.name}({tool_input_str})")

                    result = execute_tool(block.name, block.input, dry_run=dry_run)

                    result_preview = result[:200]
                    logger.info(f"<- {result_preview}{'...' if len(result) > 200 else ''}")

                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result,
                    })

            messages.append({"role": "user", "content": tool_results})
    else:
        logger.warning(f"Max turns ({max_turns}) reached for {session_type}. Forcing end.")
        try:
            from tools.telegram import send_telegram
            send_telegram(
                f"APEX-1 WARNING: {session_type} session hit max turns limit ({max_turns}). "
                "Manual review recommended."
            )
        except Exception as e:
            logger.error(f"Failed to send max-turns warning: {e}")


def get_context(session_type: str) -> dict:
    """Build context dict for session prompt formatting."""
    try:
        from tools.memory import read_state
        state = read_state()
    except Exception:
        state = {}

    now = datetime.now(ET)
    windows = {9: "9:45am-11:30am ET", 14: "2:00pm-3:15pm ET"}

    return {
        "time": now.strftime("%I:%M %p"),
        "date": now.strftime("%A, %B %d %Y"),
        "day_number": state.get("day_number", 1),
        "session": session_type,
        "cycle_number": state.get("evolution_cycle_count", 0) + 1,
        "window": windows.get(now.hour, "trading window"),
        "n": state.get("trading_days_since_evolution", 0),
    }


if __name__ == "__main__":
    # Initialize database on first run
    from db.schema import init_db
    init_db()

    parser = argparse.ArgumentParser(description="APEX-1 Autonomous Trading Agent")
    parser.add_argument(
        "--session",
        required=True,
        choices=["premarket", "trading", "monitor", "force_close", "postmarket", "evolution"],
        help="Session type to run",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Dry run mode — mock execution tools, real data tools",
    )
    args = parser.parse_args()

    context = get_context(args.session)
    run_agent_session(args.session, context, dry_run=args.dry_run)
