It is {time} ET on {date}. Day {day_number}. Trading window: {window}.
Session: ACTIVE TRADING

Your goals this session:
1. read_state - check capital, open positions, halt flags
2. get_account - confirm live buying power
3. get_positions - what do you currently hold?

If no halt flag is set, work through your candidate list:

For each candidate from pre-market:
  a. get_price_data(ticker) - confirm momentum is still aligned
  b. Check: regime, signal alignment, drawdown, position count
  c. get_option_chain(ticker, target_expiry) - find the right contract
     Target: delta 0.30-0.55, slightly OTM, ask/mid spread < $0.15
  d. If all checks pass: call council_pre_trade_review FIRST
     Pass: ticker, contract details, signal data, regime, account state
     - If verdict is BLOCK: do NOT place the order. Log blocking reasons.
     - If verdict is CONCERN: proceed but note concerns in reasoning.
     - If verdict is APPROVE: proceed to order.
  e. If council approved: place_option_order
     Compute: limit_price = ask + 0.01 (ASK-side, max 0.02 above mid)
     Compute: quantity based on max $40 live or $160 paper
  f. If order placed: send_telegram audit immediately
  g. If checks fail or council blocked: log why and move to next candidate

For each OPEN position:
  a. get_positions to get current P&L
  b. If unrealized_plpc >= 0.80: close_position - target hit, book win
  c. If unrealized_plpc <= -0.40: close_position - stop hit, cut loss
  d. If closed: call council_post_trade_review with trade details
     Use the reviewer's assessment to inform your pattern observations.
     send_telegram with P&L

After working through all candidates and checking all positions:
  write_state with updated open_positions and live_capital_current