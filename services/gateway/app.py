"""Composition root for the hardened FastAPI /v1/ Real-Time Gateway.

This module is intentionally thin: it validates configuration, constructs the runtime
container, installs cross-cutting middleware/handlers and mounts the routers. All route
behaviour lives in :mod:`services.gateway.routes`, authentication in
:mod:`services.gateway.deps`, and cross-cutting production concerns in
:mod:`services.platform`.

External behaviour is unchanged: the same ``/v1/`` paths, payloads, status codes and the
``(app, runtime)`` return contract. Additions are limited to ``/healthz``, ``/readyz`` and
a handful of response headers.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Final

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from reliability_kit.otel import OtelConfig, configure_otel, instrument_fastapi

from services.companion.runtime import CompanionRuntime
from services.gateway.auth import ControlLeaseManager, RateLimiter, ReplayGuard
from services.gateway.clients import (
    SttClient,
    create_llm_provider_from_env,
    create_stt_client_from_env,
)
from services.gateway.metrics import GatewayMetrics
from services.gateway.preflight import PreflightGate
from services.gateway.routes import agent, auth, control, health, preflight, ws
from services.gateway.state import GatewayRuntime
from services.gateway.webrtc.signaling import WebRtcSignalingHub
from services.platform.errors import install_exception_handlers
from services.platform.http import UpstreamClient
from services.platform.logging import configure_logging, get_logger
from services.platform.metrics import MetricsRegistry
from services.platform.middleware import (
    BodySizeLimitMiddleware,
    RequestContextMiddleware,
    RequestHooks,
    RequestTimeoutMiddleware,
)
from services.platform.settings import MIN_JWT_SECRET_BYTES_LOCAL, Settings, get_settings

GATEWAY_VERSION: Final[str] = "1.2.0"
_WILDCARD_ORIGIN: Final[str] = "*"


class GatewayRequestHooks(RequestHooks):
    """Feeds the request metric families from the ASGI middleware."""

    __slots__ = ("_metrics", "_runtime")

    def __init__(self, metrics: GatewayMetrics) -> None:
        self._metrics = metrics
        self._runtime: GatewayRuntime | None = None

    def bind(self, runtime: GatewayRuntime) -> None:
        self._runtime = runtime

    def on_request_start(self) -> None:
        self._metrics.inflight_requests.inc()

    def on_request_end(
        self, *, method: str, route: str, status: int, duration_s: float
    ) -> None:
        self._metrics.inflight_requests.dec()
        self._metrics.observe_request(
            method=method, route=route, status=status, duration_s=duration_s
        )
        if self._runtime is not None:
            self._runtime.requests_total += 1


def _resolve_settings(
    settings: Settings | None,
    *,
    allowed_origins: tuple[str, ...] | None,
    rate_limit_per_s: int | None,
) -> Settings:
    resolved = settings or get_settings()
    updates: dict[str, Any] = {}
    if allowed_origins is not None:
        cleaned = tuple(origin.strip() for origin in allowed_origins if origin.strip())
        if _WILDCARD_ORIGIN in cleaned:
            raise ValueError(
                "allowed_origins cannot contain '*' while credentialed CORS is enabled"
            )
        updates["allowed_origins"] = cleaned or resolved.allowed_origins
    if rate_limit_per_s is not None:
        if rate_limit_per_s <= 0:
            raise ValueError("rate_limit_per_s must be positive")
        updates["rate_limit_per_s"] = rate_limit_per_s
    return resolved.model_copy(update=updates) if updates else resolved


def _resolve_secret(explicit: bytes | None, settings: Settings) -> bytes:
    secret = explicit if explicit is not None else settings.jwt_secret_bytes
    if len(secret) < MIN_JWT_SECRET_BYTES_LOCAL:
        raise ValueError(
            f"Gateway jwt_secret must be >= {MIN_JWT_SECRET_BYTES_LOCAL} bytes "
            "(set REELME_JWT_SECRET)"
        )
    return secret


def create_gateway_app(
    *,
    jwt_secret: bytes | None = None,
    allowed_origins: tuple[str, ...] | None = None,
    rate_limit_per_s: int | None = None,
    companion: CompanionRuntime | None = None,
    stt_client: SttClient | None = None,
    settings: Settings | None = None,
    metrics_registry: MetricsRegistry | None = None,
) -> tuple[FastAPI, GatewayRuntime]:
    """Build the gateway application and its runtime container."""
    resolved = _resolve_settings(
        settings, allowed_origins=allowed_origins, rate_limit_per_s=rate_limit_per_s
    )
    secret = _resolve_secret(jwt_secret, resolved)
    configure_logging(
        level=resolved.log_level,
        log_format=resolved.log_format,
        service=resolved.service_name,
    )
    log = get_logger("gateway")

    metrics = GatewayMetrics.build(metrics_registry)
    # Native OTel instrumentation (misalignment #5): opt-in via OTEL_EXPORTER_* env vars, a
    # documented no-op otherwise so local runs and the suite never chase a missing collector.
    otel = configure_otel(OtelConfig.from_env())
    http_client = UpstreamClient(resolved)
    wired_companion = companion or CompanionRuntime(
        llm_provider=create_llm_provider_from_env(resolved, http=http_client),
        settings=resolved,
    )
    wired_stt = stt_client or create_stt_client_from_env(resolved, http=http_client)

    runtime = GatewayRuntime(
        otel=otel,
        settings=resolved,
        jwt_secret=secret,
        leases=ControlLeaseManager(max_audit_entries=resolved.lease_audit_max_entries),
        replay=ReplayGuard(
            max_nonces=resolved.replay_nonce_max_entries,
            max_sessions=resolved.rate_limit_max_keys,
        ),
        rate_limit=RateLimiter(
            max_requests=resolved.rate_limit_per_s,
            window_s=1.0,
            max_keys=resolved.rate_limit_max_keys,
        ),
        preflight=PreflightGate(),
        signaling=WebRtcSignalingHub(
            settings=resolved, packet_loss_gauge=metrics.webrtc_packet_loss_pct
        ),
        companion=wired_companion,
        stt_client=wired_stt,
        metrics=metrics,
        http=http_client,
    )

    hooks = GatewayRequestHooks(metrics)
    hooks.bind(runtime)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        log.info("gateway_started", extra={"event": "gateway_started"})
        try:
            yield
        finally:
            runtime.shutting_down = True
            await http_client.aclose()
            await wired_companion.aclose()
            log.info("gateway_stopped", extra={"event": "gateway_stopped"})

    app = FastAPI(
        title="drone-reel-me Real-Time Gateway",
        version=GATEWAY_VERSION,
        lifespan=lifespan,
        docs_url=None if resolved.is_production else "/docs",
        redoc_url=None if resolved.is_production else "/redoc",
        openapi_url=None if resolved.is_production else "/openapi.json",
    )
    app.state.runtime = runtime
    app.state.settings = resolved

    # Starlette applies middleware in reverse registration order: the last one added is the
    # outermost. Request context must wrap everything (so logs/metrics cover CORS
    # preflights and rejections), and the body limit must run before the app reads a body.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved.allowed_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "traceparent",
            "X-Request-ID",
            "X-Correlation-ID",
        ],
        expose_headers=["X-Request-ID", "X-Correlation-ID", "traceparent"],
        max_age=600,
    )
    app.add_middleware(
        BodySizeLimitMiddleware,
        max_bytes=resolved.max_payload_bytes,
        overrides={"/v1/stt/transcribe": resolved.stt_max_audio_b64_chars},
    )
    app.add_middleware(RequestTimeoutMiddleware, timeout_s=resolved.request_timeout_s)
    instrument_fastapi(app, otel)
    app.add_middleware(RequestContextMiddleware, hooks=hooks)

    install_exception_handlers(app)

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(preflight.router)
    app.include_router(control.router)
    app.include_router(agent.router)
    app.include_router(ws.router)

    return app, runtime
