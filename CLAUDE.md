# AIEOS Adapter — verify.slo via Prometheus

Claims: `verify.slo` at 1.0.0. Stdlib only.
Inputs: target_env_ref (Prometheus base URL), slo_definitions [{metric, threshold, window}], measurement_window_seconds.
Output: findings.observed_success_rate = worst across SLOs; per-SLO detail in findings.slos[].
