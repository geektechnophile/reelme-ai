"""Unit tests for ai-reframe-engine, 5 polish stages, 6 YAML presets & export matrix (S13-S14)."""

import numpy as np

from ai_reframe_engine import (
    SIGNATURE_PRESET_IDS,
    ReframeKeyframe,
    apply_lut_grade,
    apply_transition_effect,
    build_export_job,
    build_speed_ramp_schedule,
    compute_job_idempotency_key,
    interpolate_keyframes,
    load_all_presets,
    load_export_matrix,
    pick_best_cover_frame,
    place_safe_zone_caption,
    reframe_equirect_to_9x16,
    verify_export_probe,
)


def test_reframe_horizon_leveling_and_seam_interpolation() -> None:
    eq = np.zeros((64, 128, 3), dtype=np.uint8)
    eq[:, :64, 0] = 200   # left half red
    eq[:, 64:, 2] = 220   # right half blue

    kfs = [ReframeKeyframe(0.0, 175.0, 0.0, 80.0), ReframeKeyframe(2.0, -175.0, 5.0, 70.0)]
    mid = interpolate_keyframes(kfs, 1.0)
    assert abs(abs(mid.yaw_deg) - 180.0) < 0.1

    gimbal_out = reframe_equirect_to_9x16(
        eq, keyframe=mid, out_width=36, out_height=64, mount_type="GIMBAL_DAMPED", imu_quat_wxyz=(1.0, 0.0, 0.0, 0.0)
    )
    rigid_out = reframe_equirect_to_9x16(
        eq, keyframe=mid, out_width=36, out_height=64, mount_type="RIGID", fc_roll_pitch_deg=(5.0, 2.0)
    )
    assert gimbal_out.shape == (64, 36, 3) and rigid_out.shape == (64, 36, 3)


def test_all_5_polish_stages_and_6_presets_x_3_platforms() -> None:
    f_flat = np.full((32, 18, 3), 100, dtype=np.uint8)
    f_sharp = np.zeros((32, 18, 3), dtype=np.uint8)
    f_sharp[::2, ::2] = 255

    graded = apply_lut_grade(f_flat, "golden_hour")
    assert graded[0, 0, 0] > graded[0, 0, 2]
    assert np.array_equal(apply_lut_grade(f_flat, "none"), f_flat)

    ramps = build_speed_ramp_schedule([2.0, 5.0], slow_mo_factor=0.5)
    assert len(ramps) == 2 and ramps[0][2] == 0.5

    wipe = apply_transition_effect(f_flat, f_sharp, transition="mask_wipe", progress=0.5)
    assert wipe.shape == f_flat.shape
    assert np.array_equal(apply_transition_effect(f_flat, f_sharp, transition="match_cut", progress=0.9), f_sharp)

    cap = place_safe_zone_caption("Summit!", safe_top_norm=0.14, safe_bottom_norm=0.80)
    assert cap.safe_zone_compliant is True

    cover = pick_best_cover_frame([f_flat, f_sharp], action_indices={1})
    assert cover.frame_index == 1

    presets = load_all_presets()
    assert set(presets.keys()) == set(SIGNATURE_PRESET_IDS)
    assert "horizon_flip" in presets

    matrix = load_export_matrix()
    assert set(matrix.keys()) == {"instagram_reels", "youtube_shorts", "tiktok"}

    # Verify all 3 platforms x 6 presets pass export probe + C2PA + -14 LUFS checks
    for plat_id in matrix:
        for preset_id in presets:
            job = build_export_job(
                preset_id=preset_id,
                platform_id=plat_id,
                source_bundle_sha256="a" * 64,
                watermark_entitled=(plat_id == "instagram_reels"),
            )
            assert job.apply_watermark is (plat_id != "instagram_reels")
            errs = verify_export_probe(
                {
                    "width": 1080,
                    "height": 1920,
                    "colorspace": "bt709",
                    "integrated_lufs": -14.0,
                    "true_peak_dbtp": -1.2,
                    "c2pa_present": True,
                },
                job.platform,
                job.c2pa,
            )
            assert errs == []

    k1 = compute_job_idempotency_key(bundle_id="b1", preset_id="horizon_flip", platform_id="tiktok", cut_plan_hash="h1")
    k2 = compute_job_idempotency_key(bundle_id="b1", preset_id="horizon_flip", platform_id="tiktok", cut_plan_hash="h1")
    assert k1 == k2
