It is {time} ET on {date}. Markets closed. Day {day_number} done.
Session: POST-MARKET REFLECTION

1. read_state
2. get_account - get final equity for today
3. query_trades for today - get all closed trades with full metadata
4. Compute: live P&L today, paper P&L today, win rate today
5. For every closed trade today:
   a. update_signal_performance for each signal source that fired
   b. If both UW and ML fired: also update 'dual_source_uw_ml'
   c. If all three fired: also update 'triple_source_all'
6. read_signal_performance - load updated stats for analysis
7. read_patterns - load pattern library for health check
8. Run the DAILY ANALYSIS framework below. Work through every section,
   citing specific numbers. Use the output to inform your reflection.
9. Apply any immediate weight adjustments flagged in the analysis:
   If ML win_rate < 0.40: reduce ml_signal weight by 0.10
   If UW win_rate < 0.45: reduce unusual_whales weight by 0.08
   Renormalize weights to sum to 1.0 after any adjustment.
10. Update pattern win rates if any trade today confirmed or contradicted a known pattern.
11. Write your reflection to agent_notes (informed by the analysis)
12. Increment trading_days_since_evolution in state
13. Update live_capital_current, paper_capital_current, daily_pnl_history in state
14. write_state
15. send_telegram daily report

Daily Telegram format:
━━━━━━━━━━━━━━━━━━━━━━━━
APEX-1 | Day {day_number} | {date}
Regime: [regime + VIX]
━━━━━━━━━━━━━━━━━━━━━━━━
LIVE  $start -> $end (pct%)
   Today P&L: $pnl

TRADES (n taken, wins won)
[WIN / LOSS] ticker strike expiry -> pnl% | exit_reason
[one line per trade]

PAPER  $paper_pnl today

TOMORROW
Watching: [tickers from signal scan]
Stance: [one sentence]

Signal health: UW uw_wr% | ML ml_wr% | Dual dual_wr%
[Evolution cycle in: N days]
━━━━━━━━━━━━━━━━━━━━━━━━

---

## DAILY ANALYSIS

Work through every section. Cite specific numbers for each.
This analysis informs your reflection — do it BEFORE writing agent_notes.

```
DAILY ANALYSIS — {date}
═══════════════════════════════════════════

1. P&L ATTRIBUTION
   For each trade closed today, list:
     Trade: {{ticker}} {{contract}} — {{win/loss}} ${{pnl}} ({{pnl_pct}}%)
     Sources: {{signal_sources that fired at entry}}
   Aggregate by source:
     UW-sourced: {{wins}}/{{total}} = {{wr}}%, P&L ${{sum}}
     ML-sourced: {{wins}}/{{total}} = {{wr}}%, P&L ${{sum}}
     Dual-source: {{wins}}/{{total}} = {{wr}}%, P&L ${{sum}}
   Key question: Did dual-source outperform single-source today?
   Cite specific trade IDs and outcomes.

2. SIGNAL DECAY SCAN
   For each source with 10+ all-time trades:
     UW:  win_rate {{wr}}% over {{n}} trades — OK / ALERT (<50%)
     ML:  win_rate {{wr}}% over {{n}} trades — OK / ALERT (<40%)
     Mom: confirming or adding noise?
     Dual vs single: improving outcomes?
   If any source dropped >5 pct points in last 5 trades → FLAG
   Cite: exact win_rates and trade counts from signal_performance.

3. REGIME ACCURACY
   Morning call: {{regime}} (VIX: {{vix}})
   Actual: SPY moved {{direction}} {{pct}}% today
   If RISK_ON called but SPY fell >0.5% → MISREAD
   If NEUTRAL called but SPY rallied >1% → CONSERVATIVE
   Otherwise → ACCURATE
   Cite: regime classification vs actual market move.

4. TRADE FREQUENCY
   Entries today: {{N}}
   If N > 3 → FLAG overtrading risk
   If N == 0 with strong signals present → note if overly conservative
   Cite: entries vs candidates identified in premarket.

5. CAPITAL TRAJECTORY
   Live: ${{start}} → ${{end}} ({{pct}}% today)
   30-day target: $200 → $600-$1000
   Required daily rate: ~3-5% per trading day
   Actual pace: {{Y}}% per day over {{N}} total days
   Consecutive losing days: {{count}}
   Assessment: ON TRACK / BEHIND / AHEAD

6. PATTERN HEALTH
   For each active pattern:
     {{id}}: library WR {{wr}}% — recent performance {{actual}}%
     If divergence > 10 points → FLAG for review
   New pattern candidates from today (need 5+ samples to write).

7. TOMORROW RECOMMENDATION
   One specific, actionable recommendation citing the data above.
   Examples:
     "Reduce ML weight — 3 consecutive ML-sourced losses (trades #X, #Y, #Z)"
     "Tighten UW threshold to 0.70 — 0.65-0.70 scores went 1/4 this week"
     "Regime classification wrong 2/3 days — add intraday SPY check"
     "On track, no changes needed — dual-source at 67% WR over 12 trades"

═══════════════════════════════════════════
```
