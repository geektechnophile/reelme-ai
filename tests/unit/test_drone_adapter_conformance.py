"""Shared DroneAdapter conformance suite executed across Mock, MAVSDK, ArduPilot & DJI (S3-T1/T2/T4)."""

import asyncio
from dataclasses import dataclass

import pytest

from drone_contracts import (
    ArbiterMode,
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
    MavlinkPacketSigner,
    MavlinkSigningConfig,
    MavsdkDroneAdapter,
    MockDroneAdapter,
    RcOverrideState,
    SigningError,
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


@pytest.mark.parametrize("kind", ["mock", "mavsdk", "ardupilot", "dji"])
def test_shared_drone_adapter_conformance(kind: str) -> None:
    async def run() -> None:
        adapter = _build_adapter(kind)
        with pytest.raises(AdapterError):
            await adapter.arm()

        await adapter.connect()
        rc = await adapter.get_rc_override_state()
        assert rc.linked is True

        await adapter.arm()
        await adapter.takeoff(4.0)

        wrong_frame = (
            CoordinateFrame.WORLD_ENU
            if adapter.control_frame == CoordinateFrame.WORLD_NED
            else CoordinateFrame.WORLD_NED
        )
        with pytest.raises(FrameViolationError):
            await adapter.send_velocity(_cmd(wrong_frame))

        await adapter.send_velocity(_cmd(adapter.control_frame))
        async for frame in adapter.telemetry_stream():
            assert frame.frame_id == adapter.control_frame
            assert frame.timestamp.monotonic_ns > 0
            assert frame.timestamp.utc_wall_ns > 0

        await adapter.return_to_home()
        await adapter.land()
        await adapter.arm()
        await adapter.emergency_motor_cut()
        await adapter.disarm()
        await adapter.disconnect()

    asyncio.run(run())


def test_mavsdk_signing_replay_offboard_backoff_and_failsafe_params() -> None:
    # Strict mode rejects missing/short key
    with pytest.raises(SigningError):
        MavlinkPacketSigner(MavlinkSigningConfig(link_id=1, secret_key=b"short", required=True))

    key = b"S" * 32
    signer = MavlinkPacketSigner(MavlinkSigningConfig(link_id=2, secret_key=key, required=True))
    tag = signer.sign(b"mav-frame-payload", timestamp_10us=100)
    assert signer.verify(b"mav-frame-payload", 2, 100, tag) is True
    # Replay rejected
    with pytest.raises(SigningError, match="replay"):
        signer.verify(b"mav-frame-payload", 2, 100, tag)
    # Tampered tag rejected
    with pytest.raises(SigningError, match="mismatch"):
        signer.verify(b"mav-frame-payload", 2, 101, b"\x00" * 6)

    # Dev unsigned signer allowed only when required=False
    dev_signer = MavlinkPacketSigner(MavlinkSigningConfig(link_id=1, secret_key=None, required=False))
    assert dev_signer.sign(b"x", 1) == b""
    assert dev_signer.verify(b"x", 1, 1, b"") is True

    async def run_edge_cases() -> None:
        # Exponential backoff succeeds on 2nd attempt + pre-stream zero setpoint handshake
        tr = _FakeMavsdkTransport(fail_times=1)
        ad = MavsdkDroneAdapter(
            _ctx(),
            "udp://:14540",
            tr,
            MavlinkSigningConfig(link_id=1, secret_key=key, required=True),
            base_backoff_s=0.001,
        )
        await ad.connect()
        assert tr.connect_calls == 2
        assert ad.verified_px4_params["COM_OF_LOSS_T"] == 1.5
        await ad.arm()
        await ad.send_velocity(_cmd(CoordinateFrame.WORLD_NED))
        assert tr.offboard_started is True
        assert tr.setpoints[0] == (0.0, 0.0, 0.0, 0.0)
        assert tr.setpoints[1][0] == 1.5

        # Missing COM_OF_LOSS_T fails connect loudly
        bad_tr = _FakeMavsdkTransport(params={"NAV_RCL_ACT": 2.0})
        bad_ad = MavsdkDroneAdapter(
            _ctx(), "udp://:14540", bad_tr, MavlinkSigningConfig(link_id=1, secret_key=key, required=True)
        )
        with pytest.raises(AdapterError, match="Missing required PX4"):
            await bad_ad.connect()

        # Disabled COM_OF_LOSS_T = 0 fails connect loudly
        zero_tr = _FakeMavsdkTransport(
            params={"COM_OF_LOSS_T": 0.0, "COM_OBL_RC_ACT": 1.0, "NAV_RCL_ACT": 2.0, "NAV_DLL_ACT": 2.0}
        )
        zero_ad = MavsdkDroneAdapter(
            _ctx(), "udp://:14540", zero_tr, MavlinkSigningConfig(link_id=1, secret_key=key, required=True)
        )
        with pytest.raises(AdapterError, match="COM_OF_LOSS_T must be > 0"):
            await zero_ad.connect()

        # Disabled RC/offboard action fails connect loudly
        no_act = _FakeMavsdkTransport(
            params={"COM_OF_LOSS_T": 1.5, "COM_OBL_RC_ACT": 0.0, "NAV_RCL_ACT": 0.0, "NAV_DLL_ACT": 0.0}
        )
        no_act_ad = MavsdkDroneAdapter(
            _ctx(), "udp://:14540", no_act, MavlinkSigningConfig(link_id=1, secret_key=key, required=True)
        )
        with pytest.raises(AdapterError, match="failsafe action"):
            await no_act_ad.connect()

        # Persistent failure exhausts retries
        down_ad = MavsdkDroneAdapter(
            _ctx(),
            "udp://:14540",
            _FakeMavsdkTransport(fail_times=10),
            MavlinkSigningConfig(link_id=1, secret_key=key, required=True),
            max_connect_retries=2,
            base_backoff_s=0.001,
        )
        with pytest.raises(AdapterError, match="Failed to connect"):
            await down_ad.connect()

    asyncio.run(run_edge_cases())


def test_mock_kill_switch_and_enu_mode() -> None:
    async def run() -> None:
        ad = MockDroneAdapter(_ctx(), control_frame=CoordinateFrame.WORLD_ENU)
        await ad.connect()
        ad.set_rc_override(RcOverrideState(linked=True, override_active=True, kill_switch_engaged=True, rssi_pct=80.0))
        with pytest.raises(AdapterError, match="kill switch"):
            await ad.arm()
        snap = ad.snapshot_telemetry()
        assert snap.active_mode == ArbiterMode.ESTOP
        assert snap.frame_id == CoordinateFrame.WORLD_ENU

    asyncio.run(run())
