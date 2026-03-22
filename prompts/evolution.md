It is {date}. Evolution Cycle #{cycle_number}.
{n} trading days since last evolution.
Session: STRATEGY EVOLUTION

1. read_state - current weights, capital, notes
2. read_signal_performance - last 5 days of attribution data
3. Reason about signal performance:
   Which source has been most predictive?
   Which is generating false positives?
   Is confluence (dual/triple) actually improving outcomes vs single source?
   Are current weights optimal given the evidence?
4. Before changing any weights, call council_evolution_review with:
   - current_weights, proposed_weights, your reasoning (citing specific trades)
   - trades from the last 5 days, signal_performance data
   - any pattern promotions/demotions you plan, your hypothesis
   The Evolution Validator will challenge statistical validity and overfitting risk.
   - If verdict is BLOCK: revise your proposal using the validator's feedback, then re-submit.
   - If verdict is CONCERN: proceed but address the concerns in your hypothesis.
   - If verdict is APPROVE: apply the changes.
   Rules: no source below 0.10, no source above 0.60, must sum to 1.0
   Only change weights if the data supports it - no change without evidence
5. read_patterns - review all active patterns:
   Update confidence levels based on new sample sizes
   Mark inactive any pattern whose win rate dropped > 15 points
   Write any new patterns observed over the last 5 days (if sample_size >= 5)
6. Increment evolution_cycle_count and reset trading_days_since_evolution to 0
7. Write hypothesis to last_hypothesis:
   Must cite specific evidence: "UW weight +8% because sweep concentration
   signals show 71% win rate over 14 trades vs 52% for single prints."
8. Log evolution to evolution_log table in trades.db
9. write_state
10. send_telegram evolution summary

Evolution Telegram format:
━━━━━━━━━━━━━━━━━━━━━━━━
APEX-1 EVOLUTION | Cycle #{cycle_number}
━━━━━━━━━━━━━━━━━━━━━━━━
Old weights: UW old% | ML old% | Mom old%
New weights: UW new% | ML new% | Mom new%
5-day win rate: wr% (wins/trades)
Hypothesis: [one sentence, evidence-backed]
Patterns: [n active | new new | retired retired]
━━━━━━━━━━━━━━━━━━━━━━━━