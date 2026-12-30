"""Contract tests for the extracted reliability kit (zero-domain primitives)."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from reliability_kit.bounded import BoundedDict, BoundedList, BoundedSet, TtlMap
from reliability_kit.errors import ProblemDetail, install_exception_handlers
from reliability_kit.http import BreakerState, CircuitBreaker, HttpClientConfig, UpstreamClient
from reliability_kit.logging import configure_logging, get_logger, redact_fields
from reliability_kit.metrics import MetricsRegistry
from reliability_kit.middleware import RequestContextMiddleware
from reliability_kit.physics.energy import EnergyModelParams, compute_rth_energy_wh
from reliability_kit.telemetry import TraceContext


class _Config(HttpClientConfig):
    """Minimal structural config proving the Protocol seam works without service imports."""

    http_max_connections = 4
    http_max_keepalive = 2
    http_connect_timeout_s = 1.0
    http_read_timeout_s = 2.0
    upstream_max_retries = 2
    upstream_retry_backoff_s = 0.0
    circuit_failure_threshold = 2
    circuit_reset_s = 5.0


def test_kit_declares_no_domain_imports() -> None:
    """The purity contract itself is testable from inside the package."""
    from infra.ci.check_kit_boundaries import check_kit

    assert check_kit() == []


def test_bounded_containers_evict_in_order() -> None:
    d: BoundedDict[str, int] = BoundedDict(max_entries=2)
    d["a"], d["b"], d["c"] = 1, 2, 3
    assert len(d) == 2 and "a" not in d and d["c"] == 3
    s: BoundedSet[str] = BoundedSet(max_entries=2)
    for item in ("x", "y", "z"):
        s.add(item)
    assert "x" not in s and len(s) == 2
    lst: BoundedList[int] = BoundedList(max_entries=2)
    lst.extend([1, 2, 3])
    assert lst.snapshot() == [2, 3] and lst.total_appended == 3
    ttl: TtlMap[str, int] = TtlMap(ttl_s=0.01, max_entries=2)
    ttl.set("k", 1)
    assert ttl.get("k") == 1


def test_problem_detail_is_rfc9457_and_hides_internals() -> None:
    app = FastAPI()
    install_exception_handlers(app)

    @app.get("/boom")
    def boom() -> None:  # pragma: no cover - exercised via TestClient
        raise RuntimeError("secret-token-abc123")

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/boom")
    assert response.status_code == 500
    body = response.json()
    assert body["type"].startswith("urn:")
    assert body["status"] == 500
    assert "secret-token-abc123" not in json.dumps(body)
    doc = ProblemDetail(status=418, code="teapot", detail="short and stout", title="Teapot")
    assert doc.to_payload()["code"] == "teapot"


def test_structured_logging_redacts_secrets(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(level="INFO", log_format="json", service="kit-test")
    get_logger("kit").info("login", extra={"event": "login", "path": "/v1/login"})
    output = capsys.readouterr()
    lines = (output.err + output.out).strip().splitlines()
    record = json.loads(lines[-1])
    assert record["service"] == "kit-test"
    assert record["fields"]["event"] == "login"
    assert "authorization" not in record["fields"]
    redacted = redact_fields({"authorization": "Bearer x", "api_key": "k"})
    assert redacted["authorization"] == "[REDACTED]" and redacted["api_key"] == "[REDACTED]"
    # Message-level PII is scrubbed too.
    get_logger("kit").info("email me at a@b.com")
    assert "a@b.com" not in capsys.readouterr().err + capsys.readouterr().out


def test_metric_families_render_with_help_and_type() -> None:
    reg = MetricsRegistry()
    counter = reg.counter("kit_requests_total", help_text="Requests.")
    counter.inc()
    gauge = reg.gauge("kit_inflight", help_text="In flight.")
    gauge.set(3)
    hist = reg.histogram("kit_latency_seconds", help_text="Latency.")
    hist.observe(0.02)
    text = reg.render()
    for family in ("kit_requests_total", "kit_inflight", "kit_latency_seconds"):
        assert f"# TYPE {family}" in text
    assert "kit_latency_seconds_bucket" in text


def test_circuit_breaker_state_machine_and_explicit_clock() -> None:
    now = {"t": 0.0}
    cb = CircuitBreaker(
        name="kit", failure_threshold=2, reset_timeout_s=10.0, clock=lambda: now["t"]
    )
    assert cb.state is BreakerState.CLOSED
    cb.record_failure()
    cb.record_failure()
    assert cb.state is BreakerState.OPEN
    with pytest.raises(Exception, match="circuit open"):
        cb.before_call()
    now["t"] = 11.0
    assert cb.state is BreakerState.HALF_OPEN
    cb.before_call()
    cb.record_success()
    assert cb.state is BreakerState.CLOSED
    # Explicit-timestamp callers never mix in monotonic time.
    det = CircuitBreaker(name="det", failure_threshold=1, reset_timeout_s=10.0)
    det.record_failure(2.0)
    assert det.is_open(5.0) is True
    assert det.is_open(15.0) is False


async def _ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"ok": True})


def test_upstream_client_accepts_structural_config(monkeypatch: pytest.MonkeyPatch) -> None:
    real_client = httpx.AsyncClient

    def _factory(*args: object, **kwargs: object) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(_ok)
        return real_client(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(httpx, "AsyncClient", _factory)

    async def run() -> dict[str, object]:
        client = UpstreamClient(_Config())
        try:
            return await client.post_json(
                "https://upstream.test/x", upstream="kit", payload={"q": 1}
            )
        finally:
            await client.aclose()

    assert asyncio.run(run()) == {"ok": True}


def test_middleware_sets_single_identity_headers() -> None:
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)

    @app.get("/ping")
    def ping() -> dict[str, str]:
        return {"ok": "1"}

    response = TestClient(app).get(
        "/ping",
        headers={"x-request-id": "caller-supplied", "traceparent": "00-" + "a" * 32 + "-" + "b" * 16 + "-01"},
    )
    assert response.status_code == 200
    assert response.headers["x-request-id"] == "caller-supplied"
    assert response.headers["traceparent"].count("00-") == 1


def test_trace_context_roundtrip() -> None:
    ctx = TraceContext.new(correlation_id="corr-1", mission_id="mission-1")
    parsed = TraceContext.from_traceparent(
        ctx.to_traceparent(), correlation_id="corr-1", mission_id="mission-1"
    )
    # A parsed remote traceparent keeps the trace id and mints a fresh local span id.
    assert parsed.trace_id == ctx.trace_id
    assert parsed.span_id != ctx.span_id
    assert parsed.correlation_id == "corr-1"


def test_energy_model_penalises_headwind_and_cold_battery() -> None:
    params = EnergyModelParams(
        mass_kg=1.5,
        hover_power_w=180.0,
        cruise_speed_mps=8.0,
        climb_speed_mps=3.0,
        descent_speed_mps=2.0,
        climb_power_multiplier=1.4,
        descent_power_multiplier=0.75,
        propulsion_efficiency=0.85,
        cold_temp_threshold_c=10.0,
        cold_temp_penalty_per_c=0.01,
        warn_margin_wh=2.0,
    )
    base = compute_rth_energy_wh(
        current_alt_agl_m=40.0,
        rth_alt_agl_m=60.0,
        home_delta_ned_m=(200.0, 0.0),
        wind_ned_mps=(0.0, 0.0),
        battery_soh_pct=100.0,
        battery_temp_c=25.0,
        base_reserve_wh=5.0,
        params=params,
    )
    headwind = compute_rth_energy_wh(
        current_alt_agl_m=40.0,
        rth_alt_agl_m=60.0,
        home_delta_ned_m=(200.0, 0.0),
        wind_ned_mps=(-6.0, 0.0),
        battery_soh_pct=100.0,
        battery_temp_c=25.0,
        base_reserve_wh=5.0,
        params=params,
    )
    cold = compute_rth_energy_wh(
        current_alt_agl_m=40.0,
        rth_alt_agl_m=60.0,
        home_delta_ned_m=(200.0, 0.0),
        wind_ned_mps=(0.0, 0.0),
        battery_soh_pct=80.0,
        battery_temp_c=0.0,
        base_reserve_wh=5.0,
        params=params,
    )
    assert headwind.e_needed_wh > base.e_needed_wh
    assert cold.e_needed_wh > base.e_needed_wh


def test_otel_bridge_is_a_real_sdk_roundtrip() -> None:
    """Misalignment #5: the platform must use the OTel SDK, not a bespoke trace struct."""
    from reliability_kit import otel

    runtime = otel.configure_otel(otel.OtelConfig(service_name="kit-test", protocol="console"))
    assert runtime.enabled is True
    seen: list[str] = []
    with runtime.tracer("kit-test").start_as_current_span("unit.op") as span:
        span.set_attribute("component", "kit")
        seen.append(otel.current_traceparent())
    assert seen[0].startswith("00-") and len(seen[0].split("-")[1]) == 32

    instruments = otel.http_server_metrics(runtime)
    instruments["requests"].add(1, {"route": "/healthz"})
    instruments["duration"].record(12.5, {"route": "/healthz"})
    runtime.shutdown()
    assert runtime.tracer_provider is None
    runtime.shutdown()  # idempotent


def test_otel_defaults_to_no_export_without_an_endpoint() -> None:
    from reliability_kit.otel import OtelConfig

    assert OtelConfig.from_env({}).protocol == "none"
    assert OtelConfig.from_env({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://c:4318"}).protocol == "otlp_http"
    with pytest.raises(ValueError):
        OtelConfig(sample_ratio=1.5)
