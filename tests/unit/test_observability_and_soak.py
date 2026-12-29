"""Unit tests for PII-scrubbed telemetry/trace propagation & soak runner (S14-T3 / S15-T2)."""

import importlib.util
import json
import sys
from pathlib import Path


def _load(name: str, path: str) -> object:
    spec = importlib.util.spec_from_file_location(name, Path(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_pii_scrubbing_and_w3c_traceparent_propagation() -> None:
    tel = _load("obs_telemetry", "infra/observability/telemetry.py")
    ctx = tel.TraceContext.new(correlation_id="corr_1", mission_id="msn_1")  # type: ignore[attr-defined]
    tp = ctx.to_traceparent()
    child = tel.TraceContext.from_traceparent(tp, correlation_id="corr_1", mission_id="msn_1")  # type: ignore[attr-defined]
    assert child.trace_id == ctx.trace_id and child.span_id != ctx.span_id

    fallback = tel.TraceContext.from_traceparent("malformed", correlation_id="corr_2", mission_id="msn_2")  # type: ignore[attr-defined]
    assert len(fallback.trace_id) == 32

    raw_line = tel.format_structured_log(  # type: ignore[attr-defined]
        service="gateway",
        level="info",
        message="Contact pilot@example.com at 13.6288, 79.4192 phone +91 9876543210",
        ctx=child,
        fields={"api_key": "supersecret", "notes": ["ok", "user@test.org"]},
    )
    parsed = json.loads(raw_line)
    assert "pilot@example.com" not in raw_line
    assert "13.6288" not in raw_line
    assert "9876543210" not in raw_line
    assert "supersecret" not in raw_line
    assert parsed["fields"]["api_key"] == "[REDACTED_SECRET]"
    assert parsed["correlation_id"] == "corr_1"


def test_soak_runner_reports_bounded_rss_drift() -> None:
    soak = _load("soak_runner", "infra/ci/run_soak_check.py")
    report = soak.run_soak(duration_s=0.1, max_drift_pct=5.0)  # type: ignore[attr-defined]
    assert report["iterations"] > 0
    assert report["passed"] is True
