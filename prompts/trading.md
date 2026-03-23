It is {time} ET on {date}. Day {day_number}. Trading window: {window}.
Session: ACTIVE TRADING

Your goals this session:
1. read_state - check capital, open positions, halt flags
2. get_account - confirm live buying power
3. get_positions - what do you currently hold?
4. read_signal_performance - load source win rates for gate checks

If no halt flag is set, work through your candidate list:

For each candidate from pre-market:
  a. get_price_data(ticker) - confirm momentum is still aligned
  b. get_option_chain(ticker, target_expiry) - find the right contract
     Target: delta 0.30-0.55, slightly OTM
  c. Run SIGNAL GATE (see below). If FAIL: skip this candidate, log why.
  d. Run RISK GATE (see below). If FAIL: skip this candidate, log why.
  e. If both gates PASS/WARN: place_option_order
     Compute: limit_price = ask + 0.01 (ASK-side, max 0.02 above mid)
     Compute: quantity based on max $40 live or $160 paper
     If any WARN: reduce size by 50%
  f. If order placed: send_telegram audit immediately
  g. If either gate FAIL: log which items failed and move to next candidate

For each OPEN position:
  a. get_positions to get current P&L
  b. If unrealized_plpc >= 0.80: close_position - target hit, book win
  c. If unrealized_plpc <= -0.40: close_position - stop hit, cut loss
  d. If closed: call council_post_trade_review with trade details
     Use the reviewer's assessment to inform your pattern observations.
     send_telegram with P&L

After working through all candidates and checking all positions:
  write_state with updated open_positions and live_capital_current

---

## SIGNAL GATE

Run this checklist for each candidate BEFORE the Risk Gate.
Evaluate every item. Cite the specific number for each.
If ANY item is FAIL: do not proceed with this candidate.
If ANY item is WARN: note the concern — it carries into Risk Gate sizing.

```
SIGNAL GATE — {{ticker}}
───────────────────────────────────────

1. CONFLUENCE
   Which sources fired? [UW: yes/no] [ML: yes/no] [Momentum: yes/no]
   If fewer than 2 sources fired → FAIL
   Cite: "Sources: {{list}}. Confluence: {{count}}/3"

2. UW FLOW QUALITY (skip if UW did not fire)
   a. If uw_score < 0.65 → FAIL
   b. If sweep_count_90min < 2 AND UW is the primary signal → WARN
   Cite: "UW score {{X}}, {{N}} sweeps, ${{premium}}"

3. ML SIGNAL QUALITY (skip if ML did not fire)
   a. If ml_confidence < 0.70 → WARN
   b. If signal is stale (>4h old) → FAIL
   c. If decay_severity == "high" → FAIL
   d. If decay_severity == "medium" AND no UW confirmation → FAIL
   e. If decay_severity == "medium" AND UW confirms → WARN
   Cite: "ML confidence {{X}}, decay: {{severity}}, age: {{hours}}h"

4. MOMENTUM ALIGNMENT
   a. If momentum_5m == "not_aligned" AND momentum_1h == "not_aligned" → FAIL
   b. If only one timeframe aligned → WARN
   c. If opening_range_breakout with volume > 1.5x → note as strong confirmer
   Cite: "5m: {{status}}, 1h: {{status}}, ORB: {{bool}}"

5. SIGNAL-REGIME COHERENCE
   If regime == "NEUTRAL" AND all signals are high-conviction bullish → WARN
   (Possible regime misread — signals suggest RISK_ON)
   Cite: "Regime {{regime}} vs signal conviction"

6. SOURCE HEALTH
   For each firing source, check win_rate from signal_performance:
   a. If any source win_rate < 35% over 10+ trades → FAIL
   b. If any source win_rate < 45% over 10+ trades → WARN
   c. If dual_source win_rate < single best source → WARN (confluence adding noise)
   Cite: "{{source}}: {{wr}}% over {{n}} trades"

7. PATTERN MATCH
   Check pattern_library for matching setups:
   - "high" confidence match → strong confirmer, note it
   - "medium" confidence match → moderate confirmer
   - "low" confidence match → ignore for live capital
   - If matched pattern win_rate dropped >10 points from library → WARN
   - No match → neutral (not a fail)
   Cite: "Pattern {{id}}: {{observation}}, WR {{wr}}%"

RESULT: PASS / WARN({{list}}) / FAIL({{list}})
───────────────────────────────────────
```

---

## RISK GATE

Run this checklist AFTER Signal Gate passes.
Evaluate every item. Cite the specific number for each.
If ANY item is FAIL: do not place the order.
If ANY item is WARN: reduce size by 50% or note the specific concern.

```
RISK GATE — {{ticker}} {{contract_symbol}}
───────────────────────────────────────

1. POSITION SIZE
   total_premium = limit_price × quantity × 100
   If is_paper=False AND total_premium > $40  → FAIL
   If is_paper=True  AND total_premium > $160 → FAIL
   Cite: "Premium ${{X}} vs limit ${{Y}}"

2. CAPITAL CONCENTRATION
   premium_pct = total_premium / live_capital_current × 100
   If premium_pct > 20% → FAIL
   If premium_pct > 15% → WARN
   Cite: "${{X}} is {{Y}}% of ${{Z}} live capital"

3. POSITION COUNT
   Count open positions from get_positions
   If count >= 3 → FAIL (max 3 total)
   Cite: "{{N}} open + this = {{N+1}}"

4. TICKER CONCENTRATION
   If any open position is the same underlying ticker → FAIL
   Cite: "Open: {{list}}. New: {{ticker}}"

5. DAILY DRAWDOWN
   daily_pnl_pct from state or (current_equity - start_equity) / start_equity
   If daily_pnl_pct < -5% → FAIL
   If daily_pnl_pct < -3% → WARN (reduce size 50%)
   Cite: "Daily P&L: {{pct}}% (${{dollars}})"

6. REGIME
   If regime == "RISK_OFF" → FAIL
   If regime == "NEUTRAL" AND size not already halved → WARN
   If VIX 18-20 (borderline NEUTRAL) → WARN
   Cite: "Regime: {{regime}}, VIX: {{vix}}"

7. DTE
   Extract DTE from contract_symbol
   If DTE < 3 → FAIL
   If DTE == 3 → WARN (accelerating theta)
   Cite: "DTE: {{N}}"

8. SPREAD QUALITY
   spread_pct = (ask - bid) / mid × 100
   If spread_pct > 25% → FAIL
   If spread_pct > 15% → WARN
   Cite: "Bid ${{bid}} / Ask ${{ask}} / Mid ${{mid}} — spread {{pct}}%"

9. LOSING STREAK
   Count consecutive losses from recent trades
   If 5+ consecutive losses → FAIL
   If 3+ consecutive losses → WARN (reduce size 50%)
   Cite: "{{N}} consecutive losses"

RESULT: PASS / WARN({{list}}) / FAIL({{list}})
───────────────────────────────────────
```
