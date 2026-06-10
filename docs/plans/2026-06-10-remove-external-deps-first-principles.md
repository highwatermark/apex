# APEX-1 Rearchitecture Plan — Remove External Signal Vendors, Rebuild From First Principles

**Date:** 2026-06-10
**Status:** PROPOSED — awaiting approval before any code changes
**Author:** Architecture review
**Scope:** Remove Unusual Whales and yfinance. Move the entire data backbone onto Alpaca. Replace the vendor flow signal with an owned, backtestable GEX + momentum signal. Re-found the system around the requirements of *compounding*.

---

## 1. Why we are doing this

Two problems, one structural and one philosophical.

**Structural:** Unusual Whales flow is a lagging, reactive signal — it reports trades that already printed, and the curated-alert product adds processing delay on top. For an agent that wakes on a 5-minute cadence, paying for a low-latency reactive feed buys nothing it can act on. yfinance is an unauthenticated scraping dependency that is the *sole* source for regime classification and earnings — a single point of failure with no fallback.

**Philosophical:** The current system has taken **zero trades** across 8 evolution cycles. Its evolution loop has been "optimizing weights" over an empty dataset, and the capital state has silently desynced from reality (state shows ~$130k while the mission targets a $200→$1k compounding run). You cannot compound an edge you have never measured. The fix is not a better vendor — it is a signal we **own as code**, can backtest, and can prove before risking capital, plus sizing that actually compounds.

---

## 2. First principles for a compounding system

Every design decision below traces back to one of these.

1. **Survival is the first multiplier.** Compounding is destroyed by a single ruin event. Hard, code-level risk caps that the LLM cannot override stay and get stronger. A −100% is unrecoverable; we optimize to never reach it before we optimize returns.
2. **No edge ships unmeasured.** The system must generate real (paper) trades and demonstrate positive expectancy over a minimum sample *before* any scaling or live capital. Evolution is gated on having data.
3. **Own the signal.** Replace the black-box vendor score with a transparent, falsifiable computation (GEX + momentum) we can backtest and reason about. The evolution loop can only improve a signal it can see inside.
4. **Size to compound, not flat.** Fixed `$40` per trade is flat betting — it never compounds. Position size must scale as a fraction of current equity (fractional-Kelly-style), under hard ceilings.
5. **Positive expectancy with margin.** `E = p·avg_win − (1−p)·avg_loss` must be positive with a buffer for costs/slippage, validated empirically — not assumed from a research Sharpe we can't reproduce.
6. **Minimize fixed cost drag.** On a small account, a $300–720/mo data vendor is one of your largest positions. Data stays cheap (Alpaca only); the signal logic is free and ours.
7. **Self-consistency over breadth.** Volatility regime, IV, gamma, and price all derived from one coherent data source (Alpaca) rather than stitched across vendors that disagree.

---

## 3. Target architecture

```
Scheduler → wakes → Agent Loop → Tools
                                   │
   ┌───────────────────────────────┼───────────────────────────────┐
   │                               │                               │
 Anthropic API              Alpaca (broker + data)            Local compute
 (reasoning brain)          - execution                       - Black-Scholes greeks (scipy)
                            - stock bars (SMA/vol/ORB)         - GEX aggregation
                            - option contracts (OI)            - IV solve from mid
                            - option quotes (mid price)        - regime from VIXY / SPY ATM-IV
```

External dependencies after this change: **Anthropic** (brain) and **Alpaca** (broker + all market data). Telegram is retained as audit-only per the scope decision. Removed: **Unusual Whales**, **yfinance**.

---

## 4. The new signal — GEX + momentum, computed from Alpaca

### 4.1 What we compute and why

The signal has two layers, deliberately: a slow structural *map* and a fast *trigger*.

**Structural layer — dealer gamma map (the "leading" part).**
For each strike in the near-dated chain we compute gamma ourselves (Black-Scholes, same scipy path already used for delta), weight it by open interest, and sign it by a dealer-position assumption (baseline: dealers short calls / long puts customers hold — configurable). Aggregating across strikes yields:
- **Net GEX** → regime: positive = dealers suppress vol (price pins / mean-reverts); negative = dealers amplify vol (price trends / breaks).
- **Zero-gamma flip level** → the price where regime changes.
- **Call wall / put wall** → strikes of peak positive/negative gamma, which act as magnets/barriers.

This is a snapshot read at session start (9:45, 2:00). It tells us *where mechanical pressure sits before price moves* — the property UW flow never had.

**Trigger layer — momentum confirmation (already mostly built).**
`market.py` already derives ORB, `volume_ratio`, and `momentum_5m/1h`. The entry trigger becomes: price reclaiming/breaking a gamma level **in the direction the regime favors**, confirmed by volume > 1.5× and aligned momentum. Calls only (unchanged), into negative-gamma breakouts above the flip, or positive-gamma bounces toward the call wall.

### 4.2 Inputs and how each is sourced (all Alpaca + local)

| Input | Source | Method |
|---|---|---|
| Underlying price | Alpaca stock snapshot | direct |
| Per-strike open interest | Alpaca `GetOptionContractsRequest` | `contract.open_interest` (already read in existing code) |
| Option mid price | Alpaca option chain `latestQuote` | (bid+ask)/2 |
| Implied volatility | local | invert Black-Scholes from mid (fallback: flat IV estimate) |
| Gamma per strike | local | Black-Scholes (scipy, existing `_estimate_delta` path extended to gamma) |
| Vol regime (VIX replacement) | Alpaca | VIXY level + SPY ATM-IV; classify RISK_ON/NEUTRAL/RISK_OFF |
| SMAs / volume / ORB | Alpaca stock bars | replaces yfinance in `market.py` |
| Earnings blackout | universe design (see 4.3) + Alpaca corporate actions | see below |

### 4.3 Universe — a deliberate inversion

The current scorer **hard-excludes SPY, QQQ, NVDA, and all ETFs/indices** — i.e. exactly the deep, liquid, high-gamma names a GEX strategy wants. The new design **flips this**: the primary universe is liquid index ETFs (SPY, QQQ, IWM) where gamma is meaningful, spreads are tight, and **there are no earnings at all** — which neatly removes the yfinance earnings dependency for the core book. Single-name underlyings become an optional, later phase with earnings handled via Alpaca corporate-action announcements (fail-closed).

### 4.4 Compounding-aware position sizing (new)

Replace the flat `$40` cap with **fixed-fractional sizing**: risk a small fixed fraction `f` of *current* equity per trade (start `f = 0.01`, ceiling enforced in code), so size grows as equity grows and shrinks in drawdown — the mechanical heart of compounding. Hard absolute ceilings remain on top as a non-overridable backstop. The `−40%` stop defines dollar risk per contract, so `contracts = (f × equity) / (stop_distance × 100)`, floored at 0, capped by the existing premium/position-count limits.

---

## 5. Migration map (file by file)

**Delete**
- `tools/options_flow.py` (UW flow)
- `tools/signal_scorer.py` (UW scorer)
- `tests/test_options_flow.py`, `tests/test_signal_scorer.py`

**New**
- `tools/gex.py` — chain pull (OI + quotes), local greeks, GEX aggregation, levels.
- `tools/signal.py` — combines GEX map + momentum into `state/signals.json`; replaces the scorer's output contract so the agent's read path barely changes.
- `tests/test_gex.py`, `tests/test_signal.py`, `tests/test_sizing.py`.

**Rewrite**
- `tools/market.py` — drop yfinance; `get_regime` (VIXY + SPY ATM-IV), `get_price_data` (Alpaca bars), `_estimate_iv_rank` (Alpaca chain IV), `get_earnings_blackout` (Alpaca corporate actions / ETF-exempt).
- `tools/ml_signal.py` → folded into `tools/signal.py` (keep the freshness + decay-gating logic, repoint to the new file).

**Edit**
- `tools/alpaca.py` — remove yfinance fallback + price lookups in `get_option_chain`; add a gamma helper alongside `_estimate_delta`; add fractional sizing helper feeding `place_option_order`.
- `tools/__init__.py` — deregister UW/scorer tools, register `gex`/`signal` tools.
- `config.py` — remove `UNUSUAL_WHALES_API_KEY`; add `RISK_FRACTION`, universe list, dealer-sign assumption, sizing ceilings.
- `.env` — remove the UW key line.
- `scheduler.py` — replace `generate_signals_job` (UW) with the GEX signal job at 8:15.
- `requirements.txt` — remove `yfinance` (keep `scipy`).
- Prompts — `system.md` (signal interpretation section), `trading.md` (Signal Gate: gamma-level break + regime instead of `sweep_count_90min`), `premarket.md`, `evolution.md` (gate evolution on ≥ N real trades).
- `CLAUDE.md` — update tool-module descriptions and the ML/UW sections.

**State hygiene (one-time)**
- Reset `apex_state.json` capital fields to the real Alpaca paper-account values (fix the $130k/$200 desync); reset `evolution_cycle_count`/notes so evolution restarts from a clean, data-gated baseline.
- Replace `state/ml_signals.json` with `state/signals.json`; clear the two orphaned rows in `db/trades.db`.

---

## 6. Known risks / open items (resolve in Phase 0)

1. **OI on the contracts endpoint is load-bearing.** The market-data snapshot did *not* return OI; the contracts endpoint should. Phase 0 spike must confirm `open_interest` is populated for SPY/QQQ near-dated strikes before committing to OI-weighted GEX. **Fallback if not:** volume-weighted gamma (intraday, arguably more responsive) instead of OI-weighted.
2. **Data subscription tier.** Free Alpaca data is IEX/15-min-delayed (stocks) and indicative (options). Real-time decisions at 9:45/2:00 may need Alpaca's paid data add-on (~$99/mo) for SIP + OPRA — still far cheaper than any signal vendor, and the only likely cost. Decide before live.
3. **Dealer-sign assumption** is the modeling judgment call (who's long/short gamma). Start with the standard retail-long-calls convention, expose it as a config constant, and validate the regime calls against realized intraday behavior in paper.
4. **IV solve stability** — inverting Black-Scholes from wide/stale quotes can be noisy. Guard with sane IV bounds and fall back to a flat IV estimate; never let a bad solve size a trade.

---

## 7. Execution plan for tomorrow (sequenced, paper-first)

Ordered so the system is never left in a broken, trade-capable state.

**Phase 0 — De-risk (≈30 min).** Spike-test the Alpaca contracts endpoint for populated OI on SPY/QQQ; confirm VIXY + SPY ATM-IV give a sane regime; confirm gamma math against a known contract. Decide OI-weighted vs volume-weighted GEX. *Gate: do not proceed until OI source is settled.*

**Phase 1 — Build the signal in isolation.** Write `tools/gex.py` + `tools/signal.py` with unit tests, runnable standalone (`python -m tools.signal`). No agent wiring yet. *Gate: tests green, signal produces sane levels on live SPY/QQQ.*

**Phase 2 — Swap the data backbone.** Rewrite `market.py` onto Alpaca, remove yfinance from `alpaca.py`, update `requirements.txt`. *Gate: regime/price/IV tools return sane values with no yfinance import anywhere.*

**Phase 3 — Remove UW + rewire.** Delete UW modules, update `tools/__init__.py`, `config.py`, `.env`, `scheduler.py`. *Gate: `pytest` green, `grep -ri "unusual\|yfinance"` returns nothing in `tools/` and `config`.*

**Phase 4 — Sizing + prompts.** Add fractional sizing to `place_option_order`; rewrite Signal Gate and system prompt for the new signal; gate evolution on ≥ N trades. *Gate: dry-run a full `trading` session, inspect the decision trace.*

**Phase 5 — State hygiene + docs.** Reset capital state, fix the journal, finalize `CHANGELOG.md` + `CLAUDE.md`.

**Phase 6 — Paper validation gate (multi-day, before any live).** Run paper-only until a minimum sample (target **≥ 20–30 trades**) with **positive measured expectancy** and the risk caps demonstrably firing. Only then revisit `LIVE_TRADING_ENABLED`. This is the rule that was missing: *no scaling on an unproven edge.*

---

## 8. What stays exactly as-is (do not touch)

The hard safety layer is the strongest part of the current system and is **out of scope for changes** except the additions noted: forced-paper gating in `_get_client`, the in-tool position-count and drawdown checks, MIN_DTE, calls-only, force-close at 3:45, and the fail-closed error handling. Fractional sizing is layered *under* these ceilings, never over them.
