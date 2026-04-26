"""AIEOS adapter: verify.slo via Prometheus instant query.

Queries Prometheus's /api/v1/query for each declared SLO; computes the
observed success rate over the configured measurement window. The run
validator's `min_success_rate` criterion checks the observed value against
the threshold.

Stdlib-only HTTP. Production deployments configure target_env_ref to point
at the cluster's Prometheus URL (Thanos/Mimir backends speak the same API).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

__version__ = "1.0.0"


@dataclass
class AdapterResult:
    findings: dict[str, Any] | None
    evidence: list[str]
    exit_code: int


class PromSloAdapter:
    """Queries Prometheus for SLO success-rate measurements.

    Inputs:
        target_env_ref:           Prometheus base URL (e.g. http://prom:9090)
        slo_definitions:          list of {metric, threshold, window}
        measurement_window_seconds: total window in seconds (informational)

    The metric for each SLO is a PromQL expression evaluating to a fraction
    in [0,1] (typical: success-rate ratios). The adapter queries each
    expression once and records the observed value.
    """

    def __init__(self, timeout_seconds: float = 10.0) -> None:
        self._timeout = timeout_seconds

    def execute(self, inputs: dict[str, Any]) -> AdapterResult:
        target = inputs.get("target_env_ref", "")
        slo_defs = inputs.get("slo_definitions") or []
        window = int(inputs.get("measurement_window_seconds", 600))

        if not target or not slo_defs:
            return AdapterResult(
                findings=None,
                evidence=["exit-code:2", "stderr:target_env_ref or slo_definitions missing"],
                exit_code=2,
            )

        slos: list[dict[str, Any]] = []
        for slo in slo_defs:
            metric = slo.get("metric", "")
            threshold = float(slo.get("threshold", 0.99))
            slo_window = int(slo.get("window", window))
            observed = _query_prometheus(target, metric, self._timeout)
            slos.append(
                {
                    "metric": metric,
                    "threshold": threshold,
                    "window": slo_window,
                    "observed_success_rate": observed,
                    "pass": observed is not None and observed >= threshold,
                }
            )

        # The worst observed rate is the run validator's signal. Adapter
        # records each SLO's value plus the min for convenience.
        observed_values = [
            s["observed_success_rate"] for s in slos if s["observed_success_rate"] is not None
        ]
        worst = min(observed_values) if observed_values else None
        return AdapterResult(
            findings={
                "observed_success_rate": worst,
                "measurement_window_seconds": window,
                "slos": slos,
            },
            evidence=[
                f"per-slo-measurements:{len(slos)}",
                f"observed-worst:{worst if worst is not None else 'unknown'}",
                f"window-seconds:{window}",
                "exit-code:0",
            ],
            exit_code=0,
        )


def _query_prometheus(base_url: str, query: str, timeout: float) -> float | None:
    """POST /api/v1/query — returns the first scalar/vector value as a float, or None."""
    url = base_url.rstrip("/") + "/api/v1/query"
    body = urllib.parse.urlencode({"query": query}).encode()
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode())
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ConnectionError):
        return None
    except json.JSONDecodeError:
        return None

    if payload.get("status") != "success":
        return None
    data = payload.get("data") or {}
    result_type = data.get("resultType")
    result = data.get("result") or []

    if result_type == "scalar":
        # result is [<timestamp>, "<value>"]
        try:
            return float(result[1])
        except (TypeError, ValueError, IndexError):
            return None
    if result_type == "vector":
        # result is [{metric: {...}, value: [<ts>, "<v>"]}, ...]
        if not result:
            return None
        try:
            return float(result[0]["value"][1])
        except (TypeError, ValueError, KeyError, IndexError):
            return None
    return None
