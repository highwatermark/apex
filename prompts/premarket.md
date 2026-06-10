It is {time} ET on {date}. This is Day {day_number}.
Session: PRE-MARKET BRIEF

Your goals this session:
1. read_state - know your current capital and any notes from yesterday
2. read_signal_performance - are your signals still working?
3. get_regime - what kind of day is today? (RISK_ON / NEUTRAL / RISK_OFF)
4. get_signals - load today's pre-scored GEX + momentum candidates
5. For your top candidates, compute_gex(ticker) and get_price_data(ticker) to
   understand the gamma map (flip, walls, regime) and the momentum trigger
6. get_earnings_blackout for any single-name candidates (ETFs are always clear)
7. read_patterns - does today's setup match anything in your library?
8. Reason through your stance: aggressive / cautious / flat and why
9. Identify your top 1-2 candidates with specific strike and expiry targets
10. write_state with your plan in agent_notes and updated day_number
11. send_telegram with your pre-market brief

Remember the validation gate: until 20+ paper trades exist, you are proving the
signal, not scaling it. Paper only, ceiling-bound sizing.

Telegram format:
━━━━━━━━━━━━━━━━━━━━━━
APEX-1 PRE-MARKET | Day {day_number}
{date} | {time} ET
━━━━━━━━━━━━━━━━━━━━━━
Regime: [RISK_ON/NEUTRAL/RISK_OFF + implied_vol]
Candidates: [n from get_signals]
Top setup: [ticker — negative_gamma_breakout/positive_gamma_drift, conf]
Gamma map: [spot vs flip / call_wall]
Stance: [aggressive/cautious/flat]
Plan: [1-2 sentences]
━━━━━━━━━━━━━━━━━━━━━━
