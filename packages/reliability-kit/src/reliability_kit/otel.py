"""Native OpenTelemetry SDK bridge (misalignment #5).

The platform previously had *no* ``opentelemetry`` import anywhere: traces were a hand-rolled
``trace_id``/``span_id`` string pair, metrics were a bespoke registry, and logs were a custom
formatter. That is fine for a demo and wrong for production — no collector, no batching, no
W3C propagation that any other service can read, no vendor-neutral export.

This module is the single place that talks to the SDK:

* :func:`configure_otel` installs a TracerProvider/MeterProvider (OTLP/HTTP by default,
  console or no-op by choice) and returns a :class:`OtelRuntime` handle so the caller can
  flush and shut down on SIGTERM — no exporter thread is left running.
* :class:`OtelRuntime` exposes ``tracer``/``meter`` plus the process resource.
* :func:`instrument_fastapi` wires ASGI server spans + the request counter/histogram, and
  :func:`current_traceparent` emits the W3C header from the *active* SDK span so our
  hand-rolled propagation and real traces never disagree.

Design rule: importing this module must never require the SDK at runtime — the kit's
``otel`` extra is optional and every call degrades to a documented no-op.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

_NOOP_TRACEPARENT: Final[str] = ""

try:  # pragma: no cover - import guard
    from opentelemetry import metrics as _metrics
    from opentelemetry import trace as _trace
    from opentelemetry.sdk.metrics import MeterProvider as _SdkMeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader as _MetricReader
    from opentelemetry.sdk.resources import Resource as _Resource
    from opentelemetry.sdk.trace import TracerProvider as _SdkTracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor as _BatchSpanProcessor
    from opentelemetry.sdk.trace.export import ConsoleSpanExporter as _ConsoleSpanExporter
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor as _SimpleSpanProcessor

    _SDK_AVAILABLE = True
except ModuleNotFoundError:  # pragma: no cover - exercised by the no-sdk test
    _SDK_AVAILABLE = False


@dataclass(frozen=True, slots=True)
class OtelConfig:
    """Validated OTel settings (env-parsed by :meth:`from_env`)."""

    service_name: str = "reelme"
    service_version: str = "0.0.0"
    environment: str = "local"
    endpoint: str = ""
    protocol: str = "otlp_http"
    sample_ratio: float = 1.0
    export_interval_ms: int = 5_000

    def __post_init__(self) -> None:
        if not 0.0 <= self.sample_ratio <= 1.0:
            raise ValueError("sample_ratio must be within [0, 1]")
        if self.export_interval_ms < 100:
            raise ValueError("export_interval_ms must be >= 100")
        if self.protocol not in {"otlp_http", "console", "none"}:
            raise ValueError("protocol must be one of otlp_http, console, none")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> OtelConfig:
        source = os.environ if env is None else env
        endpoint = source.get("OTEL_EXPORTER_OTLP_ENDPOINT", "")
        # No endpoint and no explicit protocol means "do not export": local runs and the test
        # suite must not spam a missing collector with failed exports.
        protocol = source.get("OTEL_EXPORTER_PROTOCOL") or ("otlp_http" if endpoint else "none")
        return cls(
            service_name=source.get("OTEL_SERVICE_NAME", "reelme"),
            service_version=source.get("OTEL_SERVICE_VERSION", "0.0.0"),
            environment=source.get("REELME_ENV", "local"),
            endpoint=endpoint,
            protocol=protocol,
            sample_ratio=float(source.get("OTEL_TRACES_SAMPLE_RATIO", "1.0")),
            export_interval_ms=int(source.get("OTEL_METRIC_EXPORT_INTERVAL_MS", "5000")),
        )


@dataclass(slots=True)
class OtelRuntime:
    """Handle over the configured providers, so shutdown is explicit and testable."""

    config: OtelConfig
    enabled: bool
    tracer_provider: Any = None
    meter_provider: Any = None

    def tracer(self, name: str) -> Any:
        if not self.enabled:  # pragma: no cover - no-op path
            return _NoopTracer()
        return _trace.get_tracer(name, self.config.service_version)

    def meter(self, name: str) -> Any:
        if not self.enabled:  # pragma: no cover - no-op path
            return _NoopMeter()
        return _metrics.get_meter(name, self.config.service_version)

    def shutdown(self) -> None:
        """Flush then shut down. Must be idempotent and never raise during SIGTERM."""
        if self.tracer_provider is not None:
            with contextlib.suppress(Exception):
                self.tracer_provider.shutdown()
            self.tracer_provider = None
        if self.meter_provider is not None:
            with contextlib.suppress(Exception):
                self.meter_provider.shutdown()
            self.meter_provider = None


class _NoopSpan:
    def __enter__(self) -> _NoopSpan:
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None

    def set_attribute(self, *_args: object, **_kwargs: object) -> None:
        return None

    def record_exception(self, *_args: object, **_kwargs: object) -> None:
        return None

    def set_status(self, *_args: object, **_kwargs: object) -> None:
        return None


class _NoopTracer:
    def start_as_current_span(self, _name: str, **_kwargs: object) -> _NoopSpan:
        return _NoopSpan()

    def start_span(self, _name: str, **_kwargs: object) -> _NoopSpan:
        return _NoopSpan()


class _NoopInstrument:
    def add(self, *_args: object, **_kwargs: object) -> None:
        return None

    def record(self, *_args: object, **_kwargs: object) -> None:
        return None


class _NoopMeter:
    def create_counter(self, *_args: object, **_kwargs: object) -> _NoopInstrument:
        return _NoopInstrument()

    def create_histogram(self, *_args: object, **_kwargs: object) -> _NoopInstrument:
        return _NoopInstrument()

    def create_up_down_counter(self, *_args: object, **_kwargs: object) -> _NoopInstrument:
        return _NoopInstrument()


def configure_otel(config: OtelConfig) -> OtelRuntime:
    """Install global providers. ``protocol='none'`` yields a no-op runtime (tests/local)."""
    if not _SDK_AVAILABLE or config.protocol == "none":
        return OtelRuntime(config=config, enabled=False)

    resource = _Resource.create(
        {
            "service.name": config.service_name,
            "service.version": config.service_version,
            "deployment.environment": config.environment,
        }
    )
    tracer_provider = _SdkTracerProvider(resource=resource)
    if config.protocol == "console":
        tracer_provider.add_span_processor(_SimpleSpanProcessor(_ConsoleSpanExporter()))
    else:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
            OTLPSpanExporter,
        )

        tracer_provider.add_span_processor(_BatchSpanProcessor(OTLPSpanExporter(endpoint=config.endpoint or None)))

    meter_provider = _SdkMeterProvider(
        resource=resource,
        metric_readers=_metric_readers(config),
    )
    _trace.set_tracer_provider(tracer_provider)
    _metrics.set_meter_provider(meter_provider)
    return OtelRuntime(
        config=config, enabled=True, tracer_provider=tracer_provider, meter_provider=meter_provider
    )


def _metric_readers(config: OtelConfig) -> list[Any]:
    """One periodic reader per configured backend; console and OTLP share the interval."""
    readers: list[Any] = []
    if config.protocol == "console":
        from opentelemetry.sdk.metrics.export import ConsoleMetricExporter

        readers.append(
            _MetricReader(
                ConsoleMetricExporter(), export_interval_millis=config.export_interval_ms
            )
        )
        return readers
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter

    readers.append(
        _MetricReader(
            OTLPMetricExporter(endpoint=config.endpoint or None),
            export_interval_millis=config.export_interval_ms,
        )
    )
    return readers


def current_traceparent() -> str:
    """W3C ``traceparent`` from the *active* SDK span (empty when there is none)."""
    if not _SDK_AVAILABLE:  # pragma: no cover - no-sdk path
        return _NOOP_TRACEPARENT
    span = _trace.get_current_span()
    context = span.get_span_context()
    if not context.is_valid:
        return _NOOP_TRACEPARENT
    return f"00-{context.trace_id:032x}-{context.span_id:016x}-01"


def instrument_fastapi(app: object, runtime: OtelRuntime) -> None:
    """Add ASGI server spans to a FastAPI/Starlette app (no-op without the SDK)."""
    if not runtime.enabled:  # pragma: no cover - no-op path
        return
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(app)  # type: ignore[arg-type]


def http_server_metrics(runtime: OtelRuntime, name: str = "reelme.http") -> dict[str, Any]:
    """Standard RED metrics for an HTTP surface (replaces the bespoke counter names)."""
    meter = runtime.meter(name)
    return {
        "requests": meter.create_counter(
            "http.server.request.count", description="HTTP requests handled"
        ),
        "duration": meter.create_histogram(
            "http.server.request.duration", unit="ms", description="HTTP request latency"
        ),
        "inflight": meter.create_up_down_counter(
            "http.server.request.inflight", description="Requests currently in flight"
        ),
    }
