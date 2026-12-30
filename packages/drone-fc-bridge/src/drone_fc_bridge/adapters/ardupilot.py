"""ArduPilot ArduCopter dialect/mode mapping adapter stub conforming to DroneAdapter (S3-T4, BR-32)."""

import time
from collections.abc import AsyncIterator

from drone_contracts.common import DualTimestamp, ExecutionContext
from drone_contracts.enums import (
    AltitudeDatum,
    ArbiterMode,
    ClockSource,
    CoordinateFrame,
    HealthStatus,
    RemoteIdStatus,
)
from drone_contracts.telemetry import TelemetryFrame, VelocityCommand
from drone_fc_bridge.adapter import AdapterError, DroneAdapter, FrameViolationError, RcOverrideState
from drone_fc_bridge.remote_id import (
    BroadcastIdentity,
    LoopbackRemoteIdTransport,
    RemoteIdService,
)

ARDUPILOT_MODE_MAP: dict[ArbiterMode, str] = {
    ArbiterMode.IDLE: "STABILIZE",
    ArbiterMode.HOVER: "LOITER",
    ArbiterMode.AUTO_FOLLOW: "GUIDED",
    ArbiterMode.AGENT_CHOREOGRAPHY: "GUIDED",
    ArbiterMode.OBSTACLE_AVOID: "GUIDED",
    ArbiterMode.VIO_LOCAL_NAV: "LOITER",
    ArbiterMode.RTH: "RTL",
    ArbiterMode.EMERGENCY_LAND: "LAND",
    ArbiterMode.MANUAL: "ALT_HOLD",
    ArbiterMode.ESTOP: "BRAKE",
    ArbiterMode.BOOT: "STABILIZE",
}


class ArduPilotAdapter(DroneAdapter):
    """Multi-vendor ArduPilot contract adapter (stub ready for pymavlink dialect hookup)."""

    def __init__(
        self,
        context: ExecutionContext,
        *,
        remote_id: RemoteIdService | None = None,
        uas_id: str = "ARDUPILOT-DEV-0001",
        operator_id: str = "REELME-OPS",
    ) -> None:
        self._context = context
        # Remote ID is a *transport*, not a constant: the default loopback keeps sim/test
        # deterministic while a real deployment injects UdpRemoteIdTransport.
        self._remote_id = remote_id or RemoteIdService(transport=LoopbackRemoteIdTransport())
        self._uas_id = uas_id
        self._operator_id = operator_id
        self._connected = False
        self._armed = False
        self._alt_agl_m = 0.0
        self._mode = ArbiterMode.IDLE
        self.flight_mode_str = ARDUPILOT_MODE_MAP[self._mode]

    @property
    def control_frame(self) -> CoordinateFrame:
        return CoordinateFrame.WORLD_NED

    def _broadcast_remote_id(self) -> RemoteIdStatus:
        """Publish one Remote ID frame and report the *derived* status.

        Returns ``NOT_REQUIRED`` when no NPNT permission is configured, ``OK`` only after a
        successful transmission, and ``DEGRADED``/``OFFLINE`` when the broadcast fails — the
        old code returned a constant ``OK`` regardless of reality.
        """
        identity = BroadcastIdentity(
            uas_id=self._uas_id,
            operator_id=self._operator_id,
            latitude_deg=12.9716,  # replaced by the fused GPS position once pymavlink is wired
            longitude_deg=77.5946,
            altitude_agl_m=max(0.0, self._alt_agl_m),
            heading_deg=0.0,
            speed_mps=0.0,
            timestamp_ms=int(time.time() * 1000),
        )
        return self._remote_id.publish(identity)

    def _require(self) -> None:
        if not self._connected:
            raise AdapterError("ArduPilotAdapter is not connected")

    def _set_mode(self, mode: ArbiterMode) -> None:
        self._mode = mode
        self.flight_mode_str = ARDUPILOT_MODE_MAP[mode]

    async def connect(self) -> None:
        self._connected = True

    async def arm(self) -> None:
        self._require()
        self._armed = True
        self._set_mode(ArbiterMode.AUTO_FOLLOW)

    async def disarm(self) -> None:
        self._require()
        self._armed = False
        self._set_mode(ArbiterMode.IDLE)

    async def takeoff(self, target_alt_agl_m: float) -> None:
        self._require()
        if not self._armed:
            raise AdapterError("Cannot takeoff before arming")
        self._alt_agl_m = target_alt_agl_m
        self._set_mode(ArbiterMode.HOVER)

    async def land(self) -> None:
        self._require()
        self._alt_agl_m = 0.0
        self._armed = False
        self._set_mode(ArbiterMode.IDLE)

    async def return_to_home(self) -> None:
        self._require()
        self._set_mode(ArbiterMode.RTH)

    async def emergency_motor_cut(self) -> None:
        self._require()
        self._armed = False
        self._set_mode(ArbiterMode.ESTOP)

    async def send_velocity(self, cmd: VelocityCommand) -> None:
        self._require()
        if cmd.frame_id != CoordinateFrame.WORLD_NED:
            raise FrameViolationError(
                f"ArduPilotAdapter requires WORLD_NED velocity, got {cmd.frame_id.value}"
            )
        if not self._armed:
            raise AdapterError("Cannot send velocity while disarmed")
        self._set_mode(ArbiterMode.AUTO_FOLLOW)

    async def get_rc_override_state(self) -> RcOverrideState:
        self._require()
        return RcOverrideState(linked=True, override_active=False, kill_switch_engaged=False, rssi_pct=90.0)

    async def telemetry_stream(self) -> AsyncIterator[TelemetryFrame]:
        self._require()
        yield TelemetryFrame(
            timestamp=DualTimestamp(
                monotonic_ns=time.monotonic_ns(),
                utc_wall_ns=time.time_ns(),
                clock_source=ClockSource.FC_SYNC,
                clock_uncertainty_ms=1.0,
            ),
            context=self._context,
            frame_id=CoordinateFrame.WORLD_NED,
            lat_deg=13.6288,
            lon_deg=79.4192,
            alt_m=160.0 + self._alt_agl_m,
            alt_datum=AltitudeDatum.AMSL_WGS84,
            agl_m=self._alt_agl_m,
            vx_mps=0.0,
            vy_mps=0.0,
            vz_mps=0.0,
            roll_deg=0.0,
            pitch_deg=0.0,
            yaw_deg=0.0,
            armed=self._armed,
            battery_pct=90.0,
            battery_voltage_v=15.8,
            battery_cell_voltages_v=[3.95, 3.95, 3.95, 3.95],
            battery_current_a=5.0 if self._armed else 0.2,
            battery_temp_c=29.0,
            battery_soh_pct=99.0,
            energy_remaining_wh=66.0,
            gps_fix_type=3,
            satellites=14,
            hdop=0.8,
            ekf_variance=0.02,
            vio_confidence=None,
            imu_health=HealthStatus.HEALTHY,
            compass_health=HealthStatus.HEALTHY,
            rc_rssi_pct=90.0,
            beacon_rssi_dbm=None,
            link_quality_pct=98.0,
            wind_est_vx_vy_mps=None,
            free_storage_mb=20000,
            remote_id_status=self._broadcast_remote_id(),
            sensor_health={"ardupilot": HealthStatus.HEALTHY},
            active_mode=self._mode,
        )

    async def disconnect(self) -> None:
        self._connected = False
