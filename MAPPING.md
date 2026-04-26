# MAPPING — adapter-prom-slo

Queries Prometheus's /api/v1/query (POST with form-encoded `query=`).
Supports both vector and scalar result types — extracts the first observed
numeric value per SLO.

Per-SLO findings shape:
- metric, threshold, window, observed_success_rate, pass

Top-level:
- observed_success_rate = min across SLOs (the run validator's threshold
  compares against the worst case)
- measurement_window_seconds = the input value (informational)
- slos = per-SLO detail list

Network errors / non-200 / parse errors yield observed=None for that SLO.
The adapter exit code is 0 whenever inputs were valid; observed=None on
all SLOs is reflected in findings, not exit code. The run validator's
min_success_rate evaluator returns FAIL when observed is None.
