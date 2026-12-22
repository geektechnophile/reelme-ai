"""In-memory MockDroneAdapter simulating wind drift, voltage sag & frame validation (S3-T1)."""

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
from drone_fc_bridge.transforms import velocity_to_ned


class MockDroneAdapter(DroneAdapter):
    """Deterministic in-memory FC twin for contract, arbiter & guardrail tests (<2 s)."""

    def __init__(
        self,
        context: ExecutionContext,
        *,
        control_frame: CoordinateFrame = CoordinateFrame.WORLD_NED,
        wind_ned_mps: tuple[float, float] = (0.0, 0.0),
        initial_energy_wh: float = 74.0,
        cells: int = 4,
        base_home_amsl_m: float = 160.0,
    ) -> None:
        self._context = context
        self._control_frame = control_frame
        self._wind_ned_mps = wind_ned_mps
        self._energy_wh = initial_energy_wh
        self._capacity_wh = initial_energy_wh
        self._cells = cells
        self._home_amsl_m = base_home_amsl_m
        self._connected = False
        self._armed = False
        self._alt_agl_m = 0.0
        self._lat = 13.6288
        self._lon = 79.4192
        self._vel_ned = (0.0, 0.0, 0.0)
        self._yaw_deg = 0.0
        self._mode = ArbiterMode.IDLE
        self._rc = RcOverrideState(linked=True, override_active=False, kill_switch_engaged=False, rssi_pct=92.0)
        self.sent_commands: list[VelocityCommand] = []

    @property
    def control_frame(self) -> CoordinateFrame:
        return self._control_frame

    def set_rc_override(self, state: RcOverrideState) -> None:
        self._rc = state
        if state.kill_switch_engaged:
            self._armed = False
            self._mode = ArbiterMode.ESTOP

    def _require_connected(self) -> None:
        if not self._connected:
            raise AdapterError("Adapter is not connected")

    async def connect(self) -> None:
        self._connected = True

    async def arm(self) -> None:
        self._require_connected()
        if self._rc.kill_switch_engaged:
            raise AdapterError("Cannot arm while hardware kill switch is engaged")
        self._armed = True

    async def disarm(self) -> None:
        self._require_connected()
        self._armed = False
        self._vel_ned = (0.0, 0.0, 0.0)
        self._mode = ArbiterMode.IDLE

    async def takeoff(self, target_alt_agl_m: float) -> None:
        self._require_connected()
        if not self._armed:
            raise AdapterError("Cannot takeoff before arming")
        if target_alt_agl_m <= 0.0:
            raise AdapterError("target_alt_agl_m must be positive")
        self._alt_agl_m = target_alt_agl_m
        self._energy_wh = max(0.0, self._energy_wh - 0.15 * target_alt_agl_m)
        self._mode = ArbiterMode.HOVER

    async def land(self) -> None:
        self._require_connected()
        self._alt_agl_m = 0.0
        self._vel_ned = (0.0, 0.0, 0.0)
        self._armed = False
        self._mode = ArbiterMode.IDLE

    async def return_to_home(self) -> None:
        self._require_connected()
        self._mode = ArbiterMode.RTH
        self._vel_ned = (0.0, 0.0, 0.0)

    async def emergency_motor_cut(self) -> None:
        self._require_connected()
        self._armed = False
        self._vel_ned = (0.0, 0.0, 0.0)
        self._mode = ArbiterMode.ESTOP

    async def send_velocity(self, cmd: VelocityCommand) -> None:
        self._require_connected()
        if cmd.frame_id != self._control_frame:
            raise FrameViolationError(
                f"Expected frame {self._control_frame.value}, got {cmd.frame_id.value}"
            )
        if not self._armed:
            raise AdapterError("Cannot send velocity while disarmed")
        vn, ve, vd = velocity_to_ned(cmd.vx_mps, cmd.vy_mps, cmd.vz_mps, cmd.frame_id, self._yaw_deg)
        # Apply simple wind drift and ohmic drain simulation
        wn, we = self._wind_ned_mps
        self._vel_ned = (vn + wn * 0.05, ve + we * 0.05, vd)
        speed = (vn * vn + ve * ve + vd * vd) ** 0.5
        self._energy_wh = max(0.0, self._energy_wh - 0.01 * (1.0 + speed))
        self.sent_commands.append(cmd)

    async def get_rc_override_state(self) -> RcOverrideState:
        self._require_connected()
        return self._rc

    def snapshot_telemetry(self) -> TelemetryFrame:
        self._require_connected()
        soc = (self._energy_wh / self._capacity_wh) * 100.0 if self._capacity_wh > 0 else 0.0
        cell_v = max(2.9, 3.35 + 0.85 * (soc / 100.0))
        vx, vy, vz = self._vel_ned
        if self._control_frame == CoordinateFrame.WORLD_ENU:
            vx, vy, vz = (vy, vx, -vz)
        return TelemetryFrame(
            timestamp=DualTimestamp(
                monotonic_ns=time.monotonic_ns(),
                utc_wall_ns=time.time_ns(),
                clock_source=ClockSource.FC_SYNC,
                clock_uncertainty_ms=0.5,
            ),
            context=self._context,
            frame_id=self._control_frame,
            lat_deg=self._lat,
            lon_deg=self._lon,
            alt_m=self._home_amsl_m + self._alt_agl_m,
            alt_datum=AltitudeDatum.AMSL_WGS84,
            agl_m=self._alt_agl_m,
            vx_mps=vx,
            vy_mps=vy,
            vz_mps=vz,
            roll_deg=0.0,
            pitch_deg=0.0,
            yaw_deg=self._yaw_deg,
            armed=self._armed,
            battery_pct=soc,
            battery_voltage_v=cell_v * self._cells,
            battery_cell_voltages_v=[cell_v] * self._cells,
            battery_current_a=8.0 if self._armed else 0.3,
            battery_temp_c=31.0,
            battery_soh_pct=98.0,
            energy_remaining_wh=self._energy_wh,
            gps_fix_type=3,
            satellites=15,
            hdop=0.8,
            ekf_variance=0.02,
            vio_confidence=0.95,
            imu_health=HealthStatus.HEALTHY,
            compass_health=HealthStatus.HEALTHY,
            rc_rssi_pct=self._rc.rssi_pct,
            beacon_rssi_dbm=-60.0,
            link_quality_pct=99.0,
            wind_est_vx_vy_mps=self._wind_ned_mps,
            free_storage_mb=32000,
            remote_id_status=RemoteIdStatus.OK,
            sensor_health={"lidar": HealthStatus.HEALTHY, "tof": HealthStatus.HEALTHY},
            active_mode=self._mode,
        )

    async def telemetry_stream(self) -> AsyncIterator[TelemetryFrame]:
        yield self.snapshot_telemetry()

    async def disconnect(self) -> None:
        self._connected = False
