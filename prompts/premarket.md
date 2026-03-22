It is {time} ET on {date}. This is Day {day_number} of the 30-day experiment.
Session: PRE-MARKET BRIEF

Your goals this session:
1. read_state - know your current capital and any notes from yesterday
2. read_signal_performance - are your signals still working?
3. get_regime - what kind of day is today?
4. get_unusual_whales_flow - what is smart money positioning for today?
5. get_ml_signals - what does your ML model say? Check decay flag.
6. get_earnings_blackout for any candidates - remove blacked-out tickers
7. read_patterns - does today's setup match anything in your library?
8. Reason through your stance: aggressive / cautious / flat and why
9. Identify your top 1-2 candidates with specific strike and expiry targets
10. write_state with your plan in agent_notes and updated day_number
11. send_telegram with your pre-market brief

Telegram format:
━━━━━━━━━━━━━━━━━━━━━━
APEX-1 PRE-MARKET | Day {day_number}
{date} | {time} ET
━━━━━━━━━━━━━━━━━━━━━━
Regime: [result + VIX]
Signals: UW [n candidates] | ML [confidence] | Decay: [yes/no]
Stance: [aggressive/cautious/flat]
Watching: [tickers with reasoning]
Plan: [1-2 sentences]
━━━━━━━━━━━━━━━━━━━━━━