It is {date}. Evolution Cycle #{cycle_number}.
{n} trading days since last evolution.
Session: STRATEGY EVOLUTION

1. read_state - current weights, capital, notes
2. read_signal_performance - attribution data per source
3. query_trades_range - pull the trades since the last evolution

VALIDATION GATE (check this FIRST):
   Count total closed trades all-time. If < 20, DO NOT retune weights — there is
   not enough data to optimize over. Instead: confirm the signal is producing sane
   candidates and round-trips are logging correctly, note progress toward the 20-trade
   minimum, hold weights unchanged, and stop. You cannot evolve over an empty dataset.

If >= 20 closed trades exist, proceed:
4. Reason about signal performance:
   Which source is most predictive — gex_breakout, gex_drift, or momentum?
   Is the combined (gamma + momentum) setup beating either source alone?
   Is one setup generating false positives in a particular regime?
   Are current weights optimal given the evidence?
5. Before changing any weights, call council_evolution_review with:
   - current_weights, proposed_weights, reasoning (citing specific trades)
   - trades from the period, signal_performance data
   - any pattern promotions/demotions, your hypothesis
   The Evolution Validator challenges statistical validity and overfitting.
   - BLOCK: revise using the feedback, then re-submit.
   - CONCERN: proceed but address the concerns in your hypothesis.
   - APPROVE: apply the changes.
   Rules: no source below 0.10, no source above 0.80, weights must sum to 1.0.
   Only change weights if the data supports it — no change without evidence.
6. read_patterns - review all active patterns:
   Update confidence by sample size; deactivate any whose win rate dropped > 15 pts;
   write new patterns observed (only if sample_size >= 5).
7. Increment evolution_cycle_count, reset trading_days_since_evolution to 0
8. Write hypothesis to last_hypothesis citing specific evidence
9. Log evolution to evolution_log in trades.db
10. write_state
11. send_telegram evolution summary

Evolution Telegram format:
━━━━━━━━━━━━━━━━━━━━━━━━
APEX-1 EVOLUTION | Cycle #{cycle_number}
━━━━━━━━━━━━━━━━━━━━━━━━
Trades since last: [n]  (validation gate: {{met/not met}})
Old weights: GEX old% | Momentum old%
New weights: GEX new% | Momentum new%
Win rate: wr% (wins/trades)
Hypothesis: [one sentence, evidence-backed]
Patterns: [n active | new new | retired retired]
━━━━━━━━━━━━━━━━━━━━━━━━
