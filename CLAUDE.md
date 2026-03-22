# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Is

APEX-1 is a fully autonomous options trading agent where Claude (via the Anthropic API) is the brain. A scheduler wakes Claude on a cron schedule throughout the trading day, Claude reasons about market conditions using tools, places real options orders through Alpaca, manages positions, and evolves its own strategy — all without human intervention.

## Commands

```bash
# Install dependencies (Python 3.14, uses .venv)
pip install -r requirements.txt

# Run a single session manually
python agent.py --session premarket
python agent.py --session trading
python agent.py --session monitor
python agent.py --session force_close
python agent.py --session postmarket
python agent.py --session evolution

# Dry run — mocks execution tools (place_option_order, close_position, etc.) but uses real market data
python agent.py --session trading --dry-run

# Start the full scheduler (runs all sessions on cron)
python scheduler.py

# Initialize the database manually
python db/schema.py
```

There are no tests or linters configured in this project.

## Architecture

```
Scheduler (scheduler.py)  →  wakes  →  Agent Loop (agent.py)  →  calls  →  Tools (tools/)
                                              ↕
                                    Anthropic Messages API
                                    (claude-sonnet-4-20250514)
```

**agent.py** — The core agentic loop. Loads a system prompt + session-specific prompt, then loops calling `client.messages.create()` until Claude returns `stop_reason == "end_turn"`. Each `tool_use` block is dispatched to the function in `TOOL_REGISTRY`. Max 40 turns per session (safety ceiling). Supports `--dry-run` which mocks execution tools but allows real data tools.

**scheduler.py** — APScheduler with cron triggers on ET timezone. Sessions: premarket (8:30am), trading (9:45am + 2:00pm), monitor (every 5min during 10-11am/2-3pm), force_close (3:45pm), postmarket (4:30pm), evolution (5:00pm). Mon-Fri only.

**tools/__init__.py** — Central registry. `ALL_TOOLS` is the Anthropic tool definitions list (descriptions Claude reads). `TOOL_REGISTRY` maps tool names to callables. Every new tool must be added to both.

## Tool Modules

- **tools/alpaca.py** — Order execution via `alpaca-py`. Hardcoded safety limits: $40 max premium (live), $160 (paper), DTE >= 3, calls only. Forces paper mode unless `LIVE_TRADING_ENABLED=true`. Logs every entry/exit to SQLite and sends Telegram audit.
- **tools/market.py** — Market regime classification (VIX + SPY SMAs → RISK_ON/NEUTRAL/RISK_OFF), per-ticker momentum data via yfinance, earnings blackout check.
- **tools/options_flow.py** — Unusual Whales API flow alerts. Filters to calls, >$50K premium, 3-14 DTE, sweeps. Scores 0.0-1.0 with sweep concentration boost.
- **tools/ml_signal.py** — Reads external ML signals from `/Users/harilakshmanan/Cursor/autoresearch/output/latest_signal.json`. Rejects signals >4h old. Checks for ML signal decay from performance history.
- **tools/memory.py** — Read/write JSON state files in `state/`.
- **tools/telegram.py** — Audit log messaging (not an approval gate).

## State & Persistence

- **state/apex_state.json** — Working memory: capital levels, signal weights, open positions, day number, agent notes. Survives across sessions via `write_state()`.
- **state/pattern_library.json** — Claude-authored trading patterns with win_rate, sample_size, confidence. Confidence tiers: low (<5 trades, never live), medium (5-15), high (>15 + >60% win rate).
- **state/signal_performance.json** — Rolling attribution per signal source (unusual_whales, ml_signal, price_momentum, dual_source_uw_ml, triple_source_all).
- **db/trades.db** — SQLite trade journal. Tables: `trades` (every entry/exit with full signal metadata), `daily_summary`, `evolution_log`.

## Session Prompts

`prompts/system.md` defines Claude's identity and rules. Each session type has a corresponding `prompts/{session_type}.md` template that receives context variables (date, time, day_number, cycle_number, etc.) via `str.format()`.

## Environment

Requires `.env` in project root with: `ANTHROPIC_API_KEY`, `ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `UNUSUAL_WHALES_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`. `LIVE_TRADING_ENABLED=false` is the only human gate — when `true`, Claude trades live with no further approval.

## Key Safety Invariants

- Execution tools (`place_option_order`, `close_position`, `close_all_positions`, `cancel_order`) are mocked in dry-run mode; all other tools run normally.
- `_get_client()` in alpaca.py forces paper mode if `LIVE_TRADING_ENABLED != "true"`, regardless of what the caller passes.
- Position size limits are hardcoded constants in both `config.py` and `alpaca.py` — they are not read from state or influenced by Claude's reasoning.
