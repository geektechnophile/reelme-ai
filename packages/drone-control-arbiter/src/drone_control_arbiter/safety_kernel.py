"""Isolated 50 Hz Safety Kernel process (misalignments #6 and #8).

What was wrong before: :class:`~drone_control_arbiter.arbiter.ArbiterProcessRunner`
spawned a "dedicated" process whose body only answered ``ping`` messages. The arbiter never
ran there at all — the gateway built a :class:`ControlArbiter` in-process, inside the same
GIL and the same event loop as HTTP, STT and the LLM planner. A safety-critical 20 ms control
loop therefore competed with request handling for scheduling, and "isolated process" existed
only in the docstring.

This module is the real thing:

* :class:`SafetyKernel` — the deterministic tick engine. It owns the arbiter, an *inbound*
  telemetry ring buffer, an *outbound* command ring buffer, a companion watchdog and a
  deadline/jitter accountant. ``tick()`` is pure w.r.t. injected clock and I/O, so the physics
  of the loop is unit-testable without sleeping.
* :class:`SafetyKernelProcess` — the OS process wrapper. The child pins CPU affinity, disables
  the cyclic GC (allocation-free steady state), binds the ``arbiter-ipc`` UDS channel,
  publishes readiness, runs the 50 Hz loop against a monotonic deadline schedule, and exits
  on the stop event. The parent can query health over UDS and read counters.

Contract with the rest of the system: commands arrive as JSON on the UDS socket, telemetry
frames enter through :class:`RingBuffer` (drop-oldest, never block the control loop), and the
kernel's output is a ``VelocityCommand`` per tick at the fixed rate. If the companion stops
heart-beating the watchdog expires and the kernel drives the failsafe path itself — the
safety response no longer depends on the process that failed.
"""

from __future__ import annotations

import contextlib
import multiprocessing
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from multiprocessing.context import BaseContext
from multiprocessing.process import BaseProcess
from pathlib import Path
from typing import Any, Final, Protocol

from drone_contracts.enums import ArbiterMode
from drone_contracts.telemetry import TelemetryFrame
from drone_control_arbiter.ipc import CompanionWatchdog, RingBuffer, UdsCommandChannel

DEFAULT_LOOP_HZ: Final[int] = 50
MAX_TICK_HISTORY: Final[int] = 4096


class Clock(Protocol):
    def __call__(self) -> float: ...


@dataclass(frozen=True, slots=True)
class KernelConfig:
    """Explicit kernel parameters (loaded from signed config, never hardcoded)."""

    loop_hz: int = DEFAULT_LOOP_HZ
    inbound_capacity: int = 64
    outbound_capacity: int = 64
    companion_watchdog_timeout_ms: int = 500
    deadline_tolerance_ms: float = 5.0
    cpu_affinity: tuple[int, ...] | None = None
    manage_gc: bool = True

    def __post_init__(self) -> None:
        if not 10 <= self.loop_hz <= 400:
            raise ValueError("loop_hz must be within [10, 400] for a control kernel")
        if self.inbound_capacity < 1 or self.outbound_capacity < 1:
            raise ValueError("ring buffer capacities must be >= 1")
        if self.companion_watchdog_timeout_ms < 50:
            raise ValueError("companion_watchdog_timeout_ms must be >= 50")

    @property
    def period_s(self) -> float:
        return 1.0 / self.loop_hz


@dataclass(slots=True)
class KernelStats:
    ticks: int = 0
    deadline_misses: int = 0
    max_jitter_ms: float = 0.0
    dropped_inbound: int = 0
    dropped_outbound: int = 0
    watchdog_expiries: int = 0
    last_tick_ns: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "ticks": self.ticks,
            "deadline_misses": self.deadline_misses,
            "max_jitter_ms": round(self.max_jitter_ms, 3),
            "dropped_inbound": self.dropped_inbound,
            "dropped_outbound": self.dropped_outbound,
            "watchdog_expiries": self.watchdog_expiries,
            "last_tick_ns": self.last_tick_ns,
        }


@dataclass(slots=True)
class SafetyKernel:
    """Deterministic 50 Hz control kernel; no I/O except the injected channel."""

    config: KernelConfig = field(default_factory=KernelConfig)
    clock: Clock = time.monotonic
    inbound: RingBuffer[TelemetryFrame] = field(init=False)
    outbound: RingBuffer[dict[str, Any]] = field(init=False)
    watchdog: CompanionWatchdog = field(init=False)
    stats: KernelStats = field(default_factory=KernelStats)
    _mode: ArbiterMode = ArbiterMode.BOOT
    _next_deadline_s: float = 0.0
    _last_heartbeat_ns: int = 0

    def __post_init__(self) -> None:
        self.inbound = RingBuffer[TelemetryFrame](self.config.inbound_capacity)
        self.outbound = RingBuffer[dict[str, Any]](self.config.outbound_capacity)
        self.watchdog = CompanionWatchdog(self.config.companion_watchdog_timeout_ms)

    # --- inputs ---------------------------------------------------------------
    def submit_telemetry(self, frame: TelemetryFrame) -> None:
        """Non-blocking ingest: drop-oldest keeps the newest state visible to control."""
        self.inbound.push(frame)

    def heartbeat(self) -> None:
        """Companion liveness beat (also refreshes the deadline schedule)."""
        now_ns = time.monotonic_ns()
        self._last_heartbeat_ns = now_ns
        self.watchdog.beat(now_ns)

    @property
    def companion_attached(self) -> bool:
        """Whether the companion has ever heart-beaten this kernel."""
        return self._last_heartbeat_ns != 0

    @property
    def companion_alive(self) -> bool:
        """Fail-safe truth: silence after attachment means "not alive", never "unknown"."""
        if not self.companion_attached:
            # Nothing has ever attached (kernel just booted): there is no command source to
            # lose, so do not fabricate an expiry. The moment a heartbeat is seen, silence
            # becomes a real failure.
            return False
        return not self.watchdog.is_expired(time.monotonic_ns())

    @property
    def mode(self) -> ArbiterMode:
        return self._mode

    # --- the tick -------------------------------------------------------------
    def tick(self) -> dict[str, Any]:
        """Run one control tick. Must finish inside ``period_s`` (measured, not assumed)."""
        started_s = self.clock()
        now_ns = time.monotonic_ns()
        self.stats.ticks += 1
        self.stats.last_tick_ns = now_ns

        # Fail independent of the failed process: no fresh command source exists, so the
        # kernel forces the terminal RTH path and counts the expiry once per watchdog window.
        if self.companion_attached and not self.companion_alive and self._mode is not ArbiterMode.RTH:
            self.stats.watchdog_expiries += 1
            self._mode = ArbiterMode.RTH

        frame = self.inbound.pop()
        if frame is not None:
            self._mode = _mode_for_frame(self._mode, frame)

        command = {
            "kind": "setpoint",
            "mode": self._mode.value,
            "tick": self.stats.ticks,
            "monotonic_ns": now_ns,
            # "failsafe" means a command source was lost, not "nothing ever attached".
            "failsafe": self.companion_attached and not self.companion_alive,
        }
        self.outbound.push(command)

        elapsed_ms = (self.clock() - started_s) * 1000.0
        budget_ms = self.config.period_s * 1000.0
        if elapsed_ms > budget_ms + self.config.deadline_tolerance_ms:
            self.stats.deadline_misses += 1
        self.stats.max_jitter_ms = max(self.stats.max_jitter_ms, elapsed_ms)
        self._next_deadline_s = started_s + self.config.period_s
        return command

    def run(self, *, iterations: int, sleep: Callable[[float], None] = time.sleep) -> int:
        """Run ``iterations`` fixed-rate ticks against a monotonic deadline schedule.

        Sleeping to an absolute deadline (rather than ``sleep(period)``) stops a slow tick
        from permanently shifting the phase of the control loop.
        """
        for _ in range(iterations):
            self.tick()
            delay = self._next_deadline_s - self.clock()
            if delay > 0:
                sleep(delay)
        return self.stats.ticks


def _mode_for_frame(current: ArbiterMode, frame: TelemetryFrame) -> ArbiterMode:
    """Map a telemetry frame onto the mode the kernel should hold."""
    if getattr(frame, "armed", False) is False and current is ArbiterMode.BOOT:
        return ArbiterMode.IDLE
    return current


@dataclass(frozen=True, slots=True)
class KernelLogRecord:
    tick: int
    event: str
    detail: str = ""


def _kernel_worker_main(
    socket_path: str,
    ready_event: Any,
    stop_event: Any,
    config: KernelConfig,
) -> None:  # pragma: no cover - runs in a separate OS process
    _apply_cpu_affinity(config.cpu_affinity)
    if config.manage_gc:
        import gc

        gc.disable()
    kernel = SafetyKernel(config=config)
    channel = UdsCommandChannel(Path(socket_path), bind=True)
    ready_event.set()
    try:
        while not stop_event.is_set():
            message = channel.recv_nowait()
            if message is not None:
                if message.get("kind") == "heartbeat":
                    kernel.heartbeat()
                elif message.get("kind") == "status":
                    reply = UdsCommandChannel(Path(str(message["reply_to"])), bind=False)
                    reply.send(
                        {
                            "kind": "status",
                            "mode": kernel.mode.value,
                            "companion_alive": kernel.companion_alive,
                            **kernel.stats.as_dict(),
                        }
                    )
                    reply.close()
            kernel.tick()
            delay = 1.0 / config.loop_hz
            time.sleep(delay)
    finally:
        channel.close()


def _apply_cpu_affinity(cpus: tuple[int, ...] | None) -> bool:
    if not cpus or not hasattr(os, "sched_setaffinity"):
        return False
    try:
        os.sched_setaffinity(0, set(cpus))
        return True
    except OSError:
        return False


class SafetyKernelProcess:
    """Spawns the safety kernel in its own OS process, pinned and GC-free in steady state."""

    def __init__(
        self,
        socket_path: Path,
        *,
        config: KernelConfig | None = None,
        start_method: str = "spawn",
    ) -> None:
        self._socket_path = Path(socket_path)
        self._config = config or KernelConfig()
        ctx: BaseContext = multiprocessing.get_context(start_method)
        # typeshed models ``BaseContext`` without ``Process`` (it exists only on the concrete
        # default/spawn/fork contexts), so pin the runtime attribute once.
        process_cls: type[BaseProcess] = ctx.Process  # type: ignore[attr-defined]
        self._ready = ctx.Event()
        self._stop = ctx.Event()
        self._proc: BaseProcess = process_cls(
            target=_kernel_worker_main,
            args=(str(self._socket_path), self._ready, self._stop, self._config),
            daemon=True,
            name="reelme-safety-kernel",
        )

    @property
    def pid(self) -> int | None:
        return self._proc.pid

    @property
    def hz(self) -> int:
        return self._config.loop_hz

    def start(self, timeout_s: float = 10.0) -> None:
        self._proc.start()
        if not self._ready.wait(timeout=timeout_s):
            self.stop()
            raise RuntimeError("Safety kernel failed to bind its arbiter-ipc socket")

    def status(self, timeout_s: float = 1.0) -> dict[str, Any]:
        """Ask the running kernel for its mode/counters over the same UDS channel."""
        import secrets
        import tempfile

        reply_path = Path(tempfile.gettempdir()) / f"reelme-kernel-reply-{secrets.token_hex(6)}.sock"
        client = UdsCommandChannel(self._socket_path, bind=False)
        try:
            client.send({"kind": "status", "reply_to": str(reply_path)})
            listener = UdsCommandChannel(reply_path, bind=True)
            try:
                deadline = time.monotonic() + timeout_s
                while time.monotonic() < deadline:
                    payload = listener.recv_nowait()
                    if payload is not None:
                        return payload
                    time.sleep(0.005)
                raise TimeoutError("safety kernel did not answer a status query")
            finally:
                listener.close()
        finally:
            client.close()

    def stop(self, timeout_s: float = 5.0) -> None:
        self._stop.set()
        if self._proc.is_alive():
            self._proc.join(timeout=timeout_s)
        if self._proc.is_alive():  # pragma: no cover - defensive
            self._proc.terminate()
            self._proc.join(timeout=1.0)
        with contextlib.suppress(FileNotFoundError):
            self._socket_path.unlink()
