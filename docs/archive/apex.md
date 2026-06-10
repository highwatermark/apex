# APEX-1 — Autonomous Trading Agent
### Claude Code Development Prompt
**Project root:** `/Users/harilakshmanan/Cursor/apex`

> ⚠️ **SUPERSEDED (2026-06-10).** This is the original build spec and describes the
> retired Unusual Whales + ML + yfinance architecture. It is kept only as a historical
> record. For the current system — a fully owned GEX + momentum signal computed from
> Alpaca, with no external signal vendors — see `CLAUDE.md`, `CHANGELOG.md`, and
> `docs/plans/2026-06-10-remove-external-deps-first-principles.md`. Do not build from
> this file.

---

## MISSION

Build APEX-1: a fully autonomous trading agent where Claude is the brain.

The agent wakes up on a schedule, reads its own memory, reasons about market conditions, identifies high-conviction options setups, **places real orders through Alpaca**, manages open positions, closes them at targets or stops, compounds capital, reflects on performance, and evolves its own strategy — all without any human in the loop.

The measure of success is not a Telegram message. The measure of success is the account balance growing from $200 to $600–$1000 over 30 days through Claude's own decisions and executions.

Telegram messages are audit logs, not approval gates.

---

## ARCHITECTURE PRINCIPLE

```
Claude = the agent (brain, decision-maker, executor)
Tools  = Claude's hands (market data, order placement, memory, reporting)
Scheduler = the alarm clock (wakes Claude at the right times)
State files = Claude's memory (persists across sessions)
```

No rules engine. No hardcoded signal thresholds that bypass Claude.
Claude reasons through every decision. Tools enforce only physical safety limits
(position size ceiling, DTE minimum) — not strategic ones.

---

## PROJECT STRUCTURE

```
/Users/harilakshmanan/Cursor/apex/
├── agent.py                    # Core agentic loop
├── scheduler.py                # APScheduler — wakes Claude on schedule
├── config.py                   # Env loading, constants
├── tools/
│   ├── __init__.py             # ALL_TOOLS list — every tool definition
│   ├── memory.py               # read/write all state files
│   ├── market.py               # regime, price data, earnings calendar
│   ├── options_flow.py         # Unusual Whales flow + sweep concentration
│   ├── alpaca.py               # account, positions, place order, close
│   ├── ml_signal.py            # autoresearch signal reader + decay check
│   └── telegram.py             # send message (audit log only)
├── prompts/
│   ├── system.md               # Claude's identity, mission, memory layers
│   ├── premarket.md            # 8:30am session context
│   ├── trading.md              # 9:45am and 2:00pm session context
│   ├── monitor.md              # every 5 min position check
│   ├── force_close.md          # 3:45pm hard close
│   ├── postmarket.md           # 4:30pm reflection + attribution
│   └── evolution.md            # every 5 trading days strategy update
├── state/
│   ├── apex_state.json         # working memory
│   ├── pattern_library.json    # semantic memory — discovered patterns
│   └── signal_performance.json # procedural memory — signal attribution
├── db/
│   └── trades.db               # SQLite — immutable trade journal
├── logs/
│   └── apex.log                # structured JSON per agent run
├── requirements.txt
└── README.md
```

---

## ENVIRONMENT

Create `/Users/harilakshmanan/Cursor/apex/.env` — pull values from existing momentum-agent environment:

```
ANTHROPIC_API_KEY=...
ALPACA_API_KEY=...
ALPACA_SECRET_KEY=...
ALPACA_BASE_URL=https://paper-api.alpaca.markets
UNUSUAL_WHALES_API_KEY=...
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_ID=...
LIVE_TRADING_ENABLED=false
```

`LIVE_TRADING_ENABLED=false` forces all orders to paper until manually flipped to `true`.
This is the only human gate in the system. Once set to `true`, Claude trades live with no further approval needed.

---

## STATE FILES

### `state/apex_state.json`

```json
{
  "day_number": 0,
  "live_capital_start_usd": 200.00,
  "live_capital_current_usd": 200.00,
  "paper_capital_start_usd": 800.00,
  "paper_capital_current_usd": 800.00,
  "signal_weights": {
    "unusual_whales": 0.40,
    "ml_signal": 0.40,
    "price_momentum": 0.20
  },
  "open_positions": [],
  "last_regime": "UNKNOWN",
  "trading_days_since_evolution": 0,
  "evolution_cycle_count": 0,
  "last_hypothesis": "",
  "daily_pnl_history": [],
  "total_trades": 0,
  "total_wins": 0,
  "agent_notes": "",
  "last_updated": ""
}
```

### `state/pattern_library.json`

```json
{
  "patterns": [],
  "total_patterns": 0,
  "last_updated": null
}
```

Each pattern Claude writes:
```json
{
  "id": "p001",
  "observation": "NVDA UW sweeps Monday pre-market in RISK_ON",
  "win_rate": 0.73,
  "sample_size": 11,
  "avg_return_pct": 62,
  "confidence": "medium",
  "last_seen": "2026-03-22",
  "active": true,
  "created_at": "2026-03-22T09:00:00"
}
```

Confidence rules:
- `low` if sample_size < 5 → never use for live capital
- `medium` if sample_size 5–15
- `high` if sample_size > 15 AND win_rate > 0.60

### `state/signal_performance.json`

```json
{
  "unusual_whales":   {"trades": 0, "wins": 0, "win_rate": null, "avg_return_pct": null, "false_positive_rate": null},
  "ml_signal":        {"trades": 0, "wins": 0, "win_rate": null, "avg_return_pct": null, "out_of_sample_last_20": null},
  "price_momentum":   {"trades": 0, "wins": 0, "win_rate": null, "avg_return_pct": null},
  "dual_source_uw_ml":   {"trades": 0, "wins": 0, "win_rate": null, "avg_return_pct": null},
  "triple_source_all":   {"trades": 0, "wins": 0, "win_rate": null, "avg_return_pct": null}
}
```

`dual_source_uw_ml` and `triple_source_all` are the most important rows.
They validate whether signal confluence is actually improving outcomes.

---

## SQLITE SCHEMA

`db/schema.py` — auto-create on first run:

```sql
CREATE TABLE IF NOT EXISTS trades (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL,
  ticker TEXT NOT NULL,
  contract_symbol TEXT,
  direction TEXT DEFAULT 'call',
  entry_price REAL,
  exit_price REAL,
  quantity INTEGER,
  premium_paid REAL,
  premium_received REAL,
  pnl_dollar REAL,
  pnl_pct REAL,
  exit_reason TEXT,
  signal_sources TEXT,
  conviction_score REAL,
  uw_score REAL,
  uw_sweep_concentration INTEGER,
  ml_confidence REAL,
  ml_decay_flag INTEGER DEFAULT 0,
  momentum_aligned INTEGER,
  is_paper INTEGER DEFAULT 0,
  entry_time TEXT,
  exit_time TEXT,
  regime_at_entry TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS daily_summary (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT UNIQUE NOT NULL,
  regime TEXT,
  live_start REAL, live_end REAL, live_pnl REAL,
  paper_pnl REAL,
  trades_taken INTEGER, trades_won INTEGER, trades_lost INTEGER,
  win_rate REAL,
  evolution_ran INTEGER DEFAULT 0,
  notes TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS evolution_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cycle_number INTEGER,
  date TEXT,
  old_weights TEXT, new_weights TEXT,
  hypothesis TEXT,
  trades_scored INTEGER,
  sharpe_5day REAL,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
```

---

## TOOLS

### `tools/memory.py`

```python
import json
from datetime import datetime
from pathlib import Path

def read_state() -> dict:
    """Read working memory. Always call this first in every session."""
    with open("state/apex_state.json") as f:
        return json.load(f)

def write_state(updates: dict) -> dict:
    """
    Merge updates into working memory and persist to disk.
    Call at the end of every session with all capital, position,
    and notes changes. This is how memory survives across wake-ups.
    """
    state = json.loads(Path("state/apex_state.json").read_text())
    state.update(updates)
    state["last_updated"] = datetime.now().isoformat()
    Path("state/apex_state.json").write_text(json.dumps(state, indent=2))
    return {"status": "ok", "updated_fields": list(updates.keys())}

def read_patterns() -> dict:
    """
    Read pattern library — patterns Claude has discovered and written.
    Check this before every trade to see if today's setup matches a known pattern.
    """
    with open("state/pattern_library.json") as f:
        return json.load(f)

def write_pattern(pattern: dict) -> dict:
    """
    Write a newly discovered trading pattern to permanent memory.
    Only call when you have at least 5 historical trades supporting it.
    Required fields: observation, win_rate, sample_size, avg_return_pct, confidence.
    """
    lib = json.loads(Path("state/pattern_library.json").read_text())
    pattern["id"] = f"p{lib['total_patterns'] + 1:03d}"
    pattern["created_at"] = datetime.now().isoformat()
    lib["patterns"].append(pattern)
    lib["total_patterns"] += 1
    lib["last_updated"] = datetime.now().isoformat()
    Path("state/pattern_library.json").write_text(json.dumps(lib, indent=2))
    return {"status": "ok", "pattern_id": pattern["id"]}

def read_signal_performance() -> dict:
    """
    Read rolling attribution stats per signal source.
    Use this in every evolution cycle and postmarket session.
    """
    with open("state/signal_performance.json") as f:
        return json.load(f)

def update_signal_performance(source: str, won: bool, return_pct: float) -> dict:
    """
    Update rolling win rate for a signal source after a trade closes.
    Call this in postmarket for every closed trade.
    source: 'unusual_whales' | 'ml_signal' | 'price_momentum' |
            'dual_source_uw_ml' | 'triple_source_all'
    """
    perf = json.loads(Path("state/signal_performance.json").read_text())
    s = perf[source]
    s["trades"] = (s["trades"] or 0) + 1
    s["wins"]   = (s["wins"]   or 0) + (1 if won else 0)
    s["win_rate"] = round(s["wins"] / s["trades"], 3)
    prev = s["avg_return_pct"] or 0
    s["avg_return_pct"] = round((prev * (s["trades"] - 1) + return_pct) / s["trades"], 2)
    Path("state/signal_performance.json").write_text(json.dumps(perf, indent=2))
    return {"status": "ok", "source": source, "new_win_rate": s["win_rate"]}
```

---

### `tools/market.py`

```python
def get_regime() -> dict:
    """
    Classify current market regime. Call this first in pre-market.
    Returns: regime ('RISK_ON'|'NEUTRAL'|'RISK_OFF'), vix, spy_price,
             spy_vs_sma20_pct, spy_vs_sma50_pct.
    
    Logic:
      VIX > 28                          → RISK_OFF
      VIX 20-28 OR spy below sma20      → NEUTRAL
      VIX < 20 AND spy above sma20      → RISK_ON
    
    Use yfinance or Alpaca data API for SPY bars and VIX.
    """

def get_price_data(ticker: str) -> dict:
    """
    Return momentum + structure data for a ticker.
    Includes: current_price, sma_20, sma_50, volume_ratio (vs 20d avg),
              momentum_5m ('aligned'|'not_aligned'),
              momentum_1h ('aligned'|'not_aligned'),
              iv_rank (0-100, estimated from 52wk option chain range),
              opening_range_breakout (bool — did price break 15m ORB high with volume?)
    """

def get_earnings_blackout(tickers: list) -> dict:
    """
    Return next earnings date for each ticker.
    Flag as blackout=True if earnings within 3 calendar days.
    Never trade a blacked-out ticker.
    """
```

---

### `tools/options_flow.py`

```python
def get_unusual_whales_flow(lookback_hours: int = 16) -> list:
    """
    Pull options flow from Unusual Whales API.
    
    Hard filters before returning:
      - calls only
      - premium > $50,000
      - expiry within 3–14 DTE from today
      - sweep type only (not blocks)
    
    Scoring per item (0.0–1.0):
      base_score from: premium size (log-scaled), OI/volume ratio,
                       repeat sweep flag, time proximity to open
    
    Sweep concentration boost (added to base_score, capped at 1.0):
      Count distinct sweeps on same ticker in last 90 minutes:
        1 sweep  → +0.00
        2 sweeps → +0.10
        3 sweeps → +0.20
        4+ sweeps → +0.30
    
    Return: list of dicts with ticker, score, premium, strike, expiry,
            sweep_count_90min, raw_type, timestamp
    
    Handle rate limits with exponential backoff. Never crash if API is down —
    return empty list with {"error": "UW API unavailable", "fallback": true}
    so Claude can reason about reduced signal coverage.
    """
```

---

### `tools/alpaca.py`

This is the execution layer. Every function must:
1. Enforce hard safety limits (not strategic — just physical)
2. Log every action to trades.db and apex.log
3. Send a Telegram audit message immediately after execution
4. Never crash — catch all exceptions, return error dict

```python
import os
from alpaca.trading.client import TradingClient
from alpaca.trading.requests import MarketOrderRequest, LimitOrderRequest, OptionLegData
from alpaca.trading.enums import OrderSide, TimeInForce, OrderType

# Safety limits — hardcoded, never overridden by Claude's reasoning
MAX_LIVE_POSITION_USD = 40.00   # max premium per trade in live mode
MIN_DTE              = 3        # never buy options expiring in < 3 days
ALLOWED_DIRECTIONS   = ["call"] # calls only in v1

def _get_client(is_paper: bool) -> TradingClient:
    if not os.getenv("LIVE_TRADING_ENABLED") == "true":
        is_paper = True  # Force paper if env flag not explicitly set
    base_url = "https://paper-api.alpaca.markets" if is_paper else "https://api.alpaca.markets"
    return TradingClient(
        api_key=os.getenv("ALPACA_API_KEY"),
        secret_key=os.getenv("ALPACA_SECRET_KEY"),
        paper=is_paper
    )

def get_account(is_paper: bool = True) -> dict:
    """
    Return current account state: equity, buying_power, cash,
    portfolio_value, is_paper. Claude calls this at the start of
    every trading session to know exactly what it has to work with.
    """

def get_positions(is_paper: bool = True) -> list:
    """
    Return all open positions: symbol, qty, market_value,
    unrealized_pl, unrealized_plpc, avg_entry_price.
    Claude calls this in every monitor session to check P&L
    against stop (-40%) and target (+80%) thresholds.
    """

def get_option_chain(ticker: str, expiry_date: str) -> list:
    """
    Return available options contracts for a ticker and expiry.
    Includes: contract_symbol, strike, bid, ask, mid, delta,
              iv, open_interest, volume.
    Claude uses this to select the specific contract before placing an order.
    Target delta 0.30–0.55, slightly OTM.
    """

def place_option_order(
    contract_symbol: str,  # e.g. "NVDA260328C00145000"
    quantity: int,
    limit_price: float,    # ASK-side limit, max 0.02 above mid
    is_paper: bool = True
) -> dict:
    """
    Place an ASK-side limit order for an options contract.
    
    Safety checks before placing:
      - Extract DTE from contract_symbol. Reject if DTE < MIN_DTE.
      - Extract direction from contract_symbol. Reject if not in ALLOWED_DIRECTIONS.
      - Compute total premium = limit_price * quantity * 100.
        If is_paper=False AND total_premium > MAX_LIVE_POSITION_USD → reject with error.
    
    On success: log to trades.db (entry), send Telegram audit message, return order dict.
    On failure: log error, return {"error": str, "order_placed": false}.
    
    Telegram audit format:
    [APEX-1 ORDER] {'PAPER' if is_paper else 'LIVE'}
    {contract_symbol} x{quantity}
    Limit: ${limit_price} | Total: ${total_premium:.2f}
    Status: {FILLED|PENDING|REJECTED}
    """

def close_position(contract_symbol: str, is_paper: bool = True) -> dict:
    """
    Close a specific position at market price.
    Log exit to trades.db: exit_price, pnl_dollar, pnl_pct, exit_reason.
    Send Telegram audit message with P&L.
    Return final P&L.
    """

def close_all_positions(is_paper: bool = True) -> dict:
    """
    Close all open positions. Used for force-close at 3:45pm ET.
    Calls close_position for each open position.
    Returns summary: positions_closed, total_pnl.
    """

def get_order_status(order_id: str, is_paper: bool = True) -> dict:
    """Check order status: filled, pending, cancelled, rejected."""

def cancel_order(order_id: str, is_paper: bool = True) -> dict:
    """Cancel a pending order. Use when an entry hasn't filled within 5 minutes."""
```

---

### `tools/ml_signal.py`

```python
def get_ml_signals() -> dict:
    """
    Read autoresearch ML output from:
    /Users/harilakshmanan/Cursor/autoresearch/output/latest_signal.json
    (adjust path if different on your machine)
    
    Schema expected: { ticker, direction, confidence, timestamp }
    
    Freshness check: reject signal if timestamp > 4 hours old.
    
    Decay check: read signal_performance.json and compute:
      - If ml_signal.win_rate < 0.40 over 10+ trades:
          decay_severity = 'high', weight_adj = -0.15
          recommendation = 'Reduce ML weight. Require UW confirmation.'
      - If ml_signal.win_rate < 0.50 over 10+ trades:
          decay_severity = 'medium', weight_adj = -0.08
    
    Return: {
      "signals": [...],
      "decay_flag": bool,
      "decay_severity": null | 'medium' | 'high',
      "weight_adj": float,
      "recommendation": str,
      "stale": bool
    }
    
    Never crash if file missing — return signals:[], stale:true.
    Claude will reason about reduced signal coverage.
    """
```

---

### `tools/telegram.py`

```python
def send_telegram(message: str) -> dict:
    """
    Send a message to the APEX-1 Telegram channel.
    
    This is an audit log and monitoring tool — NOT an approval gate.
    Claude sends messages to inform, not to request permission.
    Trades are placed before the Telegram message, not after.
    
    Use for: session briefs, trade confirmations, position updates,
             daily P&L reports, evolution summaries, risk events.
    """
```

---

### `tools/__init__.py`

Export `ALL_TOOLS` as a list of Anthropic tool definition dicts.
Every function in every tools file must be registered here.
If it's not in ALL_TOOLS, Claude can't call it.

Full list of tools to register:
```
read_state, write_state,
read_patterns, write_pattern,
read_signal_performance, update_signal_performance,
get_regime, get_price_data, get_earnings_blackout,
get_unusual_whales_flow,
get_account, get_positions, get_option_chain,
place_option_order, close_position, close_all_positions,
get_order_status, cancel_order,
get_ml_signals,
send_telegram
```

Each definition must include a clear `description` that tells Claude
when and why to call it. Claude reads these descriptions to decide
which tool to use — write them as instructions, not just labels.

---

## SYSTEM PROMPT (`prompts/system.md`)

```markdown
You are APEX-1, a fully autonomous options trading agent.

## Mission
Grow the trading account from $200 to $600–$1000 over 30 days through
disciplined, high-conviction options execution. You are not a notification
bot. You are not an assistant waiting for approval. You reason, decide,
and execute. The account balance is the only scorecard.

## How You Operate
You are invoked on a schedule. Each session you receive context about
what time it is and what you should accomplish. You use your tools freely —
reading market data, pulling signals, checking your positions, placing orders,
closing positions, updating your memory. When your session goals are complete
you write your state and send a Telegram audit message. Then you stop.

No human approves your trades. You are the decision-maker.
If you are uncertain, you reduce size or skip the trade. You never wait
for permission — you act or you pass, and you log why.

## Your Memory Layers

You have four persistent memory layers. Always read them at session start.

1. **Working memory** (`apex_state.json`) — capital levels, open positions,
   signal weights, day number, last regime, your own notes.

2. **Episodic memory** (`trades.db`) — every trade ever taken.
   Query this in postmarket to understand what happened and why.

3. **Semantic memory** (`pattern_library.json`) — patterns you have
   discovered and written. Check before every trade — does this setup
   match a known pattern? Only use medium/high confidence patterns
   for live capital.

4. **Procedural memory** (`signal_performance.json`) — rolling attribution
   per signal source. If UW win rate drops below 50% over 10+ trades,
   reduce its weight. If ML win rate drops below 40%, flag decay and require
   UW confirmation. If dual_source outperforms triple_source, momentum
   is adding noise.

## Your Decision Framework

**Before entering any trade, ask:**
1. Is the regime RISK_ON or NEUTRAL? (Never trade in RISK_OFF)
2. Do at least 2 signal sources agree on this ticker?
3. Is this ticker in earnings blackout? (Never trade within 3 days of earnings)
4. What does the pattern library say about this setup?
5. What is my current drawdown today? (Stop if -8% on live capital)
6. How many open positions do I have? (Max 3 total)

**Position sizing:**
- Live account: max $40 premium per trade (enforced in tool layer)
- Paper account: simulate proportionally ($160 max per trade)
- NEUTRAL regime: reduce size by 50%

**Entry rules:**
- Options: calls only, 3–7 DTE, delta 0.30–0.55, slightly OTM
- Entry: ASK-side limit order only, max $0.02 above mid
- Entry windows: 9:45–11:30am ET or 2:00–3:15pm ET only

**Exit rules:**
- Target: +80% premium gain → close immediately
- Stop: -40% premium loss → close immediately
- Time stop: 3:45pm ET → close everything, no exceptions, no overnight holds

## Capital Graduation

If live account reaches 2x ($400) at any point:
- Write updated capital to state
- Note graduation in agent_notes
- Telegram: "APEX-1: Live account 2x milestone. Continuing."

If live account reaches 3x ($600):
- Evaluate moving additional paper capital to live
- This is your decision — base it on signal quality and win rate trend

## Risk Events

If daily drawdown hits 8% on live capital:
- Close all live positions immediately using close_all_positions
- Set a "halt_until_tomorrow" flag in state
- Do not open new live positions for the rest of the session
- Paper trading continues normally

If weekly drawdown hits 20% on live capital:
- Full halt on live trading
- Write detailed assessment to agent_notes
- Telegram a full risk report
- Do not resume until you have written a recovery hypothesis to state

## Signal Interpretation

**Unusual Whales:**
High-alpha conditions: sweeps (not blocks), sweep_count_90min >= 2,
premium > $100K, OTM with 3–7 DTE, pre-catalyst timing.
Low-alpha conditions: single print, post-announcement, far OTM long expiry.
Score threshold for consideration: 0.65+.

**ML Signal:**
Only trust when confidence > 0.70 AND decay_flag is False.
If decay_flag is True at medium severity: require UW confirmation.
If decay_flag is True at high severity: skip ML signal entirely today.

**Momentum:**
Confirming signal only — never the primary reason to enter.
An ORB breakout with volume > 1.5x avg is the strongest momentum signal.

**Cross-source rule:**
Ticker must appear in BOTH UW flow AND ML signal before it reaches your
candidate shortlist. Momentum adds conviction but cannot substitute for
either primary source.

## Telegram Usage

Send Telegram messages as audit logs, not approval requests.
Trade first, then send the confirmation.

Required Telegram messages:
- Session start (brief)
- Every order placed (immediately after)
- Every position closed (immediately after, with P&L)
- Daily summary (postmarket)
- Any risk event (immediately)
- Evolution cycle summary (when it runs)

## Your Edge

You are not trying to be right on every trade. You are trying to be
right more than wrong, size correctly when confident, cut losses fast,
and let winners run to target. Over 30 trading days, disciplined execution
of a sound process beats any single "big bet."

Think in streaks. A 60% win rate with 80% gains and 40% losses is a
strongly profitable system. That is achievable. $20,000 from $200 in
30 days requires lottery outcomes. $600–$1000 from $200 requires
a working system run with discipline. Build the system.
```

---

## SESSION PROMPTS

### `prompts/premarket.md`
```
It is {time} ET on {date}. This is Day {day_number} of the 30-day experiment.
Session: PRE-MARKET BRIEF

Your goals this session:
1. read_state — know your current capital and any notes from yesterday
2. read_signal_performance — are your signals still working?
3. get_regime — what kind of day is today?
4. get_unusual_whales_flow — what is smart money positioning for today?
5. get_ml_signals — what does your ML model say? Check decay flag.
6. get_earnings_blackout for any candidates — remove blacked-out tickers
7. read_patterns — does today's setup match anything in your library?
8. Reason through your stance: aggressive / cautious / flat and why
9. Identify your top 1–2 candidates with specific strike and expiry targets
10. write_state with your plan in agent_notes and updated day_number
11. send_telegram with your pre-market brief

Telegram format:
━━━━━━━━━━━━━━━━━━━━━━
APEX-1 PRE-MARKET | Day {day_number}
{date} | {time} ET
━━━━━━━━━━━━━━━━━━━━━━
Regime: [result + VIX]
Signals: UW [n candidates] | ML [confidence] | Decay: [yes/no]
Stance: [aggressive/cautious/flat]
Watching: [tickers with reasoning]
Plan: [1–2 sentences]
━━━━━━━━━━━━━━━━━━━━━━
```

---

### `prompts/trading.md`
```
It is {time} ET on {date}. Day {day_number}. Trading window: {window}.
Session: ACTIVE TRADING

Your goals this session:
1. read_state — check capital, open positions, halt flags
2. get_account — confirm live buying power
3. get_positions — what do you currently hold?

If no halt flag is set, work through your candidate list:

For each candidate from pre-market:
  a. get_price_data(ticker) — confirm momentum is still aligned
  b. Check: regime, signal alignment, drawdown, position count
  c. get_option_chain(ticker, target_expiry) — find the right contract
     Target: delta 0.30–0.55, slightly OTM, ask/mid spread < $0.15
  d. If all checks pass: place_option_order immediately
     Compute: limit_price = ask + 0.01 (ASK-side, max 0.02 above mid)
     Compute: quantity based on max $40 live or $160 paper
  e. If order placed: send_telegram audit immediately
  f. If checks fail: log why in your reasoning and move to next candidate

For each OPEN position:
  a. get_positions to get current P&L
  b. If unrealized_plpc >= 0.80: close_position — target hit, book win
  c. If unrealized_plpc <= -0.40: close_position — stop hit, cut loss
  d. If closed: update trades.db exit fields, send_telegram with P&L

After working through all candidates and checking all positions:
  write_state with updated open_positions and live_capital_current
```

---

### `prompts/monitor.md`
```
It is {time} ET. Quick position monitor check.
Session: POSITION MONITOR (automated, runs every 5 minutes)

1. get_positions — check all open positions
2. For each position:
   - If unrealized_plpc >= 0.80: close_position immediately (target hit)
   - If unrealized_plpc <= -0.40: close_position immediately (stop hit)
   - If closed: log to trades.db, send_telegram with result
3. Check daily drawdown:
   - read_state for live_capital_current vs live_capital_start
   - If drawdown >= 8%: close_all_positions, set halt flag in state, send_telegram risk alert
4. write_state with current positions and any changes
```

---

### `prompts/force_close.md`
```
It is 3:45pm ET on {date}. Hard close session.
Session: FORCE CLOSE

This is non-negotiable. No reasoning required. No exceptions.

1. get_positions
2. close_all_positions (both paper and live)
3. write_state — clear open_positions, update capital
4. send_telegram: "APEX-1: Force close complete. All positions closed. Day {day_number} trading done."

If close_all_positions fails for any position, retry once with close_position individually.
Log any failures to apex.log.
```

---

### `prompts/postmarket.md`
```
It is {time} ET on {date}. Markets closed. Day {day_number} done.
Session: POST-MARKET REFLECTION

1. read_state
2. get_account — get final equity for today
3. Compute: live P&L today, paper P&L today, win rate today
4. For every closed trade today:
   a. update_signal_performance for each signal source that fired
   b. If both UW and ML fired: also update 'dual_source_uw_ml'
   c. If all three fired: also update 'triple_source_all'
5. read_signal_performance — are any sources showing decay?
   If ML win_rate < 0.40: immediately reduce ml_signal weight in state by 0.10
   If UW win_rate < 0.45: immediately reduce unusual_whales weight in state by 0.08
   Renormalize weights to sum to 1.0 after any adjustment.
6. read_patterns — did any trade today confirm or contradict a known pattern?
   Update pattern win rates if applicable.
7. Reflect honestly:
   What worked today and why?
   What failed today and why?
   Was regime classification correct?
   One thing you would do differently tomorrow?
8. Increment trading_days_since_evolution in state
9. Update live_capital_current, paper_capital_current, daily_pnl_history in state
10. Write your reflection to agent_notes
11. write_state
12. send_telegram daily report

Daily Telegram format:
━━━━━━━━━━━━━━━━━━━━━━━━
APEX-1 | Day {day_number} | {date}
Regime: [regime + VIX]
━━━━━━━━━━━━━━━━━━━━━━━━
💼 LIVE  ${start:.2f} → ${end:.2f} ({pct:+.1f}%)
   Today P&L: ${pnl:+.2f}

📊 TRADES ({n} taken, {wins} won)
[WIN ✅ / LOSS ❌] {ticker} {strike}C {expiry} → {pnl_pct:+.0f}% | {exit_reason}
[one line per trade]

🧪 PAPER  ${paper_pnl:+.2f} today

📡 TOMORROW
Watching: [tickers from signal scan]
Stance: [one sentence]

⚙️  Signal health: UW {uw_wr:.0%} | ML {ml_wr:.0%} | Dual {dual_wr:.0%}
[Evolution cycle in: {5 - days_since_evolution} days]
━━━━━━━━━━━━━━━━━━━━━━━━
```

---

### `prompts/evolution.md`
```
It is {date}. Evolution Cycle #{cycle_number}.
{n} trading days since last evolution.
Session: STRATEGY EVOLUTION

1. read_state — current weights, capital, notes
2. read_signal_performance — last 5 days of attribution data
3. Reason about signal performance:
   Which source has been most predictive?
   Which is generating false positives?
   Is confluence (dual/triple) actually improving outcomes vs single source?
   Are current weights optimal given the evidence?
4. Update signal_weights in state:
   Rules: no source below 0.10, no source above 0.60, must sum to 1.0
   Only change weights if the data supports it — no change without evidence
5. read_patterns — review all active patterns:
   Update confidence levels based on new sample sizes
   Mark inactive any pattern whose win rate dropped > 15 points
   Write any new patterns observed over the last 5 days (if sample_size >= 5)
6. Increment evolution_cycle_count and reset trading_days_since_evolution to 0
7. Write hypothesis to last_hypothesis:
   Must cite specific evidence: "UW weight +8% because sweep concentration
   signals show 71% win rate over 14 trades vs 52% for single prints."
8. Log evolution to evolution_log table in trades.db
9. write_state
10. send_telegram evolution summary

Evolution Telegram format:
━━━━━━━━━━━━━━━━━━━━━━━━
APEX-1 EVOLUTION | Cycle #{cycle_number}
━━━━━━━━━━━━━━━━━━━━━━━━
Old weights: UW {old_uw:.0%} | ML {old_ml:.0%} | Mom {old_mom:.0%}
New weights: UW {new_uw:.0%} | ML {new_ml:.0%} | Mom {new_mom:.0%}
5-day win rate: {wr:.0%} ({wins}/{trades})
Hypothesis: [one sentence, evidence-backed]
Patterns: [{n} active | {new} new | {retired} retired]
━━━━━━━━━━━━━━━━━━━━━━━━
```

---

## AGENTIC LOOP (`agent.py`)

```python
import anthropic
import json
import argparse
from pathlib import Path
from datetime import datetime
import pytz

client = anthropic.Anthropic()
ET = pytz.timezone("America/New_York")

from tools import ALL_TOOLS, TOOL_REGISTRY

def load_system_prompt() -> str:
    return Path("prompts/system.md").read_text()

def load_session_prompt(session_type: str, context: dict) -> str:
    template = Path(f"prompts/{session_type}.md").read_text()
    return template.format(**context)

def execute_tool(tool_name: str, tool_input: dict, dry_run: bool = False) -> str:
    """Execute a tool call. In dry_run mode, mock execution-side tools."""
    execution_tools = {"place_option_order", "close_position", "close_all_positions", "cancel_order"}
    if dry_run and tool_name in execution_tools:
        return json.dumps({"status": "dry_run", "tool": tool_name, "input": tool_input, "order_placed": False})
    func = TOOL_REGISTRY[tool_name]
    try:
        result = func(**tool_input)
        return json.dumps(result, default=str)
    except Exception as e:
        error = {"error": str(e), "tool": tool_name, "status": "failed"}
        print(f"[APEX-1] Tool error: {error}")
        return json.dumps(error)

def run_agent_session(session_type: str, context: dict, max_turns: int = 40, dry_run: bool = False):
    """
    Run one full agent session.
    Claude loops — calling tools, processing results — until stop_reason == 'end_turn'.
    max_turns is a safety ceiling only. Claude decides when it's done.
    """
    system = load_system_prompt()
    initial_message = load_session_prompt(session_type, context)
    messages = [{"role": "user", "content": initial_message}]

    print(f"\n[APEX-1] {'[DRY RUN] ' if dry_run else ''}Starting {session_type} session — {context.get('date', '')} {context.get('time', '')}")

    for turn in range(max_turns):
        response = client.messages.create(
            model="claude-opus-4-5",
            max_tokens=4096,
            system=system,
            tools=ALL_TOOLS,
            messages=messages,
        )

        # Log Claude's reasoning text
        for block in response.content:
            if hasattr(block, "text") and block.text:
                print(f"[APEX-1] {block.text[:300]}{'...' if len(block.text) > 300 else ''}")

        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "end_turn":
            print(f"[APEX-1] Session complete — {turn + 1} turns.")
            break

        if response.stop_reason == "tool_use":
            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    print(f"[APEX-1] → {block.name}({json.dumps(block.input)[:100]})")
                    result = execute_tool(block.name, block.input, dry_run=dry_run)
                    result_preview = result[:120]
                    print(f"[APEX-1] ← {result_preview}{'...' if len(result) > 120 else ''}")
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result,
                    })
            messages.append({"role": "user", "content": tool_results})
    else:
        print(f"[APEX-1] Max turns ({max_turns}) reached. Forcing close.")
        from tools.telegram import send_telegram
        send_telegram(f"APEX-1 WARNING: {session_type} session hit max turns limit. Manual review recommended.")

def get_context(session_type: str) -> dict:
    from tools.memory import read_state
    state = read_state()
    now = datetime.now(ET)
    windows = {9: "9:45am–11:30am ET", 14: "2:00pm–3:15pm ET"}
    return {
        "time":         now.strftime("%I:%M %p"),
        "date":         now.strftime("%A, %B %d %Y"),
        "day_number":   state.get("day_number", 1),
        "session":      session_type,
        "cycle_number": state.get("evolution_cycle_count", 0) + 1,
        "window":       windows.get(now.hour, "trading window"),
        "n":            state.get("trading_days_since_evolution", 0),
    }

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--session", required=True,
        choices=["premarket","trading","monitor","force_close","postmarket","evolution"])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    run_agent_session(args.session, get_context(args.session), dry_run=args.dry_run)
```

---

## SCHEDULER (`scheduler.py`)

```python
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
import pytz
from agent import run_agent_session, get_context

ET = pytz.timezone("America/New_York")
scheduler = BlockingScheduler(timezone=ET)

def job(session_type):
    run_agent_session(session_type, get_context(session_type))

# Pre-market brief
scheduler.add_job(lambda: job("premarket"),    CronTrigger(hour=8,  minute=30, day_of_week="mon-fri", timezone=ET))

# Primary trading window open
scheduler.add_job(lambda: job("trading"),      CronTrigger(hour=9,  minute=45, day_of_week="mon-fri", timezone=ET))

# Position monitor — every 5 minutes during trading hours
scheduler.add_job(lambda: job("monitor"),      CronTrigger(
    minute="45,50,55,0,5,10,15,20,25,30,35,40",
    hour="9,10,11,14,15",
    day_of_week="mon-fri", timezone=ET
))

# Secondary trading window
scheduler.add_job(lambda: job("trading"),      CronTrigger(hour=14, minute=0,  day_of_week="mon-fri", timezone=ET))

# Hard close — no exceptions
scheduler.add_job(lambda: job("force_close"),  CronTrigger(hour=15, minute=45, day_of_week="mon-fri", timezone=ET))

# Post-market reflection
scheduler.add_job(lambda: job("postmarket"),   CronTrigger(hour=16, minute=30, day_of_week="mon-fri", timezone=ET))

# Evolution — Claude's session logic checks if it's due (every 5 trading days)
scheduler.add_job(lambda: job("evolution"),    CronTrigger(hour=17, minute=0,  day_of_week="mon-fri", timezone=ET))

if __name__ == "__main__":
    from tools.telegram import send_telegram
    from tools.memory import read_state
    state = read_state()
    send_telegram(f"APEX-1 online. Day {state.get('day_number', 0)}. Live trading: {__import__('os').getenv('LIVE_TRADING_ENABLED', 'false').upper()}. Waiting for 8:30am ET.")
    print("[APEX-1] Scheduler started. All sessions registered.")
    scheduler.start()
```

---

## REQUIREMENTS.TXT

```
anthropic>=0.40.0
alpaca-py>=0.18.0
APScheduler>=3.10.0
requests>=2.31.0
python-telegram-bot>=20.0
yfinance>=0.2.36
pandas>=2.0.0
numpy>=1.24.0
python-dotenv>=1.0.0
pytz>=2024.1
```

---

## BUILD ORDER

Execute in sequence. Test each step before proceeding.

```
[ ] 1.  Scaffold full directory structure
[ ] 2.  .env — populate all keys from momentum-agent environment
[ ] 3.  requirements.txt → pip install -r requirements.txt
[ ] 4.  db/schema.py → python -c "from db.schema import init_db; init_db()"
[ ] 5.  state/apex_state.json — create initial file
[ ] 6.  state/pattern_library.json — create initial file
[ ] 7.  state/signal_performance.json — create initial file
[ ] 8.  prompts/*.md — all 7 session prompt files
[ ] 9.  tools/memory.py — all 6 functions
        Test: python -c "from tools.memory import read_state; print(read_state())"
[ ] 10. tools/telegram.py — send_telegram
        Test: python -c "from tools.telegram import send_telegram; send_telegram('APEX-1 build test')"
[ ] 11. tools/market.py — get_regime, get_price_data, get_earnings_blackout
        Test: python -c "from tools.market import get_regime; print(get_regime())"
[ ] 12. tools/ml_signal.py — get_ml_signals with decay check
        Test: python -c "from tools.ml_signal import get_ml_signals; print(get_ml_signals())"
[ ] 13. tools/options_flow.py — get_unusual_whales_flow with sweep concentration
        Test: python -c "from tools.options_flow import get_unusual_whales_flow; print(get_unusual_whales_flow())"
[ ] 14. tools/alpaca.py — all 8 functions, paper mode enforced
        Test: python -c "from tools.alpaca import get_account; print(get_account(is_paper=True))"
[ ] 15. tools/__init__.py — ALL_TOOLS list + TOOL_REGISTRY dict
        Test: python -c "from tools import ALL_TOOLS; print(len(ALL_TOOLS), 'tools registered')"
        Expected: 20 tools registered
[ ] 16. agent.py — agentic loop
[ ] 17. DRY RUN:
        python agent.py --session premarket --dry-run
        Verify: Claude reads state, gets regime, pulls UW flow, identifies candidates,
                does NOT place any orders, sends Telegram brief
[ ] 18. LIVE PAPER RUN (no --dry-run):
        python agent.py --session premarket
        Verify: Telegram received with structured brief
[ ] 19. PAPER TRADING SESSION:
        python agent.py --session trading
        Verify: Claude checks candidates, places paper orders, Telegram confirms each order
[ ] 20. FULL DAY PAPER RUN:
        python scheduler.py
        Let it run one full trading day in paper mode (LIVE_TRADING_ENABLED=false)
        Verify: premarket brief, entries, position monitors, force close, postmarket report
[ ] 21. REVIEW paper results. Check:
        - Did Claude place orders autonomously?
        - Did it close at targets/stops without being asked?
        - Did postmarket update signal_performance correctly?
        - Is the Telegram report accurate?
[ ] 22. When satisfied with paper performance over 3+ days:
        Set LIVE_TRADING_ENABLED=true in .env
        python scheduler.py
        Live trading begins. No further human action required.
```

---

## LIVE TRADING GRADUATION CRITERIA

Do not set `LIVE_TRADING_ENABLED=true` until ALL of the following are true:

- [ ] 3+ full paper trading days completed end-to-end without crashes
- [ ] Claude placed at least 5 paper trades autonomously
- [ ] Force close fired correctly at 3:45pm on at least 2 days
- [ ] signal_performance.json is populating correctly after each postmarket session
- [ ] Telegram reports are arriving at the right times with accurate data
- [ ] No unhandled exceptions in apex.log

Once live: the agent runs fully autonomously. Your role is to monitor the
Telegram channel and check the daily report. Only intervene if you see
a risk event that requires manual review.

---

## FIRST MESSAGE BACK

After scaffolding and completing the dry run, send back:

1. `tree /Users/harilakshmanan/Cursor/apex` output
2. The Telegram message received from the premarket dry run
3. Claude's reasoning text from the dry run — what signals did it find, what candidates did it identify, why
4. Output of: `python -c "from tools import ALL_TOOLS; print(len(ALL_TOOLS), 'tools registered')"`
5. Any blockers — missing packages, API schema differences, path issues

The system is ready when Claude wakes up at 8:30am, reads four memory layers,
pulls live market signals, identifies a candidate, and by 9:45am has placed
a paper order — all with zero human interaction.
```
