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

# Run tests
python -m pytest tests/ -v

# Generate ML signals manually
python -c "from tools.signal_scorer import generate_signals; print(generate_signals())"
```

There are no linters configured in this project.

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
- **tools/signal_scorer.py** — Live signal scorer. Fetches UW flow alerts, scores using autoresearch-optimized params (Sharpe 8.60 config), writes `state/ml_signals.json`. Runs at 8:15am ET before premarket.
- **tools/ml_signal.py** — Reads scored ML signals from `state/ml_signals.json`. Rejects signals >4h old. Checks for ML signal decay from performance history.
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

## Review System (gstack-inspired)

Two-tier review governance in `council/` — adapted from gstack's multi-pass review council pattern.

**Inline skills (zero API cost, embedded in session prompts):**
- **Signal Gate** — 7-point checklist in `prompts/trading.md`. Validates signal confluence, source quality, ML decay, momentum alignment, source health, pattern match. FAIL = skip trade.
- **Risk Gate** — 9-point checklist in `prompts/trading.md`. Validates position sizing, capital concentration, position count, drawdown, regime, DTE, spread quality, losing streak. FAIL = skip trade, WARN = reduce size 50%.
- **Daily Analyst** — 7-section framework in `prompts/postmarket.md`. P&L attribution by source, signal decay scan, regime accuracy, trade frequency, capital trajectory, pattern health, tomorrow recommendation.

These became skills (not agent calls) because their checks are mechanical/threshold-based — the agent already has all the data and the checks are objective.

**Agent calls (separate Claude API calls, independent perspective):**
- `council_post_trade_review` — Trade Reviewer. Assesses entry/exit quality, luck vs edge. Separate call because the agent cannot objectively grade its own trades.
- `council_evolution_review` — Evolution Validator. Challenges weight changes for statistical validity. Separate call because the proposer cannot validate its own proposal. BLOCK verdicts are binding.

**Key files**:
- `council/runner.py` — Orchestrates reviewer API calls, parses structured verdicts (APPROVE/CONCERN/BLOCK), saves JSON artifacts to `council/verdicts/`
- `council/tools.py` — 2 tool functions registered in `tools/__init__.py`
- `council/prompts/trade_reviewer.md`, `council/prompts/evolution_validator.md` — Adversarial system prompts
- `council/verdicts/` — Timestamped JSON audit trail of agent-call review decisions

**Adding a new agent-call reviewer**: Create a prompt in `council/prompts/{name}.md` (format: VERDICT/REASONING/FLAGS/CONDITIONS), add the name to the appropriate gate in `council/config.py`.

**Fail-open design**: If a reviewer API call errors, the runner returns CONCERN (not BLOCK).

## ML Signal Scorer — Performance Baselines

The signal scorer (`tools/signal_scorer.py`) uses parameters optimized by the `autoresearch-momentum` research loop (Run 2). Scoring logic ported from `prepare.py:score_signal()`, parameters from the promoted Sharpe 8.60 config in `train.py`.

### Research Benchmarks (out-of-sample test set)

| Metric | Value | Significance |
|--------|-------|-------------|
| Test Sharpe | **8.60** | Risk-adjusted return; >3.0 is exceptional |
| Win Rate | **64.4%** | % of scored signals that were profitable |
| Profit Factor | **5.03** | Gross profit / gross loss; >2.0 is strong |
| Max Drawdown | **1.1%** | Worst peak-to-trough on test data |
| Max Consecutive Losses | **3** | Longest losing streak observed |
| Expectancy | **$284.79/trade** | Average P&L per trade |
| Total Test Trades | **59** | Over ~30% of 90-day dataset |

### What "Good" Looks Like in Live

- **Win rate 55-65%** is on-target (64% in research, expect slight decay live)
- **Win rate 50-55%** is acceptable but warrants monitoring
- **Win rate < 50% over 10+ trades** triggers medium decay alert (weight reduced 8%)
- **Win rate < 40% over 10+ trades** triggers high decay alert (weight reduced 15%, require UW confirmation)
- **Win rate < 35% sustained** means the scoring parameters need re-optimization via a new autoresearch run

### Scoring System

- Score >= 6 (`MIN_SCORE`): signal accepted, confidence 0.60
- Score 8-9: high conviction, confidence 0.75-0.85
- Score 10+: very high conviction, confidence 0.85+
- Score 12+: maximum conviction, confidence capped at 1.0

### Key Scoring Drivers (from ablation testing)

- **Premium size is critical** — removing premium scoring cratered Sharpe from 8.60 to 0.07
- **Sweep detection matters** — removing sweep scoring dropped Sharpe significantly
- **Floor trades are noise** — weight set to 0 (improved Sharpe when removed)
- **Ticker exclusions are essential** — TSLA, MSTR, SMH, SNDK, GOOG, NVDA all tested negative

### Signal Generation Schedule

Runs at **8:15am ET** (15 min before premarket). Writes to `state/ml_signals.json`. APEX-1's `get_ml_signals()` reads this file and applies a 4-hour freshness check.

## Key Safety Invariants

- Execution tools (`place_option_order`, `close_position`, `close_all_positions`, `cancel_order`) are mocked in dry-run mode; all other tools run normally.
- `_get_client()` in alpaca.py forces paper mode if `LIVE_TRADING_ENABLED != "true"`, regardless of what the caller passes.
- Position size limits are hardcoded constants in both `config.py` and `alpaca.py` — they are not read from state or influenced by Claude's reasoning.
