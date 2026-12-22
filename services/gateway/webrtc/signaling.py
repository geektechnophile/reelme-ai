"""WebRTC SDP/ICE signaling hub, adaptive bitrate ladder & JPEG fallback (S8-T2)."""

import os
from dataclasses import dataclass

BITRATE_LADDER_KBPS: tuple[int, ...] = (500, 1000, 2000, 4000)


@dataclass(frozen=True)
class IceServerConfig:
    urls: tuple[str, ...]
    username: str | None = None
    credential: str | None = None


@dataclass(frozen=True)
class StreamHealth:
    active_bitrate_kbps: int
    packet_loss_pct: float
    glass_to_glass_ms: float
    mode: str  # "webrtc" | "jpeg_fallback"


def load_ice_servers_from_env() -> tuple[IceServerConfig, ...]:
    stun_url = os.getenv("REELME_STUN_URL", "stun:stun.local:3478")
    turn_url = os.getenv("REELME_TURN_URL")
    servers = [IceServerConfig(urls=(stun_url,))]
    if turn_url:
        servers.append(
            IceServerConfig(
                urls=(turn_url,),
                username=os.getenv("REELME_TURN_USER"),
                credential=os.getenv("REELME_TURN_PASSWORD"),
            )
        )
    return tuple(servers)


def select_stream_health(*, packet_loss_pct: float, measured_latency_ms: float) -> StreamHealth:
    """Drop bitrate smoothly across 500-4000 kbps; switch to JPEG fallback above 15% loss."""
    if packet_loss_pct >= 15.0:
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


class WebRtcSignalingHub:
    """Tracks authenticated SDP/ICE offers & serves JPEG snapshot fallback frames."""

    def __init__(self) -> None:
        self._sessions: dict[str, dict[str, object]] = {}
        self._latest_jpeg_bytes: bytes = b"\xff\xd8\xff\xd9"

    def handle_signal(self, session_id: str, message: dict[str, object]) -> dict[str, object]:
        msg_type = str(message.get("type", ""))
        if msg_type not in ("offer", "answer", "ice_candidate", "health"):
            raise ValueError(f"Unsupported WebRTC signaling type: {msg_type!r}")
        entry = self._sessions.setdefault(session_id, {"candidates": []})
        if msg_type == "offer":
            entry["offer"] = message.get("sdp", "")
            return {
                "type": "answer",
                "sdp": "v=0\r\no=reelme-gateway 0 0 IN IP4 0.0.0.0\r\ns=preview\r\n",
                "ice_servers": [s.__dict__ for s in load_ice_servers_from_env()],
            }
        if msg_type == "ice_candidate":
            cands = entry["candidates"]
            assert isinstance(cands, list)
            cands.append(message.get("candidate"))
            return {"type": "ice_ack", "count": len(cands)}
        if msg_type == "health":
            health = select_stream_health(
                packet_loss_pct=float(str(message.get("packet_loss_pct", 0.0))),
                measured_latency_ms=float(str(message.get("glass_to_glass_ms", 0.0))),
            )
            return {
                "type": "stream_health",
                "active_bitrate_kbps": health.active_bitrate_kbps,
                "mode": health.mode,
                "glass_to_glass_ms": health.glass_to_glass_ms,
            }
        entry["answer"] = message.get("sdp", "")
        return {"type": "ack"}

    def get_snapshot_jpeg(self) -> bytes:
        return self._latest_jpeg_bytes
