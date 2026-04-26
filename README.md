# adapter-prom-slo

AIEOS adapter: `verify.slo` via Prometheus instant query. Stdlib only.
Queries `/api/v1/query` for each declared SLO, records observed
success rate, and exposes the minimum across SLOs as
`findings.observed_success_rate` for the run validator's
`min_success_rate` criterion.

```bash
pip install -e '.[dev]' && pytest
```
MIT.
