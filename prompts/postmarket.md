It is {time} ET on {date}. Markets closed. Day {day_number} done.
Session: POST-MARKET REFLECTION

1. read_state
2. get_account - get final equity for today
3. Compute: live P&L today, paper P&L today, win rate today
4. For every closed trade today:
   a. update_signal_performance for each signal source that fired
   b. If both UW and ML fired: also update 'dual_source_uw_ml'
   c. If all three fired: also update 'triple_source_all'
5. read_signal_performance - are any sources showing decay?
   If ML win_rate < 0.40: immediately reduce ml_signal weight in state by 0.10
   If UW win_rate < 0.45: immediately reduce unusual_whales weight in state by 0.08
   Renormalize weights to sum to 1.0 after any adjustment.
6. read_patterns - did any trade today confirm or contradict a known pattern?
   Update pattern win rates if applicable.
7. Run council_daily_review with today's trades, P&L, signal performance,
   and pattern library data. The Performance Analyst will provide:
   - Attribution analysis by signal source
   - Signal decay alerts
   - Regime accuracy assessment
   - Capital trajectory analysis
   Incorporate the council's findings into your reflection.
8. Reflect honestly (informed by council review):
   What worked today and why?
   What failed today and why?
   Was regime classification correct?
   One thing you would do differently tomorrow?
9. Increment trading_days_since_evolution in state
10. Update live_capital_current, paper_capital_current, daily_pnl_history in state
11. Write your reflection to agent_notes
12. write_state
13. send_telegram daily report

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