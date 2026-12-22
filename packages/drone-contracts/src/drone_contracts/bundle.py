"""Crash-safe segmented MissionBundleManifest contracts & integrity validators."""

import hashlib
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator

from drone_contracts.common import ExecutionContext, StrictModel, VersionedRootModel
from drone_contracts.enums import BundleSourceType, ContainerFormat, WalRecoveryState

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
MountType = Literal["GIMBAL_DAMPED", "RIGID"]


class BundleSegment(StrictModel):
    index: int = Field(ge=0)
    path: str = Field(min_length=1)
    start_utc_ns: int = Field(gt=0)
    end_utc_ns: int = Field(gt=0)
    sha256: str
    byte_size: int = Field(gt=0)

    @field_validator("sha256")
    @classmethod
    def _check_sha(cls, value: str) -> str:
        if not _HEX64.match(value):
            raise ValueError("BundleSegment.sha256 must be 64 lowercase hex characters")
        return value

    @model_validator(mode="after")
    def _check_times(self) -> "BundleSegment":
        if self.end_utc_ns <= self.start_utc_ns:
            raise ValueError("BundleSegment end_utc_ns must exceed start_utc_ns")
        return self


class CameraCalibration(StrictModel):
    intrinsics_fx_fy_cx_cy: tuple[float, float, float, float]
    distortion_coeffs: list[float]
    lens_guard_installed: bool
    extrinsics_body_to_cam_xyz_m: tuple[float, float, float]
    extrinsics_body_to_cam_rpy_deg: tuple[float, float, float]
    mount_type: MountType = "GIMBAL_DAMPED"


class PrivacyFlags(StrictModel):
    bystander_blur_required: bool
    blur_applied: bool
    audio_consent_status: Literal["OPTED_IN", "STRIPPED_DEFAULT", "NONE"]
    retention_expiry_utc: datetime
    no_capture_zones_applied: list[str] = Field(default_factory=list)


class MissionBundleManifest(VersionedRootModel):
    """Power-loss resilient segmented 360° bundle manifest (S1-T4)."""

    bundle_id: str = Field(min_length=1)
    context: ExecutionContext
    created_at_utc: datetime
    source_type: BundleSourceType
    container_format: ContainerFormat
    segments: list[BundleSegment] = Field(min_length=1)
    wal_recovery_state: WalRecoveryState
    telemetry_path: str = Field(min_length=1)
    imu_track_path: str | None = None
    audio_path: str | None = None
    camera_calibration: CameraCalibration
    sync_offset_ms: float
    max_sync_skew_ms: float = Field(ge=0.0)
    privacy_flags: PrivacyFlags

    @model_validator(mode="after")
    def _validate_contiguous_indices(self) -> "MissionBundleManifest":
        indices = [seg.index for seg in self.segments]
        if indices != list(range(len(indices))):
            raise ValueError(f"BundleSegment indices must be contiguous 0..N-1, got {indices}")
        return self


def validate_bundle_integrity(
    manifest: MissionBundleManifest,
    bundle_root: Path,
    now_utc: datetime | None = None,
) -> list[str]:
    """Return list of integrity failures (empty list means valid & retention-active)."""
    errors: list[str] = []
    check_time = now_utc or datetime.now(tz=UTC)

    if manifest.wal_recovery_state == WalRecoveryState.INCOMPLETE:
        errors.append("WAL recovery state is INCOMPLETE; bundle requires recovery before processing")

    expiry = manifest.privacy_flags.retention_expiry_utc
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=UTC)
    if check_time >= expiry:
        errors.append(f"Bundle retention TTL expired at {expiry.isoformat()}")

    for seg in manifest.segments:
        seg_path = bundle_root / seg.path
        if not seg_path.is_file():
            errors.append(f"Missing segment file: {seg.path}")
            continue
        actual_hash = hashlib.sha256(seg_path.read_bytes()).hexdigest()
        if actual_hash != seg.sha256:
            errors.append(f"SHA-256 mismatch on segment {seg.index} ({seg.path})")

    return errors
