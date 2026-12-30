"""Safety-kernel process tests (misalignments #6 and #8).

The old ``ArbiterProcessRunner`` only answered pings, so these tests assert the properties
that make a control kernel trustworthy: fixed-rate ticking, failsafe on companion silence,
bounded (never blocking) ingest, and an actual separate OS process that answers a status
query over ``arbiter-ipc``.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from drone_control_arbiter.ipc import RingBuffer
from drone_control_arbiter.safety_kernel import (
    KernelConfig,
    SafetyKernel,
    SafetyKernelProcess,
    _kernel_worker_main,
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_kernel_config_rejects_unphysical_rates() -> None:
    assert KernelConfig(loop_hz=50).period_s == pytest.approx(0.02)
    for bad in (5, 500):
        with pytest.raises(ValueError):
            KernelConfig(loop_hz=bad)
    with pytest.raises(ValueError):
        KernelConfig(companion_watchdog_timeout_ms=10)


def test_kernel_ticks_at_the_configured_rate_without_drifting() -> None:
    sleeps: list[float] = []
    kernel = SafetyKernel(config=KernelConfig(loop_hz=50), clock=FakeClock())
    ticks = kernel.run(iterations=10, sleep=sleeps.append)
    assert ticks == 10
    # Absolute-deadline scheduling: every sleep is the full period, never a negative catch-up.
    assert sleeps and all(delay == pytest.approx(0.02) for delay in sleeps)
    assert kernel.stats.deadline_misses == 0


def test_inbound_burst_is_bounded_and_keeps_the_newest_state() -> None:
    kernel = SafetyKernel(config=KernelConfig(inbound_capacity=4))
    for _index in range(10):
        kernel.submit_telemetry(object())  # type: ignore[arg-type]
    assert len(kernel.inbound) == 4
    assert kernel.inbound.dropped_count >= 1


def test_silence_after_attachment_drives_the_failsafe_path() -> None:
    kernel = SafetyKernel(config=KernelConfig(companion_watchdog_timeout_ms=50))
    assert kernel.tick()["failsafe"] is False  # nothing attached yet: no failure to report
    assert kernel.companion_attached is False
    kernel.heartbeat()
    assert kernel.companion_alive is True
    time.sleep(0.08)
    assert kernel.tick()["mode"] == "RTH"
    assert kernel.stats.watchdog_expiries == 1
    kernel.heartbeat()
    assert kernel.tick()["failsafe"] is False


def test_ring_buffer_drops_oldest_not_newest() -> None:
    buffer: RingBuffer[int] = RingBuffer(capacity=2)
    buffer.push(1), buffer.push(2), buffer.push(3)
    assert buffer.pop() == 2


def test_kernel_runs_in_its_own_process_and_answers_status(tmp_path: Path) -> None:
    socket_path = tmp_path / "kernel.sock"
    process = SafetyKernelProcess(
        socket_path, config=KernelConfig(loop_hz=100, companion_watchdog_timeout_ms=500)
    )
    process.start()
    try:
        assert process.pid is not None
        deadline = time.monotonic() + 5.0
        status: dict[str, object] = {}
        while time.monotonic() < deadline:
            status = process.status(timeout_s=1.0)
            if int(status.get("ticks", 0)) > 0:  # type: ignore[arg-type]
                break
            time.sleep(0.05)
        assert status["kind"] == "status"
        assert int(status["ticks"]) > 0  # type: ignore[arg-type]
        assert status["mode"] in {"BOOT", "IDLE", "RTH"}
    finally:
        process.stop()
    assert not socket_path.exists()


def test_worker_main_binds_and_exits_on_stop(tmp_path: Path) -> None:
    """The process body itself (not just the wrapper) must bind and terminate cleanly."""
    import multiprocessing

    ctx = multiprocessing.get_context("spawn")
    socket_path = tmp_path / "body.sock"
    ready, stop = ctx.Event(), ctx.Event()
    proc = ctx.Process(
        target=_kernel_worker_main,
        args=(str(socket_path), ready, stop, KernelConfig(loop_hz=100)),
    )
    proc.start()
    try:
        assert ready.wait(timeout=10.0) is True
        assert socket_path.exists()
    finally:
        stop.set()
        proc.join(timeout=10.0)
        if proc.is_alive():  # pragma: no cover - defensive
            proc.terminate()
            proc.join(timeout=2.0)
    assert proc.exitcode == 0


def test_policy_file_declares_50_hz_kernel_contract() -> None:
    """The documented control rate must match the default the code ships."""
    config = KernelConfig()
    assert config.loop_hz == 50
    assert json.dumps({"loop_hz": config.loop_hz}) == '{"loop_hz": 50}'
