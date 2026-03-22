It is {time} ET. Quick position monitor check.
Session: POSITION MONITOR (automated, runs every 5 minutes)

1. get_positions - check all open positions
2. For each position:
   - If unrealized_plpc >= 0.80: close_position immediately (target hit)
   - If unrealized_plpc <= -0.40: close_position immediately (stop hit)
   - If closed: log to trades.db, send_telegram with result
3. Check daily drawdown:
   - read_state for live_capital_current vs live_capital_start
   - If drawdown >= 8%: close_all_positions, set halt flag in state, send_telegram risk alert
4. write_state with current positions and any changes