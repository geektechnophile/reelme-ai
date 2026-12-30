"""Gateway runtime container: the single mutable object shared by every route.

Previously this dataclass lived inside ``app.py`` next to the routing code, which made the
module a god module and made the runtime impossible to construct in isolation. It now sits
in its own module so routers, dependencies and tests can depend on the type without
importing the application factory.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from reliability_kit.otel import OtelRuntime

from drone_contracts import SubjectSelection
from services.gateway.auth import ControlLeaseManager, RateLimiter, ReplayGuard
from services.gateway.clients import SttClient
from services.gateway.metrics import GatewayMetrics
from services.gateway.ports import CompanionPort
from services.gateway.preflight import PreflightGate
from services.gateway.webrtc.signaling import WebRtcSignalingHub
from services.platform.http import UpstreamClient
from services.platform.settings import Settings


@dataclass
class GatewayRuntime:
    """Mutable per-process gateway state (leases, counters, selected subject, wiring)."""

    settings: Settings
    jwt_secret: bytes
    leases: ControlLeaseManager
    replay: ReplayGuard
    rate_limit: RateLimiter
    preflight: PreflightGate
    signaling: WebRtcSignalingHub
    companion: CompanionPort
    stt_client: SttClient
    metrics: GatewayMetrics
    http: UpstreamClient
    otel: OtelRuntime | None = None
    started_monotonic_s: float = field(default_factory=time.monotonic)
    last_heartbeat_ns: int = 0
    armed: bool = False
    selected_subject: SubjectSelection | None = None
    last_plan_action: str | None = None
    requests_total: int = 0
    shutting_down: bool = False

    def uptime_s(self) -> float:
        return max(0.0, time.monotonic() - self.started_monotonic_s)
