"""Local IPC primitives shared by a control process and its companion (component C06).

A 50 Hz safety loop cannot afford to block on anything, and it cannot share memory with the
process that might be about to die. So the contract is deliberately dumb:

* :class:`RingBuffer` — drop-oldest and never block; losing a telemetry frame is survivable,
  stalling the control loop is not.
* :class:`UdsCommandChannel` — newline-delimited JSON over a Unix domain socket. A UDS is
  local-only by construction (no port to expose) and survives being written to by a process
  that is being restarted.
* :class:`CompanionWatchdog` — turns "the companion stopped heart-beating" into a deadline the
  kernel itself evaluates, so the safety response never depends on the failed process.

Nothing here knows what a command or a telemetry frame *is*; payloads are opaque mappings.
"""


import json
import socket
import tempfile
from collections import deque
from pathlib import Path
from typing import Any, Generic, TypeVar

T = TypeVar("T")


class RingBuffer(Generic[T]):
    """Bounded non-blocking ring buffer tracking dropped items under backpressure."""

    def __init__(self, capacity: int) -> None:
        if capacity <= 0:
            raise ValueError("RingBuffer capacity must be > 0")
        self._buf: deque[T] = deque(maxlen=capacity)
        self._dropped = 0
        self._capacity = capacity

    @property
    def capacity(self) -> int:
        return self._capacity

    @property
    def dropped_count(self) -> int:
        return self._dropped

    def __len__(self) -> int:
        return len(self._buf)

    def push(self, item: T) -> None:
        if len(self._buf) == self._capacity:
            self._dropped += 1
        self._buf.append(item)

    def pop(self) -> T | None:
        if not self._buf:
            return None
        return self._buf.popleft()

    def drain_all(self) -> list[T]:
        items = list(self._buf)
        self._buf.clear()
        return items


class UdsCommandChannel:
    """Non-blocking AF_UNIX SOCK_DGRAM JSON channel for <2 ms local companion-to-arbiter IPC."""

    def __init__(self, socket_path: Path, *, bind: bool) -> None:
        self._path = socket_path
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self._sock.setblocking(False)
        self._bound = bind
        if bind:
            if socket_path.exists():
                socket_path.unlink()
            self._sock.bind(str(socket_path))

    @classmethod
    def create_pair(cls) -> tuple["UdsCommandChannel", "UdsCommandChannel", Path]:
        tmpdir = Path(tempfile.mkdtemp(prefix="arbiter_uds_"))
        server_path = tmpdir / "arbiter.sock"
        server = cls(server_path, bind=True)
        client = cls(server_path, bind=False)
        return server, client, tmpdir

    @property
    def path(self) -> Path:
        return self._path

    def send(self, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self._sock.sendto(data, str(self._path))

    def recv_nowait(self, max_bytes: int = 16384) -> dict[str, Any] | None:
        try:
            raw = self._sock.recv(max_bytes)
        except BlockingIOError:
            return None
        parsed: dict[str, Any] = json.loads(raw.decode("utf-8"))
        return parsed

    def close(self) -> None:
        self._sock.close()
        if self._bound and self._path.exists():
            self._path.unlink()


class CompanionWatchdog:
    """Monotonic heartbeat monitor for non-RT companion services (never uses UTC)."""

    def __init__(self, timeout_ms: int) -> None:
        if timeout_ms <= 0:
            raise ValueError("timeout_ms must be > 0")
        self._timeout_ns = timeout_ms * 1_000_000
        self._last_beat_ns: int | None = None

    def beat(self, now_monotonic_ns: int) -> None:
        self._last_beat_ns = now_monotonic_ns

    def is_expired(self, now_monotonic_ns: int) -> bool:
        if self._last_beat_ns is None:
            return False
        return (now_monotonic_ns - self._last_beat_ns) > self._timeout_ns

    def reset(self) -> None:
        self._last_beat_ns = None
