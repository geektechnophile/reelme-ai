"""Unit tests for scene-env-classifier & tighten-only Layer 3 overrides (S9-T2)."""

from drone_contracts.enums import ActivityProfile
from drone_contracts.telemetry import AcousticQuietProfile, SafetyProfile
from dynamic_config_loader.merge import merge_layers
from dynamic_config_loader.models import ConfigBundle
from scene_env_classifier import (
    SceneEnvironmentClassifier,
    SceneObservation,
    SceneTag,
    build_layer3_patch,
)


def _base_profile() -> SafetyProfile:
    return SafetyProfile(
        profile_id="s9_scene",
        activity_profile=ActivityProfile.CASUAL,
        max_speed_mps=8.0,
        max_alt_agl_m=60.0,
        min_safe_alt_agl_m=1.5,
        max_tilt_deg=35.0,
        max_descent_rate_mps=3.0,
        max_wind_mps=12.0,
        min_clearance_m=1.5,
        hard_stop_clearance_m=0.6,
        min_cell_voltage_v=3.45,
        reserve_energy_wh=15.0,
        min_gps_fix=3,
        min_sats=8,
        max_hdop=2.0,
        manual_heartbeat_timeout_ms=250,
        link_loss_hover_wait_s=5.0,
        command_ttl_ms=250,
        telemetry_stale_ms=250,
        min_free_storage_mb=256,
        vlos_max_range_m=500.0,
        allow_crowd_overflight=True,
        bystander_blur_mandatory=True,
        acoustic_quiet_profile=AcousticQuietProfile(enabled=False, max_tip_speed_ratio=0.95, min_standoff_m=5.0),
        retention_ttl_days=30,
    )


def test_scene_tags_quiet_profile_and_tighten_only_merge() -> None:
    base = _base_profile()
    clf = SceneEnvironmentClassifier(smoothing_window=3)

    open_cls = clf.classify_frame(SceneObservation())
    assert open_cls.primary_tag == SceneTag.OPEN_FIELD
    assert open_cls.quiet_profile_required is False
    assert open_cls.inference_ms < 35.0

    # Heritage + crowd + alley + water + canopy + low-vis
    hazard_cls = clf.classify_frame(
        SceneObservation(
            heritage_zone=True,
            crowd_count=12,
            visibility_m=30.0,
            wall_proximity_m=2.5,
            canopy_density=0.7,
            water_fraction=0.6,
        )
    )
    assert hazard_cls.quiet_profile_required is True
    for expected in (
        SceneTag.HERITAGE_QUIET,
        SceneTag.CROWD,
        SceneTag.LOW_VIS,
        SceneTag.NARROW_ALLEY,
        SceneTag.FOREST_CANOPY,
        SceneTag.WATER,
    ):
        assert expected in hazard_cls.tags

    patch = build_layer3_patch(hazard_cls, base)
    bundle = ConfigBundle(
        bundle_id="scene_test",
        config_version=1,
        issued_utc_s=1_700_000_000,
        expires_utc_s=1_700_086_400,
        hardware_root=base,
        dynamic_scene=patch,
    )
    merged, _ = merge_layers(bundle)
    assert merged.max_speed_mps <= base.max_speed_mps * 0.45
    assert merged.min_clearance_m >= base.min_clearance_m * 1.5
    assert merged.max_alt_agl_m < base.max_alt_agl_m
    assert merged.allow_crowd_overflight is False
    assert merged.acoustic_quiet_profile.enabled is True
    assert merged.acoustic_quiet_profile.max_tip_speed_ratio == 0.72


def test_unknown_conservative_fallback_on_unhealthy_sensor() -> None:
    base = _base_profile()
    clf = SceneEnvironmentClassifier()
    res = clf.classify_frame(SceneObservation(sensor_healthy=False, confidence_hint=0.1))
    assert SceneTag.UNKNOWN in res.tags
    patch = build_layer3_patch(res, base)
    assert patch.max_speed_mps is not None and patch.max_speed_mps < base.max_speed_mps
    assert patch.min_clearance_m is not None and patch.min_clearance_m > base.min_clearance_m
