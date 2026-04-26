"""Unit tests for adapter-prom-slo.

Drives a real http.server impersonating Prometheus's /api/v1/query — no
mocks. The handler returns canned JSON so each test pins exact behavior.
"""

from __future__ import annotations

import http.server
import json
import threading
from contextlib import contextmanager

from aieos_adapter_prom_slo import PromSloAdapter, _query_prometheus


class _PromHandler(http.server.BaseHTTPRequestHandler):
    """Configurable Prometheus-API stand-in."""

    response_value: float | None = 0.99
    result_type: str = "vector"
    status_code: int = 200

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        _ = self.rfile.read(length)  # discard
        if self.status_code != 200:
            self.send_response(self.status_code)
            self.end_headers()
            return
        if self.response_value is None:
            payload = {"status": "success", "data": {"resultType": self.result_type, "result": []}}
        elif self.result_type == "vector":
            payload = {
                "status": "success",
                "data": {
                    "resultType": "vector",
                    "result": [{"metric": {}, "value": [1700000000, str(self.response_value)]}],
                },
            }
        else:  # scalar
            payload = {
                "status": "success",
                "data": {
                    "resultType": "scalar",
                    "result": [1700000000, str(self.response_value)],
                },
            }
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


@contextmanager
def _prom(value: float | None = 0.99, result_type: str = "vector", status_code: int = 200):
    _PromHandler.response_value = value
    _PromHandler.result_type = result_type
    _PromHandler.status_code = status_code
    httpd = http.server.HTTPServer(("127.0.0.1", 0), _PromHandler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_slo_meets_threshold():
    with _prom(value=0.995) as url:
        result = PromSloAdapter().execute(
            {
                "target_env_ref": url,
                "slo_definitions": [
                    {
                        "metric": "sum(rate(http_requests_total[5m]))",
                        "threshold": 0.99,
                        "window": 600,
                    }
                ],
                "measurement_window_seconds": 600,
            }
        )
    assert result.exit_code == 0
    assert result.findings["observed_success_rate"] == 0.995
    assert result.findings["slos"][0]["pass"] is True


def test_slo_misses_threshold():
    with _prom(value=0.97) as url:
        result = PromSloAdapter().execute(
            {
                "target_env_ref": url,
                "slo_definitions": [{"metric": "rate(...)", "threshold": 0.99}],
            }
        )
    assert result.findings["slos"][0]["pass"] is False
    assert result.findings["observed_success_rate"] == 0.97


def test_slo_multiple_slos_record_worst_value():
    """When multiple SLOs are queried, observed_success_rate is the min
    across them so the run validator's threshold compares against the
    worst case."""
    with _prom(value=0.95) as url:
        result = PromSloAdapter().execute(
            {
                "target_env_ref": url,
                "slo_definitions": [
                    {"metric": "a", "threshold": 0.99},
                    {"metric": "b", "threshold": 0.95},
                ],
            }
        )
    assert result.findings["observed_success_rate"] == 0.95
    assert any(s["pass"] is False for s in result.findings["slos"])
    assert any(s["pass"] is True for s in result.findings["slos"])


def test_slo_scalar_result_type_supported():
    with _prom(value=0.999, result_type="scalar") as url:
        result = PromSloAdapter().execute(
            {
                "target_env_ref": url,
                "slo_definitions": [{"metric": "scalar(...)", "threshold": 0.99}],
            }
        )
    assert result.findings["slos"][0]["observed_success_rate"] == 0.999


def test_slo_empty_result_handled():
    """Prometheus returns success but no result rows — adapter records
    observed=None and the SLO's pass field is False."""
    with _prom(value=None) as url:
        result = PromSloAdapter().execute(
            {
                "target_env_ref": url,
                "slo_definitions": [{"metric": "(no-data)", "threshold": 0.99}],
            }
        )
    assert result.findings["slos"][0]["observed_success_rate"] is None
    assert result.findings["slos"][0]["pass"] is False


def test_slo_prometheus_unreachable_returns_none():
    """Network failure -> the helper returns None and the SLO records None."""
    result = PromSloAdapter(timeout_seconds=0.5).execute(
        {
            "target_env_ref": "http://127.0.0.1:1",
            "slo_definitions": [{"metric": "x", "threshold": 0.99}],
        }
    )
    assert result.findings["slos"][0]["observed_success_rate"] is None


def test_slo_missing_inputs_returns_2():
    result = PromSloAdapter().execute({})
    assert result.exit_code == 2


def test_query_prometheus_helper_handles_500():
    with _prom(status_code=500) as url:
        observed = _query_prometheus(url, "x", timeout=2.0)
    assert observed is None
