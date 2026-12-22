"""Unit tests for x500_360cam cubemap rig & video-360-stitcher (S10-T1 & S10-T2)."""

import importlib.util
from pathlib import Path

import numpy as np

from video_360_stitcher import (
    C6X1_FACE_ORDER,
    FaceFrame,
    FrameSyncQueue,
    Insta360MediaSdkAdapter,
    MeiLensCalibration,
    OpenDualFisheyeAdapter,
    build_ffmpeg_v360_command,
    c6x1_to_equirectangular,
    compose_c6x1,
    exposure_match_gain,
    select_encoder,
)


def _load_rig_exporter() -> object:
    path = Path("sim/models/x500_360cam/export_cubemap_calibration.py")
    spec = importlib.util.spec_from_file_location("export_cubemap_calibration", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_cubemap_rig_calibration_export_and_clock_skew() -> None:
    mod = _load_rig_exporter()
    cal = mod.export_cubemap_calibration(resolution_px=1280, imu_samples=5)  # type: ignore[attr-defined]
    assert cal["exposure_lock"]["ae_locked"] is True
    assert len(cal["faces"]) == 6
    assert len(cal["imu_track"]) == 5
    ok, skew = mod.check_face_clock_skew_ms(  # type: ignore[attr-defined]
        {name: 1_000_000_000 + i * 100_000 for i, name in enumerate(C6X1_FACE_ORDER)}
    )
    assert ok is True and skew <= 1.0
    bad_ok, _ = mod.check_face_clock_skew_ms({"front": 100})  # type: ignore[attr-defined]
    assert bad_ok is False


def test_frame_sync_queue_compositor_equirect_and_degradation() -> None:
    queue = FrameSyncQueue(max_skew_ms=1.0)
    colors = {
        "front": (220, 40, 40),
        "right": (40, 220, 40),
        "back": (40, 40, 220),
        "left": (220, 220, 40),
        "up": (220, 220, 220),
        "down": (60, 60, 60),
    }
    synced = None
    for i, name in enumerate(C6X1_FACE_ORDER):
        img = np.full((16, 16, 3), colors[name], dtype=np.uint8)
        synced = queue.push(FaceFrame(face=name, frame_id=1, timestamp_ns=1_000_000_000 + i * 50_000, image=img))
    assert synced is not None and synced.degraded is False and synced.clock_skew_ms < 1.0

    # Missing face + clock skew > 1 ms -> graceful neutral gray degradation warning
    assert queue.push(FaceFrame(face="front", frame_id=2, timestamp_ns=1_000_000_000, image=np.full((16, 16, 3), 200, dtype=np.uint8))) is None
    assert queue.push(FaceFrame(face="left", frame_id=2, timestamp_ns=1_005_000_000, image=np.full((16, 16, 3), 100, dtype=np.uint8))) is None
    degraded = queue.flush_incomplete(2)
    assert degraded is not None and degraded.degraded is True
    assert any("MISSING_OR_CORRUPT_FACE" in w for w in degraded.warnings)
    assert any("CLOCK_SKEW_EXCEEDED" in w for w in degraded.warnings)
    assert int(degraded.faces["back"].mean()) == 128

    # Exposure match + c6x1 strip + equirectangular projection
    unbalanced = {
        "front": np.full((16, 16, 3), 50, dtype=np.uint8),
        "right": np.full((16, 16, 3), 150, dtype=np.uint8),
        "back": np.full((16, 16, 3), 100, dtype=np.uint8),
        "left": np.full((16, 16, 3), 100, dtype=np.uint8),
        "up": np.full((16, 16, 3), 100, dtype=np.uint8),
        "down": np.full((16, 16, 3), 100, dtype=np.uint8),
    }
    matched = exposure_match_gain(unbalanced)
    assert abs(float(matched["front"].mean()) - float(matched["right"].mean())) < 3.0

    strip = compose_c6x1(synced, match_exposure=False, feather_px=2)
    assert strip.shape == (16, 96, 3)
    eq = c6x1_to_equirectangular(strip, out_width=128, out_height=64)
    assert eq.shape == (64, 128, 3)
    # Seamless ±180° wrap: leftmost and rightmost edges hit the same back hemisphere
    assert int(eq[32, 0, 2]) > 150 and int(eq[32, -1, 2]) > 150


def test_encoder_adapters_and_dual_fisheye_adapters(tmp_path: Path) -> None:
    nv = select_encoder("PROFILE_A_RTX4070", nvenc_available=True)
    cpu = select_encoder("PROFILE_B2_RPI5", nvenc_available=False)
    cloud = select_encoder("PROFILE_C_CLOUD")
    assert nv.spec.codec_name == "hevc_nvenc" and nv.spec.is_hardware_accelerated is True
    assert cpu.spec.codec_name == "libx264" and cpu.spec.is_hardware_accelerated is False
    assert cloud.spec.cloud_offload is True

    cmd = build_ffmpeg_v360_command(
        input_c6x1_path="strip.raw",
        output_mp4_path="out.mp4",
        encoder=nv,
    )
    assert "v360=input=c6x1:output=equirect:w=3840:h=1920" in cmd
    assert "hevc_nvenc" in cmd
    assert "-c:v" in cpu.ffmpeg_video_args(bitrate_mbps=6.0)
    assert cloud.ffmpeg_video_args(bitrate_mbps=10.0) == ["-c:v", "copy"]

    # Insta360 binary isolation worker stub
    insta = Insta360MediaSdkAdapter()
    r_missing = insta.stitch_insv(tmp_path / "in.insv", tmp_path / "out.mp4")
    assert r_missing.ok is False and r_missing.warning is not None
    fake_bin = tmp_path / "insta_sdk"
    fake_bin.write_text("stub", encoding="utf-8")
    assert Insta360MediaSdkAdapter(fake_bin).stitch_insv(tmp_path / "a", tmp_path / "b").ok is True

    # OpenDualFisheyeAdapter with IMU gravity leveling & rolling-shutter fix
    cal = MeiLensCalibration(xi=1.0, fx=28.0, fy=28.0, cx=32.0, cy=32.0)
    adapter = OpenDualFisheyeAdapter(cal, cal)
    front = np.full((64, 64, 3), (200, 50, 50), dtype=np.uint8)
    back = np.full((64, 64, 3), (50, 50, 200), dtype=np.uint8)
    stitched = adapter.stitch_pair(
        front,
        back,
        out_width=64,
        out_height=32,
        imu_quat_wxyz=(0.996, 0.0, 0.087, 0.0),
        angular_rate_pitch_rps=0.5,
    )
    assert stitched.shape == (32, 64, 3)
    assert int(stitched[16, 32, 0]) == 200  # center views front hemisphere
    assert int(stitched[16, 0, 2]) == 200   # ±180° seam views back hemisphere
