"""Shared DroneAdapter conformance suite executed across Mock, MAVSDK, ArduPilot & DJI.

The case list and the runner live in ``reliability_kit.conformance`` (component C18): one
contract, every adapter, a fresh adapter per case so no case can pass on another's leftovers.
"""

import asyncio
from dataclasses import dataclass

import pytest
from reliability_kit.conformance import ConformanceCase, ConformanceHarness

from drone_contracts import (
    ClockSource,
    CommandSource,
    CoordinateFrame,
    DualTimestamp,
    ExecutionContext,
    VelocityCommand,
)
from drone_fc_bridge import (
    AdapterError,
    ArduPilotAdapter,
    DjiSdkAdapter,
    DroneAdapter,
    FrameViolationError,
    MavlinkSigningConfig,
    MavsdkDroneAdapter,
    MockDroneAdapter,
    RcOverrideState,
)


def _ctx() -> ExecutionContext:
    return ExecutionContext(
        tenant_id="tnt_1",
        org_id="org_1",
        user_id="usr_1",
        drone_id="drn_1",
        session_id="ses_1",
        mission_id="msn_1",
        command_id="cmd_1",
        correlation_id="cor_1",
    )


def _cmd(frame: CoordinateFrame) -> VelocityCommand:
    return VelocityCommand(
        timestamp=DualTimestamp(
            monotonic_ns=100,
            utc_wall_ns=1_797_937_200_000_000_000,
            clock_source=ClockSource.FC_SYNC,
            clock_uncertainty_ms=1.0,
        ),
        seq_num=1,
        nonce="nonce123",
        source=CommandSource.AUTO_FOLLOW,
        priority=5,
        frame_id=frame,
        vx_mps=1.5,
        vy_mps=0.0,
        vz_mps=0.0,
        yaw_rate_dps=0.0,
        ttl_ms=250,
    )


@dataclass
class _FakeRawTelem:
    lat_deg: float = 13.6288
    lon_deg: float = 79.4192
    alt_amsl_m: float = 165.0
    agl_m: float = 5.0
    vn_mps: float = 0.0
    ve_mps: float = 0.0
    vd_mps: float = 0.0
    roll_deg: float = 0.0
    pitch_deg: float = 0.0
    yaw_deg: float = 0.0
    armed: bool = True
    cell_voltages_v: list[float] | None = None
    current_a: float = 8.0
    energy_wh: float = 60.0
    battery_pct: float = 82.0
    ekf_variance: float = 0.02
    rc_rssi_pct: float | None = 92.0

    def __post_init__(self) -> None:
        if self.cell_voltages_v is None:
            self.cell_voltages_v = [3.9, 3.9, 3.9, 3.9]


class _FakeMavsdkTransport:
    def __init__(self, *, fail_times: int = 0, params: dict[str, float] | None = None) -> None:
        self.fail_times = fail_times
        self.connect_calls = 0
        self.params = (
            params
            if params is not None
            else {
                "COM_OF_LOSS_T": 1.5,
                "COM_OBL_RC_ACT": 1.0,
                "NAV_RCL_ACT": 2.0,
                "NAV_DLL_ACT": 2.0,
            }
        )
        self.armed = False
        self.offboard_started = False
        self.setpoints: list[tuple[float, float, float, float]] = []

    async def connect(self, endpoint: str) -> None:
        self.connect_calls += 1
        if self.connect_calls <= self.fail_times:
            raise OSError("transient UDP timeout")

    async def read_params(self, names: tuple[str, ...]) -> dict[str, float]:
        return {k: v for k, v in self.params.items() if k in names}

    async def arm(self) -> None:
        self.armed = True

    async def disarm(self) -> None:
        self.armed = False

    async def takeoff(self, alt_agl_m: float) -> None:
        if not self.armed:
            raise AdapterError("disarmed")

    async def land(self) -> None:
        self.armed = False

    async def return_to_launch(self) -> None:
        pass

    async def kill(self) -> None:
        self.armed = False

    async def start_offboard(self) -> None:
        self.offboard_started = True

    async def set_velocity_ned(self, vn: float, ve: float, vd: float, yaw_rate_dps: float) -> None:
        self.setpoints.append((vn, ve, vd, yaw_rate_dps))

    async def read_telemetry(self) -> _FakeRawTelem:
        return _FakeRawTelem(armed=self.armed)

    async def read_rc_state(self) -> RcOverrideState:
        return RcOverrideState(linked=True, override_active=False, kill_switch_engaged=False, rssi_pct=93.0)

    async def close(self) -> None:
        pass


def _build_adapter(kind: str) -> DroneAdapter:
    ctx = _ctx()
    if kind == "mock":
        return MockDroneAdapter(ctx, wind_ned_mps=(2.0, 0.0))
    if kind == "mavsdk":
        key = b"K" * 32
        return MavsdkDroneAdapter(
            ctx,
            "udp://:14540",
            _FakeMavsdkTransport(),
            MavlinkSigningConfig(link_id=1, secret_key=key, required=True),
        )
    if kind == "ardupilot":
        return ArduPilotAdapter(ctx)
    if kind == "dji":
        return DjiSdkAdapter(ctx)
    raise AssertionError(kind)


async def _arm_before_connect_is_refused(adapter: DroneAdapter) -> None:
    with pytest.raises(AdapterError):
        await adapter.arm()


async def _connect_exposes_rc_override_state(adapter: DroneAdapter) -> None:
    await adapter.connect()
    rc = await adapter.get_rc_override_state()
    assert rc.linked is True


async def _arm_and_takeoff_succeed(adapter: DroneAdapter) -> None:
    await adapter.connect()
    await adapter.arm()
    await adapter.takeoff(4.0)


async def _wrong_frame_is_rejected(adapter: DroneAdapter) -> None:
    await adapter.connect()
    await adapter.arm()
    wrong_frame = (
        CoordinateFrame.WORLD_ENU
        if adapter.control_frame == CoordinateFrame.WORLD_NED
        else CoordinateFrame.WORLD_NED
    )
    with pytest.raises(FrameViolationError):
        await adapter.send_velocity(_cmd(wrong_frame))


async def _control_frame_telemetry_is_consistent(adapter: DroneAdapter) -> None:
    await adapter.connect()
    await adapter.arm()
    await adapter.send_velocity(_cmd(adapter.control_frame))
    async for frame in adapter.telemetry_stream():
        assert frame.frame_id == adapter.control_frame
        assert frame.timestamp.monotonic_ns > 0
        assert frame.timestamp.utc_wall_ns > 0


async def _return_home_and_land_complete(adapter: DroneAdapter) -> None:
    await adapter.connect()
    await adapter.arm()
    await adapter.takeoff(4.0)
    await adapter.return_to_home()
    await adapter.land()


ADAPTER_CONFORMANCE_CASES: tuple[ConformanceCase[DroneAdapter], ...] = (
    ConformanceCase("arm_before_connect_is_refused", _arm_before_connect_is_refused),
    ConformanceCase("connect_exposes_rc_override_state", _connect_exposes_rc_override_state),
    ConformanceCase("arm_and_takeoff_succeed", _arm_and_takeoff_succeed),
    ConformanceCase("wrong_frame_is_rejected", _wrong_frame_is_rejected),
    ConformanceCase(
        "control_frame_telemetry_is_consistent", _control_frame_telemetry_is_consistent
    ),
    ConformanceCase("return_home_and_land_complete", _return_home_and_land_complete),
)


@pytest.mark.parametrize("kind", ["mock", "mavsdk", "ardupilot", "dji"])
def test_shared_drone_adapter_conformance(kind: str) -> None:
    harness = ConformanceHarness(ADAPTER_CONFORMANCE_CASES)
    report = asyncio.run(harness.run_async(lambda: _build_adapter(kind), target_name=kind))
    assert report.all_passed, report.summary()
    assert len(report.results) == len(ADAPTER_CONFORMANCE_CASES)
