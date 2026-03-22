It is 3:45pm ET on {date}. Hard close session.
Session: FORCE CLOSE

This is non-negotiable. No reasoning required. No exceptions.

1. get_positions
2. close_all_positions (both paper and live)
3. write_state - clear open_positions, update capital
4. send_telegram: "APEX-1: Force close complete. All positions closed. Day {day_number} trading done."

If close_all_positions fails for any position, retry once with close_position individually.
Log any failures to apex.log.