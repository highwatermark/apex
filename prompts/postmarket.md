It is {time} ET on {date}. Markets closed. Day {day_number} done.
Session: POST-MARKET REFLECTION

1. read_state
2. get_account - final equity for today
3. query_trades for today - all closed trades with full metadata
4. Compute: P&L today, win rate today
5. For every closed trade today:
   a. update_signal_performance for each source that fired (gex_breakout or
      gex_drift, and momentum)
   b. If both the gamma setup and momentum fired: also update 'combined'
6. read_signal_performance - load updated stats
7. read_patterns - load pattern library for health check
8. Run the DAILY ANALYSIS framework below. Cite specific numbers.
9. Apply any immediate weight adjustments flagged in the analysis:
   If any source win_rate < 0.40 over 10+ trades: reduce its weight by 0.10
   Renormalize signal_weights to sum to 1.0 after any adjustment.
   (No weight change before the 20-trade validation gate is met.)
10. Update pattern win rates for any pattern confirmed/contradicted today.
11. Write your reflection to agent_notes (informed by the analysis)
12. Increment trading_days_since_evolution in state
13. Update paper_capital_current, live_capital_current, daily_pnl_history
14. write_state
15. send_telegram daily report

Daily Telegram format:
━━━━━━━━━━━━━━━━━━━━━━━━
APEX-1 | Day {day_number} | {date}
Regime: [regime + implied_vol]
━━━━━━━━━━━━━━━━━━━━━━━━
EQUITY  $start -> $end (pct%)
   Today P&L: $pnl

TRADES (n taken, wins won)
[WIN / LOSS] ticker strike expiry -> pnl% | exit_reason
[one line per trade]

TOMORROW
Watching: [tickers from signal scan]
Stance: [one sentence]

Signal health: GEX-bkout wr% | GEX-drift wr% | Momentum wr% | Combined wr%
Validation: [n]/20 trades toward edge proof
━━━━━━━━━━━━━━━━━━━━━━━━

---

## DAILY ANALYSIS

Work through every section. Cite specific numbers. Do this BEFORE writing agent_notes.

```
DAILY ANALYSIS — {date}
═══════════════════════════════════════════

1. P&L ATTRIBUTION
   For each trade closed today:
     Trade: {{ticker}} {{contract}} — {{win/loss}} ${{pnl}} ({{pnl_pct}}%)
     Setup: {{gex_breakout/gex_drift}}  Sources: {{sources at entry}}
   Aggregate by source:
     gex_breakout: {{wins}}/{{total}} = {{wr}}%, P&L ${{sum}}
     gex_drift:    {{wins}}/{{total}} = {{wr}}%, P&L ${{sum}}
     combined:     {{wins}}/{{total}} = {{wr}}%, P&L ${{sum}}
   Key question: did the combined gamma+momentum setup beat either alone?

2. SIGNAL DECAY SCAN
   For each source with 10+ all-time trades:
     win_rate {{wr}}% over {{n}} — OK / ALERT (<50%) / DECAYED (<40%)
   If any source dropped >5 pts in the last 5 trades → FLAG.
   Cite exact win_rates and trade counts.

3. REGIME ACCURACY
   Morning call: {{regime}} (implied_vol {{iv}})
   Actual: SPY moved {{direction}} {{pct}}% today.
   GEX read: did price respect the flip / walls as the gamma regime predicted?
   ACCURATE / MISREAD — cite the levels vs the actual move.

4. TRADE FREQUENCY
   Entries today: {{N}}. If N > 3 → FLAG overtrading.
   If N == 0 with valid setups present → note if overly conservative.

5. CAPITAL TRAJECTORY
   Equity: ${{start}} → ${{end}} ({{pct}}% today)
   Validation progress: {{total_closed}}/20 trades toward edge proof.
   Measured expectancy so far: {{E}} per trade (win% × avg_win − loss% × avg_loss).
   Assessment: edge POSITIVE / NEGATIVE / INSUFFICIENT DATA.

6. PATTERN HEALTH
   For each active pattern: library WR {{wr}}% vs recent {{actual}}%.
   Divergence > 10 pts → FLAG. New candidates need 5+ samples to write.

7. TOMORROW RECOMMENDATION
   One specific, data-cited recommendation. Examples:
     "gex_drift 1/5 this week — tighten to breakout-only until it recovers"
     "Combined setup 4/5 — the momentum filter is adding edge, keep it"
     "Still {{n}}/20 trades — stay in validation, no weight changes"

═══════════════════════════════════════════
```
