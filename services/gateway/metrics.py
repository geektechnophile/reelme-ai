"""Gateway metric families (Prometheus exposition) with names kept backward compatible.

``reelme_gateway_requests_total``, ``reelme_black_box_integrity_ok``,
``reelme_prompts_processed_total`` and ``reelme_prompts_blocked_total`` are preserved
verbatim because dashboards and the e2e contract test read them. Everything else is new
and closes gaps against ``infra/observability/prometheus_alerts.yml``, which alerts on
``reelme_gateway_control_rtt_ms_bucket`` and ``reelme_webrtc_packet_loss_pct`` — metrics
that previously did not exist.
"""

from __future__ import annotations

from dataclasses import dataclass

from services.platform.metrics import Counter, Gauge, Histogram, MetricsRegistry

_CONTROL_RTT_BUCKETS_MS: tuple[float, ...] = (5.0, 10.0, 25.0, 50.0, 100.0, 250.0, 500.0)


@dataclass(frozen=True, slots=True)
class GatewayMetrics:
    registry: MetricsRegistry
    requests_total: Counter
    request_duration_s: Histogram
    inflight_requests: Gauge
    control_rtt_ms: Histogram
    webrtc_packet_loss_pct: Gauge
    black_box_integrity_ok: Gauge
    ws_connections: Gauge
    rate_limited_total: Counter
    auth_failures_total: Counter
    prompts_processed_total: Counter
    prompts_blocked_total: Counter
    uptime_seconds: Gauge

    @classmethod
    def build(cls, registry: MetricsRegistry | None = None) -> GatewayMetrics:
        registry = registry or MetricsRegistry()
        return cls(
            registry=registry,
            requests_total=registry.counter(
                "reelme_gateway_requests_total", help_text="Total HTTP requests served."
            ),
            request_duration_s=registry.histogram(
                "reelme_gateway_request_duration_seconds",
                help_text="HTTP request latency by route/status.",
                labels=("method", "route", "status"),
            ),
            inflight_requests=registry.gauge(
                "reelme_gateway_inflight_requests", help_text="HTTP requests currently in flight."
            ),
            control_rtt_ms=registry.histogram(
                "reelme_gateway_control_rtt_ms",
                help_text="WebSocket control command acknowledgement RTT in milliseconds.",
                buckets=_CONTROL_RTT_BUCKETS_MS,
            ),
            webrtc_packet_loss_pct=registry.gauge(
                "reelme_webrtc_packet_loss_pct",
                help_text="Last reported WebRTC packet loss percentage.",
            ),
            black_box_integrity_ok=registry.gauge(
                "reelme_black_box_integrity_ok",
                help_text="1 when the hash-chained black-box ledger verifies cleanly.",
            ),
            ws_connections=registry.gauge(
                "reelme_gateway_ws_connections",
                help_text="Open control/telemetry/signaling WebSocket connections.",
            ),
            rate_limited_total=registry.counter(
                "reelme_gateway_rate_limited_total",
                help_text="Requests rejected by the per-caller rate limiter.",
            ),
            auth_failures_total=registry.counter(
                "reelme_gateway_auth_failures_total",
                help_text="Requests rejected because of missing/invalid credentials.",
            ),
            prompts_processed_total=registry.counter(
                "reelme_prompts_processed_total",
                help_text="Prompts processed by the companion runtime.",
            ),
            prompts_blocked_total=registry.counter(
                "reelme_prompts_blocked_total",
                help_text="Prompts blocked by guardrails or prompt-injection defence.",
            ),
            uptime_seconds=registry.gauge(
                "reelme_gateway_uptime_seconds",
                help_text="Seconds since the gateway finished starting up.",
            ),
        )

    def observe_request(
        self, *, method: str, route: str, status: int, duration_s: float
    ) -> None:
        self.requests_total.inc()
        self.request_duration_s.observe(
            duration_s,
            {"method": method.upper(), "route": route, "status": str(status)},
        )
