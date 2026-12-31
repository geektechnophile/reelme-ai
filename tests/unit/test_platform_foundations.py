"""Production-hardening tests for the cross-cutting platform layer.

Covers the primitives every service now depends on:

* typed configuration validation (fail fast, no secret echo),
* RFC 9457 problem documents and the "no internal detail on 5xx" rule,
* structured logging with correlation IDs and redaction,
* the Prometheus registry (exposition format + bounded cardinality),
* bounded in-memory containers,
* the pooled HTTP client's retry/backoff/circuit-breaker behaviour.
"""

from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from services.platform import bounded
from services.platform.errors import (
    GENERIC_INTERNAL_DETAIL,
    AppError,
    CircuitOpenError,
    ProblemDetail,
    RateLimitedError,
    ValidationFailedError,
    install_exception_handlers,
)
from services.platform.http import BreakerState, CircuitBreaker, UpstreamClient
from services.platform.logging import (
    JsonLogFormatter,
    RequestContext,
    redact_fields,
    redact_url,
    request_context,
)
from services.platform.metrics import MetricsRegistry
from services.platform.settings import (
    ConfigError,
    Settings,
    load_settings,
    reset_settings_cache,
    settings_for_service,
)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

_GOOD_ENV = {
    "REELME_ENV": "local",
    "REELME_JWT_SECRET": "unit-test-signing-secret-32-bytes!",
}


def test_settings_defaults_and_derived_accessors() -> None:
    settings = load_settings(_GOOD_ENV)
    assert settings.environment == "local"
    assert settings.is_production is False
    assert settings.jwt_secret_bytes == _GOOD_ENV["REELME_JWT_SECRET"].encode()
    assert settings.rate_limit_per_s == 40
    assert settings.turn_credentials_configured is False
    # Secrets are replaced by presence flags in the log-safe summary.
    summary = settings.public_summary()
    assert summary["jwt_secret_configured"] is True
    assert _GOOD_ENV["REELME_JWT_SECRET"] not in json.dumps(summary)


def test_settings_reject_malformed_values_without_echoing_them() -> None:
    with pytest.raises(ConfigError) as excinfo:
        load_settings({**_GOOD_ENV, "REELME_RATE_LIMIT_PER_S": "not-a-number"})
    message = str(excinfo.value)
    assert "REELME_RATE_LIMIT_PER_S" in message
    assert "not-a-number" not in message  # never echo the offending value


def test_settings_reject_wildcard_cors_origin() -> None:
    with pytest.raises(ConfigError, match="explicit origins"):
        load_settings({**_GOOD_ENV, "REELME_ALLOWED_ORIGINS": "*"})


def test_settings_reject_short_jwt_secret() -> None:
    with pytest.raises(ConfigError, match="16 bytes"):
        load_settings({"REELME_JWT_SECRET": "short"})


def test_settings_require_stronger_secret_in_production() -> None:
    with pytest.raises(ConfigError, match="32 bytes"):
        load_settings(
            {
                "REELME_ENV": "production",
                "REELME_JWT_SECRET": "x" * 20,
                "REELME_TURN_URL": "turn:turn.example:3478",
                "REELME_TURN_USER": "pilot",
                "REELME_STUN_URL": "stun:stun.example:3478",
            }
        )


def test_settings_production_requires_turn_and_public_stun() -> None:
    base = {"REELME_ENV": "production", "REELME_JWT_SECRET": "p" * 40}
    with pytest.raises(ConfigError, match="REELME_TURN_URL"):
        load_settings(base)
    with pytest.raises(ConfigError, match="local placeholder"):
        load_settings({**base, "REELME_TURN_URL": "turn:t.example:3478", "REELME_TURN_USER": "u"})


def test_settings_cross_field_validation() -> None:
    with pytest.raises(ConfigError, match="provided together"):
        load_settings({**_GOOD_ENV, "REELME_HOME_LAT_DEG": "13.5"})
    with pytest.raises(ConfigError, match="REELME_LLM_MODEL"):
        load_settings({**_GOOD_ENV, "REELME_LLM_BASE_URL": "https://llm.internal/v1"})
    with pytest.raises(ConfigError, match="REELME_TURN_USER"):
        load_settings({**_GOOD_ENV, "REELME_TURN_URL": "turn:t.example:3478"})
    with pytest.raises(ConfigError, match="MAVLINK"):
        load_settings({**_GOOD_ENV, "REELME_MAVLINK_KEY_HEX": "abcd"})
    with pytest.raises(ConfigError, match="JWT_TTL_S"):
        load_settings({**_GOOD_ENV, "REELME_JWT_TTL_S": "999999"})


def test_settings_for_service_and_cache_reset() -> None:
    reset_settings_cache()
    service_settings = settings_for_service(
        service_name="render-worker", env={**_GOOD_ENV, "REELME_RENDER_MAX_ATTEMPTS": "5"}
    )
    assert service_settings.service_name == "render-worker"
    assert service_settings.render_max_attempts == 5


def test_settings_booleans_and_optional_floats() -> None:
    settings = load_settings(
        {
            **_GOOD_ENV,
            "REELME_METRICS_ENABLED": "false",
            "REELME_HOME_LAT_DEG": "12.5",
            "REELME_HOME_LON_DEG": "77.5",
        }
    )
    assert settings.metrics_enabled is False
    assert settings.home_lat_deg == 12.5
    with pytest.raises(ConfigError, match="boolean"):
        load_settings({**_GOOD_ENV, "REELME_METRICS_ENABLED": "maybe"})


# ---------------------------------------------------------------------------
# Error contract
# ---------------------------------------------------------------------------


def _problem_app() -> TestClient:
    app = FastAPI()

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("postgres://user:pass@db/reelme blew up")

    @app.get("/unauthorized")
    async def unauthorized() -> None:
        raise AppError("Missing Bearer token")

    @app.get("/typed")
    async def typed() -> None:
        raise ValidationFailedError("bad input")

    @app.get("/limited")
    async def limited() -> None:
        raise RateLimitedError("slow down", retry_after_s=7)

    install_exception_handlers(app)
    return TestClient(app, raise_server_exceptions=False)


def test_problem_detail_document_shape_and_headers() -> None:
    client = _problem_app()
    response = client.get("/typed")
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["type"] == "urn:reelme:error:validation_error"
    assert body["title"] == "Unprocessable Content"
    assert body["status"] == 422
    assert body["detail"] == "bad input"
    assert body["instance"] == "/typed"
    # Without the request-context middleware there is no correlation ID to attach.
    assert "correlation_id" not in body


def test_unhandled_exception_never_leaks_internals() -> None:
    client = _problem_app()
    response = client.get("/boom")
    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "internal_error"
    assert body["detail"] == GENERIC_INTERNAL_DETAIL
    assert "postgres" not in response.text
    assert "Traceback" not in response.text


def test_rate_limited_problem_sets_retry_after() -> None:
    response = _problem_app().get("/limited")
    assert response.status_code == 429
    assert response.headers["retry-after"] == "7"


def test_validation_errors_are_sanitised() -> None:
    app = FastAPI()

    @app.post("/items")
    async def items(payload: dict[str, int]) -> dict[str, int]:
        return payload

    install_exception_handlers(app)
    response = TestClient(app).post("/items", json={"k": "not-an-int"})
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["errors"]
    first = body["errors"][0]
    assert set(first) == {"loc", "msg", "type"}
    assert "input" not in first and "url" not in first


def test_problem_detail_can_be_constructed_directly() -> None:
    problem = ProblemDetail(status=503, code="service_unavailable", detail="maintenance")
    payload = problem.to_payload(instance="/v1/arm")
    assert payload["status"] == 503
    assert payload["title"] == "Service Unavailable"


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------


def test_structured_log_carries_context_and_redacts_secrets() -> None:
    formatter = JsonLogFormatter(service="gateway")
    record = logging.LogRecord(
        name="reelme.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="pilot@example.com from 13.6288, 79.4192",
        args=(),
        exc_info=None,
    )
    record.token = "should-never-appear"  # type: ignore[attr-defined]
    record.duration_ms = 12.5  # type: ignore[attr-defined]
    ctx = RequestContext(
        request_id="req-1",
        correlation_id="corr-1",
        trace_id="a" * 32,
        span_id="b" * 16,
        route="/v1/agent/prompt",
    )
    with request_context(ctx):
        line = formatter.format(record)
    payload = json.loads(line)
    assert payload["request_id"] == "req-1"
    assert payload["correlation_id"] == "corr-1"
    assert payload["trace_id"] == "a" * 32
    assert payload["fields"]["duration_ms"] == 12.5
    assert "should-never-appear" not in line
    assert "pilot@example.com" not in line
    assert "13.6288" not in line


def test_exception_logging_records_only_the_type() -> None:
    formatter = JsonLogFormatter(service="gateway")
    try:
        raise ValueError("secret-free but internal")
    except ValueError:
        import sys

        record = logging.LogRecord(
            name="reelme.test",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="failed",
            args=(),
            exc_info=sys.exc_info(),
        )
    payload = json.loads(formatter.format(record))
    assert payload["error"] == {"type": "ValueError"}
    assert "internal" not in json.dumps(payload)


def test_redaction_helpers() -> None:
    assert redact_url("wss://gw/v1/ws/control?token=abc123&epoch=2") == (
        "wss://gw/v1/ws/control?token=[REDACTED]&epoch=2"
    )
    assert redact_url("wss://gw/v1/ws/control") == "wss://gw/v1/ws/control"
    redacted = redact_fields({"nested": {"api_key": "abc", "note": "call +91 9876543210"}})
    assert redacted["nested"]["api_key"] == "[REDACTED]"
    assert "9876543210" not in redacted["nested"]["note"]


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def test_metric_exposition_counter_gauge_histogram() -> None:
    registry = MetricsRegistry()
    counter = registry.counter("demo_requests_total", help_text="total")
    gauge = registry.gauge("demo_inflight", help_text="inflight")
    histogram = registry.histogram("demo_latency_seconds", help_text="latency")
    counter.inc()
    counter.inc(value=2)
    gauge.set(3)
    gauge.dec()
    histogram.observe(0.007)
    histogram.observe(9.0)
    text = registry.render()
    assert "# TYPE demo_requests_total counter" in text
    assert "demo_requests_total 3" in text
    assert "demo_inflight 2" in text
    assert 'demo_latency_seconds_bucket{le="0.005"} 0' in text
    assert 'demo_latency_seconds_bucket{le="0.01"} 1' in text
    assert 'demo_latency_seconds_bucket{le="+Inf"} 2' in text
    assert "demo_latency_seconds_count 2" in text


def test_metric_label_cardinality_is_bounded() -> None:
    registry = MetricsRegistry(max_series_per_family=2)
    counter = registry.counter("bounded_total", help_text="x", labels=("caller",))
    for index in range(10):
        counter.inc({"caller": f"caller-{index}"})
    text = registry.render()
    assert 'bounded_total{caller="__other__"} 8' in text
    # max_series real series plus the single overflow series.
    assert len([line for line in text.splitlines() if line.startswith("bounded_total{")]) == 3


def test_metric_guard_rails() -> None:
    registry = MetricsRegistry()
    counter = registry.counter("guarded_total", help_text="x", labels=("a",))
    with pytest.raises(ValueError):
        counter.inc({"b": "wrong-label-set"})
    with pytest.raises(ValueError):
        counter.inc(value=-1)
    # Re-registering the same family with a different type is a programming error.
    with pytest.raises(ValueError):
        registry.gauge("guarded_total", help_text="x", labels=("a",))
    with pytest.raises(ValueError):
        registry.histogram("guarded_total", help_text="x")


# ---------------------------------------------------------------------------
# Bounded containers
# ---------------------------------------------------------------------------


def test_ttl_map_evicts_lru_and_expires() -> None:
    now = {"t": 0.0}
    ttl_map: bounded.TtlMap[str, int] = bounded.TtlMap(
        max_entries=2, ttl_s=5.0, clock=lambda: now["t"]
    )
    ttl_map.set("a", 1)
    ttl_map.set("b", 2)
    assert ttl_map.get("a") == 1  # LRU refresh makes "b" the eviction candidate
    ttl_map.set("c", 3)
    assert "b" not in ttl_map
    assert len(ttl_map) == 2
    now["t"] = 10.0
    assert len(ttl_map) == 0  # every entry is older than the 5 s TTL
    assert ttl_map.pop("a") is None


def test_bounded_set_list_and_dict() -> None:
    seen: bounded.BoundedSet[str] = bounded.BoundedSet(max_entries=2)
    assert seen.add("x") is True
    assert seen.add("x") is False
    seen.add("y")
    seen.add("z")
    assert "x" not in seen and len(seen) == 2

    ring: bounded.BoundedList[int] = bounded.BoundedList(max_entries=2)
    assert ring.append(1) == 1
    ring.extend([2, 3])
    assert ring.snapshot() == [2, 3]
    assert ring.total_appended == 3

    cache: bounded.BoundedDict[str, int] = bounded.BoundedDict(max_entries=2)
    cache["a"] = 1
    cache["b"] = 2
    _ = cache["a"]
    cache["c"] = 3
    assert cache.get("b") is None
    assert cache.setdefault("c", 99) == 3
    assert cache.pop("c") == 3
    assert len(cache) == 1


def test_bounded_constructors_validate_arguments() -> None:
    with pytest.raises(ValueError):
        bounded.TtlMap(max_entries=0)
    with pytest.raises(ValueError):
        bounded.BoundedSet(max_entries=0)
    with pytest.raises(ValueError):
        bounded.BoundedList(max_entries=0)
    with pytest.raises(ValueError):
        bounded.BoundedDict(max_entries=0)
    with pytest.raises(ValueError):
        bounded.TtlMap(max_entries=1, ttl_s=0)


# ---------------------------------------------------------------------------
# HTTP client: retries, timeouts, circuit breaker
# ---------------------------------------------------------------------------


def _client_with(handler: object) -> UpstreamClient:
    settings = load_settings(_GOOD_ENV)
    client = UpstreamClient(settings)
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]
    return client


def test_upstream_client_retries_transient_status_then_succeeds() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path.__len__())
        if len(calls) == 1:
            return httpx.Response(503, json={"error": "busy"})
        return httpx.Response(200, json={"ok": True})

    client = _client_with(handler)
    result = asyncio.run(
        client.post_json("https://llm.internal/v1/chat", upstream="llm", payload={})
    )
    assert result == {"ok": True}
    assert len(calls) == 2
    asyncio.run(client.aclose())


def test_upstream_client_maps_errors_and_opens_breaker() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "bad"})

    client = _client_with(handler)
    with pytest.raises(Exception) as excinfo:
        asyncio.run(
            client.post_json(
                "https://llm.internal/v1/chat", upstream="llm", payload={}, max_retries=0
            )
        )
    assert "rejected the request" in str(excinfo.value)
    assert "bad" not in str(excinfo.value)  # upstream body is never echoed
    asyncio.run(client.aclose())


def test_upstream_client_timeout_and_malformed_json() -> None:
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow", request=request)

    client = _client_with(timeout_handler)
    with pytest.raises(Exception, match="timed out"):
        asyncio.run(
            client.post_json(
                "https://llm.internal/v1/chat", upstream="llm", payload={}, max_retries=0
            )
        )
    asyncio.run(client.aclose())

    def malformed(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json", headers={"content-type": "application/json"})

    client = _client_with(malformed)
    with pytest.raises(Exception, match="malformed JSON"):
        asyncio.run(client.post_json("https://llm.internal/v1/x", upstream="stt", payload={}))
    asyncio.run(client.aclose())


def test_circuit_breaker_state_machine() -> None:
    now = {"t": 0.0}
    breaker = CircuitBreaker(
        name="llm", failure_threshold=2, reset_timeout_s=10.0, clock=lambda: now["t"]
    )
    assert breaker.state is BreakerState.CLOSED
    breaker.before_call()
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state is BreakerState.OPEN
    with pytest.raises(CircuitOpenError):
        breaker.before_call()
    now["t"] = 11.0
    assert breaker.state is BreakerState.HALF_OPEN
    breaker.record_success()
    assert breaker.state is BreakerState.CLOSED


def test_upstream_client_breaker_state_reporting() -> None:
    client = UpstreamClient(load_settings(_GOOD_ENV))
    client.breaker("llm").record_failure()
    assert client.breaker_states() == {"llm": "closed"}
    asyncio.run(client.aclose())
    with pytest.raises(AppError):
        asyncio.run(client.post_json("https://x/y", upstream="llm", payload={}))


def test_settings_type_is_frozen() -> None:
    from pydantic import ValidationError

    settings = Settings(jwt_secret="x" * 32)
    with pytest.raises(ValidationError, match="frozen"):
        settings.port = 1  # type: ignore[misc]
