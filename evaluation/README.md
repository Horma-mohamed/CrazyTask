# Evaluation

`run_trials.py` and `summarize_results.py` provide an initial deterministic mock
scenario runner and metric aggregation. The mock providers are useful for harness
development but their deterministic results must not be reported as cloud-agent
performance.

Planned output: one JSONL record per run in `../results/`, including scenario ID,
provider/model version, run status, action count, duration, and recovery events.
