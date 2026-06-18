# Changelog

All notable changes to APEX-1 are documented here.
Format based on [Keep a Changelog](https://keepachangelog.com/). Dates are ET.

## [0.3.0] — Real-money readiness 2026-06-10

Tightened the two data paths that matter most before live trading. Confirmed from
Alpaca's docs that the **$99 Algo Trader Plus (retail Trading API)** already
includes real-time OPRA options + full SIP stocks — the "$1,000/mo options" figure
is the Broker API (partner) tier and does not apply. 58 tests pass.

### Changed
- **Regime gauge tenor-matched to VIX.** `tools/market.py` now computes the SPY
  ATM implied-vol gauge at a **~30-day** expiry (`_spy_vol_gauge`, was ~7-day),
  the dominant calibration gap versus VIX. Regime thresholds moved to `config.py`
  (`REGIME_TARGET_DTE`, `REGIME_VOL_RISKOFF=26`, `REGIME_VOL_NEUTRAL=17`) and are
  tunable from paper data. VIXY remains context-only, never thresholded.
- **Real-time option pricing.** `get_option_chain` now band-filters to the tradable
  strikes around spot and prices them with **real-time OPRA quotes**
  (`_fetch_option_quotes` via `OptionHistoricalDataClient`), falling back to the EOD
  close (flagged `source: alpaca_close`) only when a live quote is missing. IV/delta
  are still solved locally from the resulting mid.

### Decided
- **No yfinance for VIX.** Evaluated reintroducing free yfinance VIX; rejected
  because an intermittently-failing scrape must not gate trade decisions. The system
  stays Alpaca-only; whether a more VIX-faithful gauge (variance-strip mini-VIX)
  adds value will be judged from paper performance.

### Added
- Regime threshold tests in `tests/test_market.py` (RISK_ON/NEUTRAL/RISK_OFF +
  vol-unavailable fallback).

---

## [0.2.0] — Vendor removal and GEX rebuild 2026-06-10

Removed all external signal vendors and rebuilt the signal from first principles
(see `docs/plans/2026-06-10-remove-external-deps-first-principles.md`). Phase 0
spike confirmed Alpaca populates per-strike open interest on the contracts
endpoint, so the GEX map uses OI-weighted gamma. All 54 tests pass; the full
source tree byte-compiles and the tool registry is in parity.

This migration landed in commit `d05363d` on **2026-06-10 at 14:45:49 UTC**
(**7:45:49 AM PDT**). It replaced the March 2026 Unusual Whales/yfinance signal
stack with an Alpaca-only GEX + momentum stack.

### Removed
- **Unusual Whales** — deleted `tools/options_flow.py`, `tools/signal_scorer.py`,
  their tests, `state/ml_signals.json`, and `UNUSUAL_WHALES_API_KEY` from
  `.env`/`config.py`. Flow alerts are lagging/reactive and useless to a
  5-minute-cadence agent; also removes a recurring vendor cost.
- **yfinance** — removed from `requirements.txt` and all imports. The market-data
  backbone now runs entirely on Alpaca.
- **ML reader** — deleted `tools/ml_signal.py` (folded into `tools/signal.py`).
- **Dead DB columns** — dropped `uw_score`, `uw_sweep_concentration`,
  `ml_confidence`, `ml_decay_flag` from the `trades` schema.

### Added
- **`tools/blackscholes.py`** — shared delta/gamma + bisection IV solver (scipy).
- **`tools/gex.py`** — dealer-gamma map: net GEX, zero-gamma flip, call/put walls,
  computed from Alpaca OI with locally-computed gamma.
- **`tools/signal.py`** — GEX + momentum signal engine (`generate_signals`,
  `get_signals`) writing `state/signals.json`; replaces the scorer + ML reader.
- **`suggest_position_size`** — compounding-aware fixed-fractional sizing (1% of
  equity) under the hard premium ceilings.
- New generic DB columns: `signal_confidence`, `gex_net`, `gamma_regime`.
- Tests: `test_blackscholes.py`, `test_gex.py`, `test_signal.py`, `test_sizing.py`.

### Changed
- **`tools/market.py`** — regime now from SPY ATM implied vol (VIX replacement,
  since Alpaca has no VIX) + SPY SMAs; momentum/ORB from Alpaca bars; earnings
  blackout = ETFs exempt, single names fail-closed.
- **`tools/alpaca.py`** — option chain built from the contracts endpoint with
  locally-computed IV/delta; added `get_spot_price`; new generic signal metadata
  on `place_option_order` and the trade journal.
- **Universe inverted** to liquid index ETFs (SPY/QQQ/IWM), previously
  hard-excluded — meaningful gamma, tight spreads, no earnings.
- **Signal weights** are now `{gex, momentum}`; attribution sources are
  `gex_breakout`, `gex_drift`, `momentum`, `combined`.
- **Prompts** rewritten: Signal Gate is GEX-based, sizing uses
  `suggest_position_size`, evolution gated on ≥ 20 trades, mission reframed around
  compounding + a paper validation gate.
- **State reset** — capital figures synced to the real paper account ($128,892),
  fixing the prior desync; evolution counter and notes reset to a clean baseline.

### Unchanged (explicitly out of scope)
- Hard safety layer: forced-paper gating, in-tool position-count and drawdown
  checks, MIN_DTE, calls-only, 3:45pm force-close, fail-closed error handling.
- Anthropic API (reasoning) and Alpaca (broker/execution) remain. Telegram retained
  as audit-only.

### Follow-ups / known caveats
- The $160 paper premium ceiling currently binds fractional sizing by design;
  raise it deliberately only after the validation gate.
- Real-time decisions may need Alpaca's paid data add-on (~$99/mo) for SIP/OPRA;
  the free feed is delayed/indicative.
- Open-interest is T+1 (prior close) — acceptable for a session-open structural
  read. A volume-weighted gamma variant remains the fallback if intraday is needed.
- Real-time decisions may require Alpaca's paid data add-on (~$99/mo) for SIP/OPRA.
- No direct VIX from Alpaca — using VIXY + SPY ATM-IV as the regime proxy.

---

## [0.1.0] — Pre-change baseline (as of 2026-06-09)

The system as reviewed before this rearchitecture.

### State at baseline
- Autonomous options agent: scheduler wakes Claude across premarket/trading/monitor/
  force_close/postmarket/evolution sessions; orders via Alpaca; calls-only, 3–14 DTE.
- Signals from Unusual Whales flow + a ported scoring function ("Sharpe 8.60" research
  config) writing `state/ml_signals.json`; momentum/regime/earnings via yfinance.
- Two-tier review "council" (inline gates + agent-call reviewers).
- Hard safety limits enforced in the tool layer; prior audit findings C-01…C-05 resolved.

### Known issues at baseline (motivating this change)
- **Zero trades** across 8 evolution cycles; evolution optimizing over an empty dataset.
- Capital state desynced from reality (~$130k recorded vs. $200→$1k mission).
- Two orphaned trade rows in `db/trades.db` with no exit data.
- DTE window inconsistent across layers (3–7 vs. 3–14).
- Liquid, high-gamma names (SPY/QQQ/NVDA) hard-excluded from the signal universe.
