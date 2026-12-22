"""Unit tests for FlightSkillLibrary, signed allowlist, 6 MVP skills & 4D swarm pack (S6)."""

from importlib.metadata import EntryPoint

import pytest

from drone_contracts import (
    ActivityProfile,
    AirspaceSlotReservation,
    ClockSource,
    CoordinateFrame,
    DualTimestamp,
    SafetyProfile,
    SkillStatus,
)
from drone_contracts.skills import (
    ClimbRevealParams,
    DollyPullbackParams,
    FollowBehindParams,
    HoldPositionParams,
    OrbitSubjectParams,
    ReturnToHomeParams,
)
from drone_contracts.telemetry import AcousticQuietProfile
from drone_failsafe_monitor import EnergyModelParams
from drone_safety_guardrails import (
    AirspaceZone,
    GeofenceEngine,
    ManualClampConfig,
    NfzAwareRthPlanner,
    validate_and_repair_polygon,
)
from flight_skill_library import (
    MVP_CINEMATIC_SKILL_IDS,
    ClimbRevealSkill,
    DollyPullbackSkill,
    FeatureDisabledError,
    FeatureFlags,
    FollowBehindSkill,
    GridScanSpec,
    HelicalInspectSpec,
    HoldPositionSkill,
    OrbitSubjectSkill,
    ReturnToHomeSkill,
    SignedAllowlist,
    SkillContext,
    SkillRegistry,
    SwarmDeconflictionService,
    UntrustedPluginError,
    build_grid_scan_waypoints,
    build_helical_inspect_spec,
)


def _policy() -> SafetyProfile:
    return SafetyProfile(
        profile_id="s6_default",
        activity_profile=ActivityProfile.CASUAL,
        max_speed_mps=6.0,
        max_alt_agl_m=40.0,
        min_safe_alt_agl_m=1.5,
        max_tilt_deg=35.0,
        max_descent_rate_mps=6.0,
        max_wind_mps=10.0,
        min_clearance_m=2.0,
        hard_stop_clearance_m=1.0,
        min_cell_voltage_v=3.45,
        reserve_energy_wh=10.0,
        min_gps_fix=3,
        min_sats=8,
        max_hdop=2.0,
        manual_heartbeat_timeout_ms=1500,
        link_loss_hover_wait_s=5.0,
        command_ttl_ms=250,
        telemetry_stale_ms=500,
        min_free_storage_mb=2048,
        vlos_max_range_m=300.0,
        allow_crowd_overflight=False,
        bystander_blur_mandatory=True,
        acoustic_quiet_profile=AcousticQuietProfile(enabled=False, max_tip_speed_ratio=0.9, min_standoff_m=5.0),
        retention_ttl_days=30,
    )


def _energy() -> EnergyModelParams:
    return EnergyModelParams(
        mass_kg=1.28,
        hover_power_w=160.0,
        cruise_speed_mps=8.0,
        climb_speed_mps=2.5,
        descent_speed_mps=2.0,
        climb_power_multiplier=1.45,
        descent_power_multiplier=0.85,
        propulsion_efficiency=0.78,
        cold_temp_threshold_c=10.0,
        cold_temp_penalty_per_c=0.015,
        warn_margin_wh=5.0,
    )


def _ctx(*, rear_clearance_m: float = 10.0, drone_pos: tuple[float, float, float] = (0.0, 60.0, -10.0)) -> SkillContext:
    return SkillContext(
        now_timestamp=DualTimestamp(
            monotonic_ns=1_000_000,
            utc_wall_ns=1_800_000_000_000_000_000,
            clock_source=ClockSource.FC_SYNC,
            clock_uncertainty_ms=0.5,
        ),
        drone_pos_ned_m=drone_pos,
        target_pos_ned_m=(10.0, 60.0, 0.0),
        wind_ned_mps=(2.0, 0.0),
        rear_clearance_m=rear_clearance_m,
        policy=_policy(),
        energy_params=_energy(),
        home_pos_ned_m=(0.0, 0.0, 0.0),
        home_amsl_m=160.0,
        current_alt_amsl_m=170.0,
        seq_num=1,
    )


def test_registry_signed_allowlist_and_json_schema_export() -> None:
    alerts: list[str] = []
    allow = SignedAllowlist.from_names(MVP_CINEMATIC_SKILL_IDS)
    reg = SkillRegistry(allow, on_security_alert=alerts.append)
    reg.register_decorator()(FollowBehindSkill)
    reg.register(OrbitSubjectSkill)
    assert reg.get("follow_behind") is FollowBehindSkill
    assert "follow_behind" in reg.list_ids()
    schemas = reg.export_json_schemas()
    assert schemas["follow_behind"]["parameters_schema"]["additionalProperties"] is False

    # Unlisted plugin raises UntrustedPluginError & fires security alert
    class _EvilSkill(HoldPositionSkill):
        skill_id = "evil_arbitrary_exec"

    with pytest.raises(UntrustedPluginError, match="unlisted"):
        reg.register(_EvilSkill)
    assert any("evil_arbitrary_exec" in a for a in alerts)

    # Entry-point discovery filters unlisted plugins cleanly
    ep = EntryPoint(name="evil_ep", value="nonexistent:Obj", group="reelme.skills")
    assert reg.discover_entry_points([ep]) == []

    # Invalid allowlist signature rejects even valid skill names
    bad_reg = SkillRegistry(SignedAllowlist.from_names(["hold_position"], signature_valid=False))
    with pytest.raises(UntrustedPluginError, match="signature invalid"):
        bad_reg.register(HoldPositionSkill)

    with pytest.raises(KeyError):
        reg.get("missing_skill")


def test_all_six_mvp_skills_hooks_and_nfz_aware_rth() -> None:
    pol = _policy()
    en = _energy()
    follow = FollowBehindSkill(FollowBehindParams(distance_m=4.0, altitude_agl_m=5.0), duration_s=1.0, max_speed_mps=4.0, max_accel_mps2=3.0)
    follow.validate_params(pol)
    assert follow.estimate_energy_wh(en, (2.0, 0.0)) > 0.0
    c1 = follow.step(0.5, _ctx())
    assert c1 is not None and c1.frame_id == CoordinateFrame.WORLD_NED
    follow.pause()
    assert follow.step(0.5, _ctx()) is None
    follow.resume()
    c2 = follow.step(0.6, _ctx())
    assert c2 is not None and follow.is_complete() and follow.status == SkillStatus.COMPLETED
    assert len(follow.bookmarks) == 1

    orbit = OrbitSubjectSkill(OrbitSubjectParams(direction="right", angle_deg=180.0, radius_m=5.0), duration_s=10.0, max_speed_mps=3.0, max_accel_mps2=2.0)
    orbit.validate_params(pol)
    assert orbit.estimate_energy_wh(en, (0.0, 0.0)) > 0.0
    assert orbit.step(0.2, _ctx()) is not None
    bm = orbit.skip()
    assert bm.status == SkillStatus.SKIPPED

    climb = ClimbRevealSkill(ClimbRevealParams(target_altitude_agl_m=20.0, pullback_m=6.0), duration_s=10.0, max_speed_mps=3.0, max_accel_mps2=2.0)
    climb.validate_params(pol)
    assert climb.estimate_energy_wh(en, (0.0, 0.0)) > 0.0
    assert climb.step(0.2, _ctx()) is not None
    bm_ab = climb.abort_gracefully()
    assert bm_ab.status == SkillStatus.ABORTED and "salvage" in bm_ab.reel_tag

    dolly = DollyPullbackSkill(DollyPullbackParams(pullback_m=8.0, end_altitude_agl_m=6.0), duration_s=10.0, max_speed_mps=3.0, max_accel_mps2=2.0)
    dolly.validate_params(pol)
    assert dolly.estimate_energy_wh(en, (0.0, 0.0)) > 0.0
    stop_cmd = dolly.step(0.2, _ctx(rear_clearance_m=0.5))
    assert stop_cmd is not None and stop_cmd.vx_mps == 0.0
    assert dolly.step(0.2, _ctx(rear_clearance_m=10.0)) is not None

    hold = HoldPositionSkill(HoldPositionParams(yaw_track_subject=True), duration_s=5.0, max_speed_mps=1.0, max_accel_mps2=2.0)
    assert hold.estimate_energy_wh(en, (0.0, 0.0)) > 0.0
    assert hold.step(0.2, _ctx()) is not None

    # RTH skill invokes NfzAwareRthPlanner around blocking airport prism
    op = validate_and_repair_polygon([(-100.0, -100.0), (100.0, -100.0), (100.0, 100.0), (-100.0, 100.0)])
    prism = AirspaceZone(
        zone_id="blk_prism",
        kind="RED",
        polygon_enu=validate_and_repair_polygon([(20.0, -25.0), (40.0, -25.0), (40.0, 25.0), (20.0, 25.0)]),
        min_alt_amsl_m=150.0,
        max_alt_amsl_m=220.0,
    )
    gf = GeofenceEngine(operating_polygon_enu=op, nfz_zones=(prism,), hard_buffer_m=2.0)
    planner = NfzAwareRthPlanner(
        ManualClampConfig(
            soft_buffer_m=6.0, hard_buffer_m=2.0, min_safe_alt_agl_m=1.5, max_alt_agl_m=40.0, grid_resolution_m=5.0, max_grid_expansions=5000
        )
    )
    rth = ReturnToHomeSkill(
        ReturnToHomeParams(safe_rth_alt_agl_m=20.0),
        duration_s=20.0,
        max_speed_mps=4.0,
        max_accel_mps2=2.0,
        planner=planner,
        geofence=gf,
    )
    assert rth.estimate_energy_wh(en, (2.0, 0.0)) > 0.0
    assert rth.step(0.2, _ctx()) is not None
    assert rth.planned_waypoints_enu is not None and len(rth.planned_waypoints_enu) > 2

    # Policy violations fail validate_params loudly
    bad_speed = FollowBehindSkill(FollowBehindParams(distance_m=4.0, altitude_agl_m=5.0), duration_s=5.0, max_speed_mps=99.0, max_accel_mps2=2.0)
    with pytest.raises(ValueError, match="max_speed_mps"):
        bad_speed.validate_params(pol)


def test_enterprise_feature_flags_and_4d_swarm_deconfliction() -> None:
    creator_flags = FeatureFlags.for_tier("CREATOR_PRO")
    assert creator_flags.enterprise_skills is False and creator_flags.enterprise_fleet is False
    with pytest.raises(FeatureDisabledError):
        build_grid_scan_waypoints(GridScanSpec(10.0, 20.0, 5.0, 15.0), creator_flags)
    with pytest.raises(FeatureDisabledError):
        build_helical_inspect_spec(HelicalInspectSpec((0.0, 0.0), 5.0, 5.0, 20.0, 2), creator_flags)
    with pytest.raises(FeatureDisabledError):
        SwarmDeconflictionService(creator_flags).active_reservations()

    ent = FeatureFlags.for_tier("ENTERPRISE")
    wps = build_grid_scan_waypoints(GridScanSpec(10.0, 20.0, 5.0, 15.0), ent)
    assert len(wps) == 6
    assert build_helical_inspect_spec(HelicalInspectSpec((0.0, 0.0), 5.0, 5.0, 20.0, 2), ent).turns == 2

    svc = SwarmDeconflictionService(ent)
    s1 = AirspaceSlotReservation(
        reservation_id="r1",
        tenant_id="t1",
        drone_id="d1",
        frame_id=CoordinateFrame.WORLD_ENU,
        min_x_m=0.0,
        max_x_m=10.0,
        min_y_m=0.0,
        max_y_m=10.0,
        min_z_m=5.0,
        max_z_m=15.0,
        start_utc_ns=1000,
        end_utc_ns=2000,
    )
    s_overlap = s1.model_copy(update={"reservation_id": "r2", "drone_id": "d2", "min_x_m": 5.0, "max_x_m": 15.0})
    s_disjoint_t = s1.model_copy(update={"reservation_id": "r3", "drone_id": "d2", "start_utc_ns": 2000, "end_utc_ns": 3000})
    svc.reserve(s1)
    with pytest.raises(ValueError, match="4D airspace conflict"):
        svc.reserve(s_overlap)
    svc.reserve(s_disjoint_t)
    assert len(svc.active_reservations()) == 2
    svc.release("r1")
    assert len(svc.active_reservations()) == 1
