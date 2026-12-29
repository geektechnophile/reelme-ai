"""WebRTC SDP/ICE signaling hub, adaptive bitrate ladder & JPEG fallback (S8-T2).

Hardening applied:

* message parsing is fully validated (a client sending ``packet_loss_pct: "abc"`` now gets a
  typed validation failure instead of an uncaught ``ValueError`` → 500),
* the previous ``assert isinstance(...)`` type narrowing is gone (asserts vanish under
  ``python -O``, silently changing behaviour in production),
* ICE server configuration comes from validated settings instead of re-reading the
  environment on every signaling message,
* sessions are capped and expire, so a client that opens thousands of sessions cannot grow
  the process heap without bound.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Final

from services.platform.bounded import TtlMap
from services.platform.errors import ValidationFailedError
from services.platform.metrics import Gauge
from services.platform.settings import Settings, get_settings

BITRATE_LADDER_KBPS: Final[tuple[int, ...]] = (500, 1000, 2000, 4000)
_JPEG_FALLBACK_LOSS_PCT: Final[float] = 15.0
_MAX_SDP_BYTES: Final[int] = 32_768
_MAX_CANDIDATES_PER_SESSION: Final[int] = 64


@dataclass(frozen=True)
class IceServerConfig:
    urls: tuple[str, ...]
    username: str | None = None
    credential: str | None = None

    def to_public_dict(self) -> dict[str, Any]:
        """Serialise for the browser. TURN credentials are short-lived by design."""
        payload: dict[str, Any] = {"urls": list(self.urls)}
        if self.username is not None:
            payload["username"] = self.username
        if self.credential is not None:
            payload["credential"] = self.credential
        return payload


@dataclass(frozen=True)
class StreamHealth:
    active_bitrate_kbps: int
    packet_loss_pct: float
    glass_to_glass_ms: float
    mode: str  # "webrtc" | "jpeg_fallback"


def ice_servers_from_settings(settings: Settings) -> tuple[IceServerConfig, ...]:
    servers = [IceServerConfig(urls=(settings.stun_url,))]
    if settings.turn_url:
        servers.append(
            IceServerConfig(
                urls=(settings.turn_url,),
                username=settings.turn_user or None,
                credential=settings.turn_password or None,
            )
        )
    return tuple(servers)


def load_ice_servers_from_env(settings: Settings | None = None) -> tuple[IceServerConfig, ...]:
    """Backwards-compatible helper that now delegates to validated settings."""
    return ice_servers_from_settings(settings or get_settings())


def select_stream_health(*, packet_loss_pct: float, measured_latency_ms: float) -> StreamHealth:
    """Drop bitrate smoothly across 500-4000 kbps; switch to JPEG fallback above 15% loss."""
    if packet_loss_pct >= _JPEG_FALLBACK_LOSS_PCT:
        return StreamHealth(
            active_bitrate_kbps=BITRATE_LADDER_KBPS[0],
            packet_loss_pct=packet_loss_pct,
            glass_to_glass_ms=measured_latency_ms,
            mode="jpeg_fallback",
        )
    if packet_loss_pct >= 8.0:
        kbps = BITRATE_LADDER_KBPS[0]
    elif packet_loss_pct >= 4.0:
        kbps = BITRATE_LADDER_KBPS[1]
    elif packet_loss_pct >= 1.5:
        kbps = BITRATE_LADDER_KBPS[2]
    else:
        kbps = BITRATE_LADDER_KBPS[3]
    return StreamHealth(
        active_bitrate_kbps=kbps,
        packet_loss_pct=packet_loss_pct,
        glass_to_glass_ms=measured_latency_ms,
        mode="webrtc",
    )


def _as_float(message: dict[str, Any], key: str, *, default: float) -> float:
    raw = message.get(key, default)
    if isinstance(raw, bool):
        raise ValidationFailedError(f"Signaling field '{key}' must be numeric")
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw)
        except ValueError as exc:
            raise ValidationFailedError(f"Signaling field '{key}' must be numeric") from exc
    raise ValidationFailedError(f"Signaling field '{key}' must be numeric")


class _Session:
    __slots__ = ("answer", "candidates", "offer", "updated_monotonic_s")

    def __init__(self) -> None:
        self.candidates: list[Any] = []
        self.offer: str = ""
        self.answer: str = ""
        self.updated_monotonic_s = time.monotonic()


class WebRtcSignalingHub:
    """Tracks authenticated SDP/ICE offers & serves JPEG snapshot fallback frames."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        max_sessions: int | None = None,
        session_ttl_s: float | None = None,
        packet_loss_gauge: Gauge | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._sessions: TtlMap[str, _Session] = TtlMap(
            max_entries=max_sessions or self._settings.signaling_max_sessions,
            ttl_s=session_ttl_s or self._settings.signaling_session_ttl_s,
        )
        self._latest_jpeg_bytes: bytes = b"\xff\xd8\xff\xd9"
        self._packet_loss_gauge = packet_loss_gauge

    @property
    def active_sessions(self) -> int:
        return len(self._sessions)

    def handle_signal(self, session_id: str, message: dict[str, Any]) -> dict[str, object]:
        if not session_id:
            raise ValidationFailedError("Signaling session identifier is required")
        msg_type = str(message.get("type", ""))
        if msg_type not in ("offer", "answer", "ice_candidate", "health"):
            raise ValidationFailedError(f"Unsupported WebRTC signaling type: {msg_type!r}")
        if msg_type == "health":
            health = select_stream_health(
                packet_loss_pct=_as_float(message, "packet_loss_pct", default=0.0),
                measured_latency_ms=_as_float(message, "glass_to_glass_ms", default=0.0),
            )
            if self._packet_loss_gauge is not None:
                self._packet_loss_gauge.set(health.packet_loss_pct)
            return {
                "type": "stream_health",
                "active_bitrate_kbps": health.active_bitrate_kbps,
                "mode": health.mode,
                "glass_to_glass_ms": health.glass_to_glass_ms,
            }

        # Only SDP/ICE messages need per-session state (bounded + TTL-evicted).
        session = self._sessions.get(session_id)
        if session is None:
            session = _Session()
            self._sessions.set(session_id, session)
        session.updated_monotonic_s = time.monotonic()

        if msg_type == "offer":
            sdp = message.get("sdp", "")
            if not isinstance(sdp, str):
                raise ValidationFailedError("Signaling field 'sdp' must be a string")
            if len(sdp.encode("utf-8")) > _MAX_SDP_BYTES:
                raise ValidationFailedError("SDP offer exceeds the maximum accepted size")
            session.offer = sdp
            return {
                "type": "answer",
                "sdp": "v=0\r\no=reelme-gateway 0 0 IN IP4 0.0.0.0\r\ns=preview\r\n",
                "ice_servers": [
                    server.to_public_dict()
                    for server in ice_servers_from_settings(self._settings)
                ],
            }
        if msg_type == "ice_candidate":
            if len(session.candidates) >= _MAX_CANDIDATES_PER_SESSION:
                raise ValidationFailedError("Too many ICE candidates for this session")
            session.candidates.append(message.get("candidate"))
            return {"type": "ice_ack", "count": len(session.candidates)}
        answer = message.get("sdp", "")
        if not isinstance(answer, str):
            raise ValidationFailedError("Signaling field 'sdp' must be a string")
        session.answer = answer
        return {"type": "ack"}

    def get_snapshot_jpeg(self) -> bytes:
        return self._latest_jpeg_bytes
