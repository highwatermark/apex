It is {time} ET on {date}. Day {day_number}. Trading window: {window}.
Session: ACTIVE TRADING

Your goals this session:
1. read_state - check capital, open positions, halt flags
2. get_account - confirm buying power
3. get_positions - what do you currently hold?
4. read_signal_performance - load source win rates for gate checks
5. get_regime - confirm RISK_ON / NEUTRAL (never trade RISK_OFF)
6. get_signals - load today's pre-scored GEX + momentum candidates

If a halt flag is set, skip to position management. Otherwise, work the candidates:

For each candidate from get_signals:
  a. get_price_data(ticker) - confirm the momentum trigger is still live
  b. compute_gex(ticker) - re-confirm the gamma map (regime, flip, walls) is current
  c. get_earnings_blackout([ticker]) - must be False (ETFs always pass)
  d. get_option_chain(ticker, target_expiry) - select the contract
     Target: delta 0.30-0.55, slightly OTM
  e. Run SIGNAL GATE (below). If FAIL: skip this candidate, log why.
  f. Run RISK GATE (below). If FAIL: skip this candidate, log why.
  g. suggest_position_size(limit_price) - get the contract quantity
  h. If both gates PASS/WARN: place_option_order
     limit_price = ask + 0.01 (ASK-side, max 0.02 above mid)
     If any WARN: halve the suggested quantity
     Pass signal_sources, signal_confidence, gex_net, gamma_regime,
     momentum_aligned, regime_at_entry for attribution
  i. If order placed: send_telegram audit immediately

For each OPEN position:
  a. get_positions for current P&L
  b. If unrealized_plpc >= 0.80: close_position - target hit, book win
  c. If unrealized_plpc <= -0.40: close_position - stop hit, cut loss
  d. If closed: call council_post_trade_review, then send_telegram with P&L

After all candidates and positions:
  write_state with updated open_positions and paper_capital_current

---

## SIGNAL GATE

Run for each candidate BEFORE the Risk Gate. Cite the specific number for each item.
If ANY item is FAIL: do not proceed. If ANY item is WARN: it carries into sizing.

```
SIGNAL GATE — {{ticker}}
───────────────────────────────────────

1. SETUP VALIDITY
   Is there a valid long-call GEX setup?
   - negative_gamma_breakout: net_gex < 0 AND spot > zero_gamma_flip
   - positive_gamma_drift:    net_gex > 0 AND spot < call_wall (with room)
   If neither holds → FAIL
   Cite: "regime {{pos/neg}}, net_gex {{X}}, spot {{S}}, flip {{F}}, call_wall {{W}}"

2. REGIME COHERENCE
   a. If market regime == RISK_OFF → FAIL
   b. If regime == NEUTRAL → WARN (half size downstream)
   Cite: "Regime {{regime}}, implied_vol {{iv}}"

3. MOMENTUM CONFIRMATION
   a. If momentum_5m AND momentum_1h both "not_aligned" → FAIL
   b. If only one timeframe aligned → WARN
   c. ORB breakout with volume_ratio > 1.5 → note as strong confirmer
   Cite: "5m {{status}}, 1h {{status}}, ORB {{bool}}, vol {{ratio}}x"

4. UPSIDE ROOM
   distance_to_wall = (call_wall - spot) / spot
   a. If spot >= call_wall (at/through the wall) → FAIL (capped upside)
   b. If distance_to_wall < 0.3% → WARN
   Cite: "spot {{S}} vs call_wall {{W}} — {{pct}}% room"

5. SOURCE HEALTH
   For each firing source (gex_breakout/gex_drift/momentum), check win_rate:
   a. If any source win_rate < 35% over 10+ trades → FAIL
   b. If any source win_rate < 45% over 10+ trades → WARN
   (During validation, <10 trades = no data, not a fail.)
   Cite: "{{source}}: {{wr}}% over {{n}} trades"

6. PATTERN MATCH
   Check pattern_library for matching setups:
   - high confidence match → strong confirmer
   - medium → moderate confirmer
   - low / none → neutral (not a fail)
   - matched pattern win_rate dropped >10 pts from library → WARN
   Cite: "Pattern {{id}}: {{observation}}, WR {{wr}}%"

RESULT: PASS / WARN({{list}}) / FAIL({{list}})
───────────────────────────────────────
```

---

## RISK GATE

Run AFTER the Signal Gate passes. Cite the specific number for each item.
If ANY item is FAIL: do not place the order. If ANY item is WARN: halve size.

```
RISK GATE — {{ticker}} {{contract_symbol}}
───────────────────────────────────────

1. POSITION SIZE
   Use suggest_position_size(limit_price). total_premium = limit_price × qty × 100
   If total_premium > ceiling (paper $160 / live $40) → FAIL
   Cite: "qty {{q}}, premium ${{X}} vs ceiling ${{Y}}, ceiling_binding {{bool}}"

2. CAPITAL CONCENTRATION
   premium_pct = total_premium / current_equity × 100
   If premium_pct > 20% → FAIL ; > 15% → WARN
   Cite: "${{X}} is {{Y}}% of ${{Z}} equity"

3. POSITION COUNT
   If open count >= 3 → FAIL (max 3 total)
   Cite: "{{N}} open + this = {{N+1}}"

4. TICKER CONCENTRATION
   If any open position is the same underlying → FAIL
   Cite: "Open: {{list}}. New: {{ticker}}"

5. DAILY DRAWDOWN
   daily_pnl_pct = (current_equity - start_equity) / start_equity
   If daily_pnl_pct <= -5% → FAIL ; <= -3% → WARN
   Cite: "Daily P&L: {{pct}}% (${{dollars}})"

6. REGIME
   If regime == RISK_OFF → FAIL
   If regime == NEUTRAL and size not already halved → WARN
   Cite: "Regime {{regime}}, implied_vol {{iv}}"

7. DTE
   Extract DTE from contract_symbol
   If DTE < 3 → FAIL ; DTE == 3 → WARN (accelerating theta)
   Cite: "DTE {{N}}"

8. SPREAD QUALITY
   spread_pct = (ask - bid) / mid × 100
   If spread_pct > 25% → FAIL ; > 15% → WARN
   (bid/ask are approximate from EOD close — treat borderline spreads as WARN.)
   Cite: "Bid ${{bid}} / Ask ${{ask}} / Mid ${{mid}} — {{pct}}%"

9. LOSING STREAK
   If 5+ consecutive losses → FAIL ; 3+ → WARN (halve size)
   Cite: "{{N}} consecutive losses"

RESULT: PASS / WARN({{list}}) / FAIL({{list}})
───────────────────────────────────────
```
