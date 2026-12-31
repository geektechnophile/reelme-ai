"""Gate 3 & unit tests for mission-bundle-sdk: real SIGKILL recovery, <30ms sync & resumable S3 upload (S11)."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from drone_contracts.bundle import CameraCalibration
from drone_contracts.common import ExecutionContext
from drone_contracts.enums import WalRecoveryState
from mission_bundle_sdk import (
    BundleUploader,
    CrashSafeBundleRecorder,
    InMemoryS3MultipartStore,
    MissionBundleLoader,
    SqliteOfflineUploadQueue,
    recover_unclean_bundle,
    slerp_angle_deg,
    slerp_quaternion,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _workspace_env() -> dict[str, str]:
    """Environment for child processes that must import the workspace packages.

    Uses ``packages/*/src`` explicitly so the test is reproducible without an editable
    install (``uv sync``), and keeps the inherited environment for everything else.
    """
    src_dirs = [str(path) for path in sorted((_REPO_ROOT / "packages").glob("*/src"))]
    inherited = os.environ.get("PYTHONPATH", "")
    parts = [str(_REPO_ROOT), *src_dirs]
    if inherited:
        parts.append(inherited)
    return {**os.environ, "PYTHONPATH": os.pathsep.join(parts)}


def _ctx() -> ExecutionContext:
    return ExecutionContext(
        tenant_id="tenant_g3",
        org_id="org_g3",
        user_id="pilot_g3",
        drone_id="drn_g3",
        session_id="sess_g3",
        mission_id="msn_g3",
        command_id="cmd_g3",
        correlation_id="corr_g3",
    )


def _cal() -> CameraCalibration:
    return CameraCalibration(
        intrinsics_fx_fy_cx_cy=(512.0, 512.0, 512.0, 512.0),
        distortion_coeffs=[0.0, 0.0, 0.0, 0.0, 0.0],
        lens_guard_installed=False,
        extrinsics_body_to_cam_xyz_m=(0.0, 0.0, 0.08),
        extrinsics_body_to_cam_rpy_deg=(0.0, 0.0, 0.0),
    )


def test_gate3_3min_bundle_sync_slerp_and_audio_consent(tmp_path: Path) -> None:
    bundle_dir = tmp_path / "bundle_3min"
    rec = CrashSafeBundleRecorder(
        bundle_dir,
        bundle_id="bnd_3min",
        context=_ctx(),
        camera_calibration=_cal(),
        audio_consent_status="STRIPPED_DEFAULT",
        min_free_storage_mb=1.0,
    )
    with pytest.raises(PermissionError):
        rec.write_audio_track(b"raw_voice")

    t0 = 1_700_000_000_000_000_000
    # 90 x 2 s segments = 180 s (3-min flight)
    for i in range(90):
        rec.write_segment(
            f"seg-payload-{i:03d}".encode(),
            start_utc_ns=t0 + i * 2_000_000_000,
            end_utc_ns=t0 + (i + 1) * 2_000_000_000,
        )
    # 9,000 telemetry samples at 50 Hz with <=12 ms frame skew + ±180° yaw crossing
    for k in range(9000):
        ts = t0 + k * 20_000_000
        yaw = 175.0 if k < 4500 else -175.0
        rec.append_telemetry(
            monotonic_ns=k * 20_000_000,
            utc_wall_ns=ts,
            frame_utc_ns=ts + (k % 12) * 1_000_000,
            yaw_deg=yaw,
            x_m=float(k) * 0.01,
        )
    rec.append_imu(monotonic_ns=0, utc_wall_ns=t0, quat_wxyz=(1.0, 0.0, 0.0, 0.0))
    manifest = rec.close(sync_offset_ms=2.0, max_sync_skew_ms=11.0)
    assert manifest.wal_recovery_state == WalRecoveryState.CLEAN

    loader = MissionBundleLoader(bundle_dir)
    assert loader.validate_integrity() == []
    sync = loader.verify_sync(max_allowed_skew_ms=30.0)
    assert sync.ok is True and sync.sample_count == 9000 and sync.max_skew_ms < 30.0

    # Yaw-wrap-safe SLERP across +175° -> -175° midpoint MUST be ±180°, never 0°
    mid = loader.interpolate_pose(t0 + 4499 * 20_000_000 + 10_000_000)
    assert abs(abs(mid["yaw_deg"]) - 180.0) < 0.01
    assert abs(abs(slerp_angle_deg(175.0, -175.0, 0.5)) - 180.0) < 0.01
    q_mid = slerp_quaternion((1.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0), 0.5)
    assert abs(sum(c * c for c in q_mid) - 1.0) < 1e-6


def test_hard_sigkill_mid_recording_recovers_all_committed_segments(tmp_path: Path) -> None:
    bundle_dir = tmp_path / "sigkill_bundle"
    script = f"""
import time
from pathlib import Path
from drone_contracts.bundle import CameraCalibration
from drone_contracts.common import ExecutionContext
from mission_bundle_sdk import CrashSafeBundleRecorder

rec = CrashSafeBundleRecorder(
    Path({str(bundle_dir)!r}),
    bundle_id="bnd_kill",
    context=ExecutionContext(
        tenant_id="t", org_id="o", user_id="u", drone_id="d",
        session_id="s", mission_id="m", command_id="cmd", correlation_id="c",
    ),
    camera_calibration=CameraCalibration(
        intrinsics_fx_fy_cx_cy=(512.0, 512.0, 512.0, 512.0),
        distortion_coeffs=[0.0]*5, lens_guard_installed=False,
        extrinsics_body_to_cam_xyz_m=(0.0, 0.0, 0.08),
        extrinsics_body_to_cam_rpy_deg=(0.0, 0.0, 0.0),
    ),
    min_free_storage_mb=1.0,
)
t0 = 1_700_000_000_000_000_000
for i in range(40):
    rec.write_segment(f"chunk-{{i}}".encode()*64, start_utc_ns=t0+i*1_000_000_000, end_utc_ns=t0+(i+1)*1_000_000_000)
print("READY_FOR_KILL", flush=True)
time.sleep(30)
"""
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        stdout=subprocess.PIPE,
        text=True,
        env=_workspace_env(),
    )
    assert proc.stdout is not None
    line = proc.stdout.readline().strip()
    assert line == "READY_FOR_KILL"
    # Simulate sudden mid-recording power loss / SIGKILL + torn .tmp file
    (bundle_dir / "segments" / "seg_00040.mp4.tmp").write_bytes(b"torn-partial")
    os.kill(proc.pid, signal.SIGKILL)
    proc.wait(timeout=5)
    time.sleep(0.05)

    assert not (bundle_dir / "manifest.json").exists()
    recovered = recover_unclean_bundle(bundle_dir)
    assert recovered.wal_recovery_state == WalRecoveryState.RECOVERED
    assert len(recovered.segments) == 40
    assert len(recovered.segments) / 40.0 >= 0.97
    assert not list((bundle_dir / "segments").glob("*.tmp"))

    loader = MissionBundleLoader(bundle_dir)
    assert loader.validate_integrity() == []


def test_resumable_multipart_upload_survives_disconnect_and_wifi_only(tmp_path: Path) -> None:
    payload = tmp_path / "bundle.bin"
    raw = os.urandom(5 * 1024 + 123)
    payload.write_bytes(raw)

    db_path = tmp_path / "offline_queue.db"
    # Fail network on upload_part call #3
    store = InMemoryS3MultipartStore(fail_on_call_numbers={3})

    # Wi-Fi-only policy blocks cellular upload
    q1 = SqliteOfflineUploadQueue(db_path)
    up_wifi = BundleUploader(store, q1, part_size_bytes=1024, wifi_only=True)
    held = up_wifi.upload_file(bundle_id="b1", object_key="tenant/b1.bin", payload_path=payload, on_wifi=False)
    assert held.completed is False and held.parts_uploaded_this_run == 0

    # First attempt uploads parts 1 & 2, disconnects on part 3
    up1 = BundleUploader(store, q1, part_size_bytes=1024, wifi_only=False)
    attempt1 = up1.upload_file(bundle_id="b1", object_key="tenant/b1.bin", payload_path=payload, on_wifi=True)
    assert attempt1.completed is False
    assert attempt1.parts_uploaded_this_run == 2
    assert attempt1.backoff_s == 1.0
    q1.close()

    # Reopen SQLite queue simulating app restart; resume strictly skips parts 1 & 2!
    q2 = SqliteOfflineUploadQueue(db_path)
    up2 = BundleUploader(store, q2, part_size_bytes=1024, wifi_only=False)
    attempt2 = up2.upload_file(bundle_id="b1", object_key="tenant/b1.bin", payload_path=payload, on_wifi=True)
    assert attempt2.completed is True
    assert attempt2.parts_skipped_cached == 2
    assert attempt2.parts_uploaded_this_run == 4  # parts 3..6
    assert store.completed_objects["tenant/b1.bin"] == raw
    assert [pn for _, pn in store.uploaded_part_history] == [1, 2, 3, 4, 5, 6]

    # Idempotent repeat returns completed immediately
    repeat = up2.upload_file(bundle_id="b1", object_key="tenant/b1.bin", payload_path=payload, on_wifi=True)
    assert repeat.completed is True and repeat.parts_uploaded_this_run == 0
    q2.close()
