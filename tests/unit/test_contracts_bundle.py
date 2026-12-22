"""Unit tests for S1-T4 crash-safe segmented MissionBundleManifest integrity validator."""

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from drone_contracts import (
    BundleSegment,
    BundleSourceType,
    CameraCalibration,
    ContainerFormat,
    ExecutionContext,
    MissionBundleManifest,
    PrivacyFlags,
    WalRecoveryState,
    validate_bundle_integrity,
)


def _make_manifest(
    sha0: str,
    sha1: str,
    *,
    wal_state: WalRecoveryState = WalRecoveryState.CLEAN,
    expiry: datetime | None = None,
) -> MissionBundleManifest:
    now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    return MissionBundleManifest(
        bundle_id="bnd_042",
        context=ExecutionContext(
            tenant_id="tnt_1",
            org_id="org_1",
            user_id="usr_1",
            drone_id="drn_1",
            session_id="ses_1",
            mission_id="msn_42",
            command_id="cmd_1",
            correlation_id="cor_1",
        ),
        created_at_utc=now,
        source_type=BundleSourceType.SIM_GAZEBO,
        container_format=ContainerFormat.FMP4_SEGMENTED,
        segments=[
            BundleSegment(
                index=0,
                path="seg_000.mp4",
                start_utc_ns=1000,
                end_utc_ns=2000,
                sha256=sha0,
                byte_size=5,
            ),
            BundleSegment(
                index=1,
                path="seg_001.mp4",
                start_utc_ns=2000,
                end_utc_ns=3000,
                sha256=sha1,
                byte_size=5,
            ),
        ],
        wal_recovery_state=wal_state,
        telemetry_path="telemetry.jsonl",
        imu_track_path="imu.jsonl",
        audio_path=None,
        camera_calibration=CameraCalibration(
            intrinsics_fx_fy_cx_cy=(512.0, 512.0, 512.0, 512.0),
            distortion_coeffs=[0.0, 0.0, 0.0, 0.0],
            lens_guard_installed=False,
            extrinsics_body_to_cam_xyz_m=(0.0, 0.0, 0.05),
            extrinsics_body_to_cam_rpy_deg=(0.0, 0.0, 0.0),
        ),
        sync_offset_ms=4.2,
        max_sync_skew_ms=11.5,
        privacy_flags=PrivacyFlags(
            bystander_blur_required=True,
            blur_applied=False,
            audio_consent_status="STRIPPED_DEFAULT",
            retention_expiry_utc=expiry or (now + timedelta(days=30)),
            no_capture_zones_applied=["school_zone_01"],
        ),
    )


def test_bundle_integrity_valid_and_all_failure_modes(tmp_path: Path) -> None:
    d0 = b"seg0!"
    d1 = b"seg1!"
    (tmp_path / "seg_000.mp4").write_bytes(d0)
    (tmp_path / "seg_001.mp4").write_bytes(d1)
    h0 = hashlib.sha256(d0).hexdigest()
    h1 = hashlib.sha256(d1).hexdigest()
    now = datetime(2026, 12, 22, 13, 0, tzinfo=UTC)

    valid = _make_manifest(h0, h1)
    assert validate_bundle_integrity(valid, tmp_path, now_utc=now) == []

    # Incomplete WAL + naive expired TTL + missing file + SHA mismatch
    (tmp_path / "seg_001.mp4").unlink()
    (tmp_path / "seg_000.mp4").write_bytes(b"TAMPR")
    bad = _make_manifest(
        h0,
        h1,
        wal_state=WalRecoveryState.INCOMPLETE,
        expiry=datetime(2026, 12, 20, 0, 0),  # naive past datetime
    )
    errs = validate_bundle_integrity(bad, tmp_path, now_utc=now)
    assert any("INCOMPLETE" in e for e in errs)
    assert any("TTL expired" in e for e in errs)
    assert any("SHA-256 mismatch" in e for e in errs)
    assert any("Missing segment" in e for e in errs)


def test_segment_validation_errors() -> None:
    good_sha = "a" * 64
    with pytest.raises(ValidationError):
        BundleSegment(index=0, path="s.mp4", start_utc_ns=10, end_utc_ns=20, sha256="BAD", byte_size=1)
    with pytest.raises(ValidationError):
        BundleSegment(index=0, path="s.mp4", start_utc_ns=20, end_utc_ns=10, sha256=good_sha, byte_size=1)
    m = _make_manifest(good_sha, good_sha)
    data = m.model_dump()
    data["segments"][1]["index"] = 5
    with pytest.raises(ValidationError, match="contiguous"):
        MissionBundleManifest.model_validate(data)
