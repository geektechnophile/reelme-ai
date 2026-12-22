"""Core frame-safe telemetry, arbiter command, safety, beacon, action, audit & fleet schemas."""

from typing import Literal

from pydantic import Field, field_validator, model_validator

from drone_contracts.common import (
    DualTimestamp,
    ExecutionContext,
    StrictModel,
    VersionedRootModel,
    validate_policy_hash,
)
from drone_contracts.enums import (
    ActionEventType,
    ActivityProfile,
    AltitudeDatum,
    ArbiterMode,
    CommandSource,
    CoordinateFrame,
    HealthStatus,
    RemoteIdStatus,
    SubjectClass,
    ViolationSeverity,
)


class TelemetryFrame(VersionedRootModel):
    """Frame-tagged, dual-timestamped aircraft state emitted by DroneAdapter."""

    timestamp: DualTimestamp
    context: ExecutionContext
    frame_id: CoordinateFrame
    lat_deg: float = Field(ge=-90.0, le=90.0)
    lon_deg: float = Field(ge=-180.0, le=180.0)
    alt_m: float
    alt_datum: AltitudeDatum
    agl_m: float | None = Field(default=None, ge=0.0)
    vx_mps: float
    vy_mps: float
    vz_mps: float
    roll_deg: float = Field(ge=-180.0, le=180.0)
    pitch_deg: float = Field(ge=-180.0, le=180.0)
    yaw_deg: float = Field(ge=-180.0, le=180.0)
    armed: bool
    battery_pct: float = Field(ge=0.0, le=100.0)
    battery_voltage_v: float = Field(gt=0.0)
    battery_cell_voltages_v: list[float] = Field(min_length=1)
    battery_current_a: float
    battery_temp_c: float
    battery_soh_pct: float = Field(ge=0.0, le=100.0)
    energy_remaining_wh: float = Field(ge=0.0)
    gps_fix_type: int = Field(ge=0, le=6)
    satellites: int = Field(ge=0)
    hdop: float = Field(ge=0.0)
    ekf_variance: float = Field(ge=0.0)
    vio_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    imu_health: HealthStatus
    compass_health: HealthStatus
    rc_rssi_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    beacon_rssi_dbm: float | None = None
    link_quality_pct: float = Field(ge=0.0, le=100.0)
    wind_est_vx_vy_mps: tuple[float, float] | None = None
    free_storage_mb: int = Field(ge=0)
    remote_id_status: RemoteIdStatus
    sensor_health: dict[str, HealthStatus]
    active_mode: ArbiterMode

    @field_validator("frame_id")
    @classmethod
    def _reject_camera_frame_for_aircraft(cls, value: CoordinateFrame) -> CoordinateFrame:
        if value == CoordinateFrame.CAMERA_OPTICAL:
            raise ValueError("TelemetryFrame.frame_id cannot be CAMERA_OPTICAL")
        return value

    @field_validator("battery_cell_voltages_v")
    @classmethod
    def _validate_cells(cls, cells: list[float]) -> list[float]:
        for c in cells:
            if c <= 0.0 or c > 5.0:
                raise ValueError(f"Invalid LiPo/Li-Ion cell voltage: {c} V")
        return cells


class VelocityCommand(VersionedRootModel):
    """Explicitly frame-tagged motion command routed through ControlArbiter."""

    timestamp: DualTimestamp
    seq_num: int = Field(ge=0)
    nonce: str | None = Field(default=None, min_length=8)
    source: CommandSource
    priority: int = Field(ge=0, le=5)
    frame_id: CoordinateFrame
    vx_mps: float
    vy_mps: float
    vz_mps: float
    yaw_rate_dps: float
    ttl_ms: int = Field(gt=0)

    @field_validator("frame_id")
    @classmethod
    def _reject_optical_frame(cls, value: CoordinateFrame) -> CoordinateFrame:
        if value == CoordinateFrame.CAMERA_OPTICAL:
            raise ValueError("VelocityCommand.frame_id cannot be CAMERA_OPTICAL")
        return value


class Violation(StrictModel):
    code: str = Field(min_length=1)
    severity: ViolationSeverity
    field_path: str = Field(min_length=1)
    requested_value: str
    enforced_value: str
    layer: int = Field(ge=1, le=5)
    message: str = Field(min_length=1)


class SafetyEvent(VersionedRootModel):
    event_id: str = Field(min_length=1)
    timestamp: DualTimestamp
    code: str = Field(min_length=1)
    severity: HealthStatus
    recommended_mode: ArbiterMode | None = None
    details: str = Field(min_length=1)
    metric_value: float | None = None
    threshold_value: float | None = None


class AcousticQuietProfile(StrictModel):
    enabled: bool
    max_tip_speed_ratio: float = Field(gt=0.0, le=1.0)
    min_standoff_m: float = Field(gt=0.0)


class SafetyProfile(VersionedRootModel):
    """Effective merged policy scalars (loaded exclusively via DynamicConfigLoader)."""

    profile_id: str = Field(min_length=1)
    activity_profile: ActivityProfile
    max_speed_mps: float = Field(gt=0.0)
    max_alt_agl_m: float = Field(gt=0.0)
    min_safe_alt_agl_m: float = Field(ge=0.0)
    max_tilt_deg: float = Field(gt=0.0, le=75.0)
    max_descent_rate_mps: float = Field(gt=0.0)
    max_wind_mps: float = Field(gt=0.0)
    min_clearance_m: float = Field(gt=0.0)
    hard_stop_clearance_m: float = Field(gt=0.0)
    min_cell_voltage_v: float = Field(gt=2.5, le=4.2)
    reserve_energy_wh: float = Field(ge=0.0)
    min_gps_fix: int = Field(ge=0, le=6)
    min_sats: int = Field(ge=0)
    max_hdop: float = Field(gt=0.0)
    manual_heartbeat_timeout_ms: int = Field(gt=0)
    link_loss_hover_wait_s: float = Field(ge=0.0)
    command_ttl_ms: int = Field(gt=0)
    telemetry_stale_ms: int = Field(gt=0)
    min_free_storage_mb: int = Field(gt=0)
    vlos_max_range_m: float = Field(gt=0.0)
    allow_crowd_overflight: bool
    bystander_blur_mandatory: bool
    acoustic_quiet_profile: AcousticQuietProfile
    retention_ttl_days: int = Field(gt=0)

    @model_validator(mode="after")
    def _validate_consistency(self) -> "SafetyProfile":
        if self.min_safe_alt_agl_m >= self.max_alt_agl_m:
            raise ValueError("min_safe_alt_agl_m must be < max_alt_agl_m")
        if self.hard_stop_clearance_m > self.min_clearance_m:
            raise ValueError("hard_stop_clearance_m must be <= min_clearance_m")
        return self


class SubjectSelection(VersionedRootModel):
    timestamp: DualTimestamp
    context: ExecutionContext
    track_id: str = Field(min_length=1)
    subject_class: SubjectClass
    bbox_norm: tuple[float, float, float, float]
    beacon_id: str | None = None
    minor_guardian_consent_verified: bool = False

    @field_validator("bbox_norm")
    @classmethod
    def _validate_bbox(cls, box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        x1, y1, x2, y2 = box
        if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
            raise ValueError(f"bbox_norm must satisfy 0<=x1<x2<=1 and 0<=y1<y2<=1, got {box}")
        return box


class BeaconPose(VersionedRootModel):
    """Wearable BLE / UWB / GNSS beacon pose with explicit uncertainty."""

    beacon_id: str = Field(min_length=1)
    timestamp: DualTimestamp
    frame_id: CoordinateFrame
    lat_deg: float | None = Field(default=None, ge=-90.0, le=90.0)
    lon_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    x_m: float
    y_m: float
    z_m: float
    position_sigma_m: float = Field(ge=0.0)
    rssi_dbm: float
    source: Literal["BLE", "UWB", "GNSS", "FUSED"]
    sos_button_pressed: bool = False
    battery_pct: float = Field(ge=0.0, le=100.0)


class ActionEvent(VersionedRootModel):
    event_id: str = Field(min_length=1)
    timestamp: DualTimestamp
    event_type: ActionEventType
    confidence: float = Field(ge=0.0, le=1.0)
    subject_track_id: str | None = None
    duration_ms: int = Field(ge=0)


class CreatorStyleProfile(VersionedRootModel):
    """Erasable Layer 5 user style preference memory (never loosens Layers 1-4)."""

    style_profile_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    preferred_orbit_direction: Literal["left", "right", "auto"]
    preferred_pacing: Literal["calm", "balanced", "dynamic"]
    preferred_preset_id: str = Field(min_length=1)
    preferred_lut_id: str | None = None
    updated_utc_ns: int = Field(gt=0)


class AuditRecord(VersionedRootModel):
    """Append-only SHA-256 hash-chained flight black-box ledger entry."""

    record_id: str = Field(min_length=1)
    timestamp: DualTimestamp
    context: ExecutionContext
    event_category: Literal[
        "MODE_TRANSITION",
        "AI_PLAN",
        "GUARDRAIL_DECISION",
        "CONFIG_RELOAD",
        "PREFLIGHT_ATTESTATION",
        "ERASURE_TOMBSTONE",
    ]
    policy_hash: str
    payload_digest_sha256: str
    prev_hash: str
    entry_hash: str
    summary: str = Field(min_length=1)

    @field_validator("policy_hash")
    @classmethod
    def _validate_ph(cls, value: str) -> str:
        return validate_policy_hash(value)


class FleetAssignment(VersionedRootModel):
    """Feature-flagged multi-drone enterprise assignment contract (BR-32)."""

    assignment_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    drone_id: str = Field(min_length=1)
    mission_id: str = Field(min_length=1)
    assigned_utc_ns: int = Field(gt=0)
    status: Literal["SCHEDULED", "ACTIVE", "COMPLETED", "CANCELLED"]


class AirspaceSlotReservation(VersionedRootModel):
    """Feature-flagged 4D (x, y, z, t) airspace slot reservation (enterprise_fleet, BR-32)."""

    reservation_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    drone_id: str = Field(min_length=1)
    frame_id: CoordinateFrame
    min_x_m: float
    max_x_m: float
    min_y_m: float
    max_y_m: float
    min_z_m: float
    max_z_m: float
    start_utc_ns: int = Field(gt=0)
    end_utc_ns: int = Field(gt=0)

    @model_validator(mode="after")
    def _validate_4d_bounds(self) -> "AirspaceSlotReservation":
        if self.min_x_m >= self.max_x_m or self.min_y_m >= self.max_y_m or self.min_z_m >= self.max_z_m:
            raise ValueError("3D bounding volume must have min < max on all axes")
        if self.start_utc_ns >= self.end_utc_ns:
            raise ValueError("start_utc_ns must be < end_utc_ns")
        if self.frame_id not in (CoordinateFrame.WORLD_ENU, CoordinateFrame.WORLD_NED):
            raise ValueError("AirspaceSlotReservation requires WORLD_ENU or WORLD_NED frame")
        return self


def assert_compatible_frame(telemetry: TelemetryFrame, command: VelocityCommand) -> None:
    """Reject velocity command whose frame does not match telemetry control frame."""
    if telemetry.frame_id != command.frame_id:
        raise ValueError(
            f"Frame mismatch: telemetry is {telemetry.frame_id.value}, "
            f"command is {command.frame_id.value}. Convert via transforms.py first."
        )
