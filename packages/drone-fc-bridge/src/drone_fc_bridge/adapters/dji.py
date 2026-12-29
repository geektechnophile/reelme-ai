"""DJI Mobile/PSDK boundary contract wrapper stub conforming to DroneAdapter (S3-T4, BR-32)."""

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


class DjiSdkAdapter(DroneAdapter):
    """Multi-vendor DJI PSDK/MSDK wrapper (accepts WORLD_ENU & translates via transforms.py)."""

    def __init__(self, context: ExecutionContext) -> None:
        self._context = context
        self._connected = False
        self._armed = False
        self._alt_agl_m = 0.0
        self._mode = ArbiterMode.IDLE

    @property
    def control_frame(self) -> CoordinateFrame:
        return CoordinateFrame.WORLD_ENU

    def _require(self) -> None:
        if not self._connected:
            raise AdapterError("DjiSdkAdapter is not connected")

    async def connect(self) -> None:
        self._connected = True

    async def arm(self) -> None:
        self._require()
        self._armed = True

    async def disarm(self) -> None:
        self._require()
        self._armed = False
        self._mode = ArbiterMode.IDLE

    async def takeoff(self, target_alt_agl_m: float) -> None:
        self._require()
        if not self._armed:
            raise AdapterError("Cannot takeoff before arming")
        self._alt_agl_m = target_alt_agl_m
        self._mode = ArbiterMode.HOVER

    async def land(self) -> None:
        self._require()
        self._alt_agl_m = 0.0
        self._armed = False
        self._mode = ArbiterMode.IDLE

    async def return_to_home(self) -> None:
        self._require()
        self._mode = ArbiterMode.RTH

    async def emergency_motor_cut(self) -> None:
        self._require()
        self._armed = False
        self._mode = ArbiterMode.ESTOP

    async def send_velocity(self, cmd: VelocityCommand) -> None:
        self._require()
        if cmd.frame_id != CoordinateFrame.WORLD_ENU:
            raise FrameViolationError(
                f"DjiSdkAdapter requires WORLD_ENU velocity, got {cmd.frame_id.value}"
            )
        if not self._armed:
            raise AdapterError("Cannot send velocity while disarmed")
        self._mode = ArbiterMode.AUTO_FOLLOW

    async def get_rc_override_state(self) -> RcOverrideState:
        self._require()
        return RcOverrideState(linked=True, override_active=False, kill_switch_engaged=False, rssi_pct=95.0)

    async def telemetry_stream(self) -> AsyncIterator[TelemetryFrame]:
        self._require()
        yield TelemetryFrame(
            timestamp=DualTimestamp(
                monotonic_ns=time.monotonic_ns(),
                utc_wall_ns=time.time_ns(),
                clock_source=ClockSource.FC_SYNC,
                clock_uncertainty_ms=1.5,
            ),
            context=self._context,
            frame_id=CoordinateFrame.WORLD_ENU,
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
            battery_pct=88.0,
            battery_voltage_v=15.7,
            battery_cell_voltages_v=[3.925, 3.925, 3.925, 3.925],
            battery_current_a=4.5 if self._armed else 0.2,
            battery_temp_c=30.0,
            battery_soh_pct=97.0,
            energy_remaining_wh=64.0,
            gps_fix_type=3,
            satellites=16,
            hdop=0.7,
            ekf_variance=0.01,
            vio_confidence=0.92,
            imu_health=HealthStatus.HEALTHY,
            compass_health=HealthStatus.HEALTHY,
            rc_rssi_pct=95.0,
            beacon_rssi_dbm=None,
            link_quality_pct=99.0,
            wind_est_vx_vy_mps=None,
            free_storage_mb=25000,
            remote_id_status=RemoteIdStatus.OK,
            sensor_health={"dji_psdk": HealthStatus.HEALTHY},
            active_mode=self._mode,
        )

    async def disconnect(self) -> None:
        self._connected = False
