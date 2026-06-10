# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Is

APEX-1 is a fully autonomous options trading agent where Claude (via the Anthropic API) is the brain. A scheduler wakes Claude on a cron schedule throughout the trading day, Claude reasons about market conditions using tools, places real options orders through Alpaca, manages positions, and evolves its own strategy — all without human intervention.

The signal is fully owned and computed from Alpaca: a **dealer-gamma (GEX) map** plus **momentum**. There are no external signal vendors. The only external dependencies are **Anthropic** (reasoning) and **Alpaca** (broker + all market data); Telegram is used for audit notifications.

## Commands

```bash
# Install dependencies (uses .venv)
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

# Run tests
python -m pytest tests/ -v

# Generate signals manually (GEX + momentum)
python -c "from tools.signal import generate_signals; print(generate_signals())"

# Inspect the gamma map for one underlying
python -c "from tools.gex import compute_gex; print(compute_gex('SPY'))"
```

There are no linters configured in this project.

## Architecture

```
Scheduler (scheduler.py)  →  wakes  →  Agent Loop (agent.py)  →  calls  →  Tools (tools/)
                                              ↕
                                    Anthropic Messages API
                                    (claude-sonnet-4 / haiku per session)
```

**agent.py** — The core agentic loop. Loads a system prompt + session-specific prompt, then loops calling `client.messages.create()` until Claude returns `stop_reason == "end_turn"`. Each `tool_use` block is dispatched to the function in `TOOL_REGISTRY`. Max 40 turns per session (safety ceiling). Supports `--dry-run` which mocks execution tools but allows real data tools. Routes simple sessions (monitor, force_close) to Haiku and reasoning sessions to Sonnet.

**scheduler.py** — APScheduler with cron triggers on ET timezone. Jobs: signal generation (8:15am), premarket (8:30am), trading (9:45am + 2:00pm), monitor (every 5min during 10am-3pm), force_close (3:45pm), postmarket (4:30pm), evolution (5:00pm). Mon-Fri only.

**tools/__init__.py** — Central registry. `ALL_TOOLS` is the Anthropic tool definitions list (descriptions Claude reads). `TOOL_REGISTRY` maps tool names to callables. Every new tool must be added to both. `SIGNAL_SOURCES` lists the attribution keys.

## Tool Modules

- **tools/blackscholes.py** — Shared, dependency-free option math (scipy): call delta, call gamma, and a bisection implied-vol solver. Used by both the chain selection and the GEX engine so the formula lives in one place.
- **tools/gex.py** — Dealer-gamma (GEX) map. Pulls calls+puts with open interest from the Alpaca contracts endpoint, computes gamma locally (Black-Scholes), and aggregates to net GEX, the zero-gamma flip, and call/put walls. The primary, leading structural signal. OI is T+1 (prior close) — a session-open structural read, documented as such.
- **tools/signal.py** — Signal engine. `generate_signals()` (8:15am) scores each universe ticker into long-call candidates (`negative_gamma_breakout` / `positive_gamma_drift`) and writes `state/signals.json`. `get_signals()` is the in-session reader with freshness + decay gating. Replaces the old UW scorer and ML reader.
- **tools/market.py** — Regime classification (SPY ATM implied vol as a VIX replacement + SPY SMAs → RISK_ON/NEUTRAL/RISK_OFF), per-ticker momentum/volume/ORB from Alpaca bars, and earnings blackout (ETFs exempt; single names fail-closed). No yfinance.
- **tools/alpaca.py** — Market data + order execution via `alpaca-py`. Builds option chains from the contracts endpoint with locally-computed IV/delta, provides `get_spot_price` and compounding-aware `suggest_position_size`. Hardcoded safety limits: $40 max premium (live), $160 (paper), DTE >= 3, calls only, max 3 positions, 8% daily drawdown halt. Forces paper unless `LIVE_TRADING_ENABLED=true`. Logs every entry/exit to SQLite and sends Telegram audit.
- **tools/memory.py** — Read/write JSON state files in `state/` with file locking.
- **tools/trades_db.py** — Query the trade journal (episodic memory).
- **tools/telegram.py** — Audit log messaging (not an approval gate).

## State & Persistence

- **state/apex_state.json** — Working memory: capital levels, signal weights (`gex`, `momentum`), open positions, day number, agent notes. Survives across sessions via `write_state()`.
- **state/signals.json** — Pre-scored GEX + momentum candidates written at 8:15am; read by `get_signals()`.
- **state/pattern_library.json** — Claude-authored patterns with win_rate, sample_size, confidence. Tiers: low (<5 trades, never live), medium (5-15), high (>15 + >60% win rate).
- **state/signal_performance.json** — Rolling attribution per source: `gex_breakout`, `gex_drift`, `momentum`, `combined`.
- **db/trades.db** — SQLite trade journal. `trades` columns carry generic signal metadata (`signal_sources`, `signal_confidence`, `gex_net`, `gamma_regime`, `momentum_aligned`, `regime_at_entry`). Tables: `trades`, `daily_summary`, `evolution_log`.

## Session Prompts

`prompts/system.md` defines Claude's identity and rules. Each session type has a corresponding `prompts/{session_type}.md` template that receives context variables via `str.format()`.

## Environment

Requires `.env` in project root with: `ANTHROPIC_API_KEY`, `ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `ALPACA_BASE_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`. `LIVE_TRADING_ENABLED=false` is the only human gate — when `true`, Claude trades live with no further approval. (No Unusual Whales key; no yfinance.)

## Review System (gstack-inspired)

Two-tier review governance in `council/`.

**Inline skills (zero API cost, embedded in session prompts):**
- **Signal Gate** — 6-point checklist in `prompts/trading.md`. Validates the GEX setup, regime coherence, momentum confirmation, upside room to the call wall, source health, pattern match. FAIL = skip trade.
- **Risk Gate** — 9-point checklist in `prompts/trading.md`. Validates sizing, concentration, position count, ticker concentration, drawdown, regime, DTE, spread quality, losing streak. FAIL = skip, WARN = halve size.
- **Daily Analyst** — 7-section framework in `prompts/postmarket.md`. P&L attribution by source, decay scan, regime accuracy, frequency, capital trajectory, pattern health, tomorrow recommendation.

**Agent calls (separate Claude API calls, independent perspective):**
- `council_post_trade_review` — Trade Reviewer. Assesses entry/exit quality, luck vs edge.
- `council_evolution_review` — Evolution Validator. Challenges weight changes for statistical validity. BLOCK verdicts are binding.

**Key files**: `council/runner.py` (orchestration + verdict parsing), `council/tools.py` (2 registered tool functions), `council/prompts/*.md` (adversarial system prompts), `council/verdicts/` (JSON audit trail).

**Fail-open design**: If a reviewer API call errors, the runner returns CONCERN (not BLOCK).

## GEX + Momentum Signal

The signal has two layers: a slow structural **map** and a fast **trigger**.

**Structural (leading) — `tools/gex.py`.** Net GEX sign sets the regime: positive = dealers suppress volatility (price pins / mean-reverts toward walls); negative = dealers amplify volatility (price trends / breaks out). The zero-gamma flip is where the regime changes; the call/put walls are peak-gamma strikes that act as magnets/barriers. Gamma is computed locally via Black-Scholes; open interest comes from the Alpaca contracts endpoint; the dealer sign convention is in `config.py` (`DEALER_CALL_SIGN`/`DEALER_PUT_SIGN`).

**Trigger (confirming) — `tools/market.py`.** ORB, volume ratio, and 5m/1h momentum confirm the entry. Momentum never enters alone.

**Long-call setups (`tools/signal.py`):**
- `negative_gamma_breakout` — net GEX < 0, spot above the flip, momentum up.
- `positive_gamma_drift` — net GEX > 0, spot below the call wall with room, momentum up.

**Universe (`config.GEX_UNIVERSE`):** liquid index ETFs (SPY, QQQ, IWM) — deep gamma, tight spreads, and no earnings (which removes the earnings dependency). Single names can be added later with an Alpaca corporate-actions earnings source.

**Data sourcing & caveats:** Open interest comes from the Alpaca contracts endpoint (T+1, prior close); gamma and IV are computed locally (Black-Scholes). Option bid/ask at selection/execution come from **real-time OPRA quotes** (`get_option_chain` → `_fetch_option_quotes`), included in the Algo Trader Plus subscription; if a live quote is missing the EOD close is used and the contract's `source` is flagged `alpaca_close`. VIX is not offered by Alpaca at any tier, so the regime gauge is **SPY ~30-day ATM implied vol** (`_spy_vol_gauge`, tenor-matched to VIX), with thresholds in `config.py` (`REGIME_VOL_RISKOFF`/`REGIME_VOL_NEUTRAL`) that are deliberately tunable from paper data. yfinance was evaluated as a free VIX source and rejected: an intermittently-failing scrape must not gate trade decisions. Whether a more VIX-faithful number (e.g. a variance-strip mini-VIX) adds value is a question to settle from paper performance.

## Compounding & the Validation Gate

- **Sizing** — `suggest_position_size` risks `RISK_FRACTION` (1%) of current equity per trade, derived from the -40% stop, clamped to the hard premium ceiling. On a large paper account the $160 ceiling binds by design; raising it is a deliberate decision to make only after the validation gate.
- **Validation gate** — no scaling on an unproven edge. Stay paper-only until ≥ 20 closed trades show positive measured expectancy. Evolution does not retune weights before that minimum sample exists.

## Key Safety Invariants

- Execution tools (`place_option_order`, `close_position`, `close_all_positions`, `cancel_order`) are mocked in dry-run mode; all other tools run normally.
- `_get_client()` in alpaca.py forces paper mode if `LIVE_TRADING_ENABLED != "true"`, regardless of what the caller passes.
- Position-count, daily-drawdown, DTE, calls-only, and premium-ceiling checks are enforced in the tool layer (`place_option_order`), not just in prompts. Fractional sizing is layered under these ceilings and never overrides them.
- Position size limits are hardcoded constants in `config.py` and re-checked in `alpaca.py` — they are not read from state or influenced by Claude's reasoning.
