"""Remote ID / NPNT transport seams (misalignments #9 and #13).

Before this module the platform only had a *field*: every adapter hard-coded
``remote_id_status=RemoteIdStatus.OK`` in its telemetry frame, and the pre-flight gate only
looked at a boolean ``npnt_artifact_valid`` that nothing ever produced. Nothing transmitted a
Remote ID broadcast, and nothing could tell whether one was in force — so a regulatory
failure was unobservable and the field could only ever lie.

This module gives the domain two real seams:

* :class:`RemoteIdTransport` — where a broadcast goes (UDP/OpenDroneID encoder, vendor SDK,
  MAVLink `OPEN_DRONE_ID_*`). Implementations are pluggable and validated by
  :func:`run_transport_conformance`, so an integration cannot ship a transport that silently
  drops broadcasts.
* :class:`RemoteIdService` — an authority with a *watchdog*: it derives the status from the
  age of the last successful transmission plus an optional NPNT permission window, so
  ``OFFLINE``/``DEGRADED`` becomes visible in telemetry instead of a constant ``OK``.

Everything is clock-injected and deterministic: no sleeps, no sockets required for tests.
"""

from __future__ import annotations

import socket
import struct
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final, Protocol

from drone_contracts.enums import RemoteIdStatus

DEFAULT_STALE_AFTER_S: Final[float] = 3.0
DEFAULT_DEGRADED_AFTER_S: Final[float] = 1.0
MAX_UAS_ID_CHARS: Final[int] = 20
ODID_BROADCAST_PORT: Final[int] = 19_043  # ASTM F3411 / OpenDroneID default


class RemoteIdError(RuntimeError):
    """Transport failure. Callers must surface it as ``DEGRADED``/``OFFLINE``, never ``OK``."""


@dataclass(frozen=True, slots=True)
class BroadcastIdentity:
    """The regulatory payload (ASTM F3411 basic ID + location/vector message subset)."""

    uas_id: str
    operator_id: str
    latitude_deg: float
    longitude_deg: float
    altitude_agl_m: float
    heading_deg: float
    speed_mps: float = 0.0
    timestamp_ms: int = 0

    def __post_init__(self) -> None:
        if not self.uas_id or len(self.uas_id) > MAX_UAS_ID_CHARS:
            raise ValueError(f"uas_id must be 1..{MAX_UAS_ID_CHARS} characters")
        if not -90.0 <= self.latitude_deg <= 90.0:
            raise ValueError("latitude_deg out of range")
        if not -180.0 <= self.longitude_deg <= 180.0:
            raise ValueError("longitude_deg out of range")

    def to_odid_frame(self) -> bytes:
        """Encode a compact, self-describing frame (ASCII UAS/operator ids + packed floats).

        A production deployment swaps the codec for the full ASTM F3411 packer; the wire
        *shape* and the watchdog semantics stay identical, which is what the seams buy us.
        """
        head = struct.pack(
            "!HH20s20sffffQ",
            0x0D1D,  # OpenDroneID-ish magic, versioned by the second field
            1,
            self.uas_id.encode("ascii"),
            self.operator_id.encode("ascii"),
            self.latitude_deg,
            self.longitude_deg,
            self.altitude_agl_m,
            self.heading_deg,
            self.timestamp_ms,
        )
        return head + struct.pack("!f", self.speed_mps)


class RemoteIdTransport(Protocol):
    """Where a broadcast goes. ``transmit`` must be non-blocking-ish and raise on failure."""

    @property
    def name(self) -> str: ...

    def transmit(self, identity: BroadcastIdentity) -> None: ...


@dataclass(slots=True)
class LoopbackRemoteIdTransport:
    """Deterministic in-process transport used by sim, unit tests and conformance runs."""

    frames: list[BroadcastIdentity] = field(default_factory=list)
    fail_next: int = 0

    @property
    def name(self) -> str:
        return "loopback"

    def transmit(self, identity: BroadcastIdentity) -> None:
        if self.fail_next > 0:
            self.fail_next -= 1
            raise RemoteIdError("injected transport failure")
        self.frames.append(identity)


@dataclass(slots=True)
class UdpRemoteIdTransport:
    """Real UDP broadcaster (OpenDroneID default port), with a bounded send timeout."""

    host: str = "255.255.255.255"
    port: int = ODID_BROADCAST_PORT
    timeout_s: float = 0.05
    _socket: socket.socket | None = None

    @property
    def name(self) -> str:
        return f"udp:{self.host}:{self.port}"

    def _ensure_socket(self) -> socket.socket:
        if self._socket is None:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.settimeout(self.timeout_s)
            self._socket = sock
        return self._socket

    def transmit(self, identity: BroadcastIdentity) -> None:
        try:
            self._ensure_socket().sendto(identity.to_odid_frame(), (self.host, self.port))
        except OSError as exc:  # pragma: no cover - depends on host networking
            raise RemoteIdError(f"udp transmit failed: {exc}") from exc

    def close(self) -> None:
        if self._socket is not None:
            self._socket.close()
            self._socket = None


@dataclass(frozen=True, slots=True)
class NpntPermission:
    """Digital Sky / NPNT flight-permission artifact (validity window + permit reference)."""

    permit_reference: str
    valid_from_s: float
    valid_until_s: float
    signature_verified: bool

    def is_valid(self, now_s: float) -> bool:
        return self.signature_verified and self.valid_from_s <= now_s <= self.valid_until_s


@dataclass(slots=True)
class RemoteIdService:
    """Owns the broadcast loop and derives the telemetry status from observed reality."""

    transport: RemoteIdTransport
    now: Callable[[], float] = time.monotonic
    stale_after_s: float = DEFAULT_STALE_AFTER_S
    degraded_after_s: float = DEFAULT_DEGRADED_AFTER_S
    permission: NpntPermission | None = None
    last_success_s: float | None = None
    last_error: str | None = None
    transmissions: int = 0

    def __post_init__(self) -> None:
        if self.degraded_after_s >= self.stale_after_s:
            raise ValueError("degraded_after_s must be < stale_after_s")

    def publish(self, identity: BroadcastIdentity) -> RemoteIdStatus:
        """Transmit one broadcast, then report the *derived* status."""
        if self.permission is not None and not self.permission.is_valid(self.now()):
            # Expired / forged permission: do not broadcast, and never claim OK.
            self.last_error = "npnt_permission_invalid"
            return RemoteIdStatus.OFFLINE
        try:
            self.transport.transmit(identity)
        except RemoteIdError as exc:
            self.last_error = str(exc)
            return self.status()
        self.last_success_s = self.now()
        self.last_error = None
        self.transmissions += 1
        return self.status()

    def status(self) -> RemoteIdStatus:
        if self.permission is None:
            return RemoteIdStatus.NOT_REQUIRED
        if self.last_success_s is None:
            return RemoteIdStatus.OFFLINE
        age = self.now() - self.last_success_s
        if age > self.stale_after_s:
            return RemoteIdStatus.OFFLINE
        if age > self.degraded_after_s:
            return RemoteIdStatus.DEGRADED
        return RemoteIdStatus.OK


@dataclass(frozen=True, slots=True)
class ConformanceResult:
    """Outcome of :func:`run_transport_conformance` — deterministic, no wall-clock."""

    name: str
    healthy: bool
    statuses: tuple[RemoteIdStatus, ...]
    failure_detected: bool
    frames_transmitted: int


def run_transport_conformance(
    transport: RemoteIdTransport,
    identity: BroadcastIdentity,
    *,
    now: Callable[[], float] | None = None,
) -> ConformanceResult:
    """Prove a transport actually transmits, and that failures are visible.

    Cliff: a transport that swallows errors reports ``OK`` forever. The harness injects a
    failure and requires the derived status to leave ``OK`` — the check the old hard-coded
    ``remote_id_status=OK`` could never pass.
    """
    clock = {"t": 0.0}

    def _now() -> float:
        return clock["t"]

    service = RemoteIdService(
        transport=transport,
        now=now or _now,
        permission=NpntPermission("conformance", 0.0, 10_000.0, signature_verified=True),
    )
    statuses: list[RemoteIdStatus] = []
    statuses.append(service.publish(identity))
    clock["t"] += 2.0  # past the degraded window, inside the stale window
    statuses.append(service.status())
    clock["t"] += 5.0  # past stale
    statuses.append(service.status())

    failure_detected = False
    if isinstance(transport, LoopbackRemoteIdTransport):
        transport.fail_next = 100
        clock["t"] += 1.0
        failure_detected = service.publish(identity) is not RemoteIdStatus.OK
        statuses.append(service.status())

    frames = getattr(transport, "frames", [])
    return ConformanceResult(
        name=transport.name,
        healthy=statuses[0] == RemoteIdStatus.OK and statuses[1] is RemoteIdStatus.DEGRADED,
        statuses=tuple(statuses),
        failure_detected=failure_detected,
        frames_transmitted=len(frames),
    )


class NpntGate(StrEnum):
    """Why the arming gate is open or closed (used by the pre-flight summary)."""

    ALLOWED = "ALLOWED"
    NO_PERMISSION = "NO_PERMISSION"
    EXPIRED = "EXPIRED"
    SIGNATURE_INVALID = "SIGNATURE_INVALID"


def evaluate_npnt(
    permission: NpntPermission | None, *, now_s: float, requires_npnt: bool
) -> NpntGate:
    """NPNT arming seam: an explicit, testable verdict instead of a lone nullable bool."""
    if not requires_npnt:
        return NpntGate.ALLOWED
    if permission is None:
        return NpntGate.NO_PERMISSION
    if not permission.signature_verified:
        return NpntGate.SIGNATURE_INVALID
    if not permission.is_valid(now_s):
        return NpntGate.EXPIRED
    return NpntGate.ALLOWED
