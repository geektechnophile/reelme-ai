"""40+ deterministic boundary tests for GuardrailValidator (S5-T2-ST5)."""

import hashlib

import pytest

from drone_contracts import (
    ActivityProfile,
    ArbiterMode,
    ExecutionContext,
    FlightPlan,
    FlightSkillCall,
    GuardrailStatus,
    OperatingMode,
    PlanFallback,
    SafetyProfile,
)
from drone_contracts.telemetry import AcousticQuietProfile
from drone_failsafe_monitor import EnergyModelParams, compute_rth_energy_wh
from drone_safety_guardrails import (
    AircraftState,
    AirspaceCache,
    AirspaceZone,
    ConstantDem,
    DigitalSkyProvider,
    EnuProjector,
    GeofenceEngine,
    GuardrailValidator,
    SlopedPlaneDem,
    ValidatorConfig,
    braking_distance_m,
    make_cylinder_zone,
    max_braking_decel_mps2,
    solve_max_safe_speed_mps,
    validate_and_repair_polygon,
)

POLICY_HASH = "sha256:" + hashlib.sha256(b"s5-validator-policy").hexdigest()
BAD_HASH = "sha256:" + hashlib.sha256(b"wrong-policy").hexdigest()
NOW_NS = 1_800_000_000_000_000_000


def _energy_params() -> EnergyModelParams:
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


def _policy(**over: object) -> SafetyProfile:
    base: dict[str, object] = {
        "profile_id": "s5_default",
        "activity_profile": ActivityProfile.CASUAL,
        "max_speed_mps": 6.0,
        "max_alt_agl_m": 40.0,
        "min_safe_alt_agl_m": 1.5,
        "max_tilt_deg": 35.0,
        "max_descent_rate_mps": 6.0,
        "max_wind_mps": 10.0,
        "min_clearance_m": 2.0,
        "hard_stop_clearance_m": 1.0,
        "min_cell_voltage_v": 3.45,
        "reserve_energy_wh": 10.0,
        "min_gps_fix": 3,
        "min_sats": 8,
        "max_hdop": 2.0,
        "manual_heartbeat_timeout_ms": 1500,
        "link_loss_hover_wait_s": 5.0,
        "command_ttl_ms": 250,
        "telemetry_stale_ms": 500,
        "min_free_storage_mb": 2048,
        "vlos_max_range_m": 300.0,
        "allow_crowd_overflight": False,
        "bystander_blur_mandatory": True,
        "acoustic_quiet_profile": AcousticQuietProfile(enabled=False, max_tip_speed_ratio=0.9, min_standoff_m=5.0),
        "retention_ttl_days": 30,
    }
    base.update(over)
    return SafetyProfile.model_validate(base)


def _cfg(**over: object) -> ValidatorConfig:
    base: dict[str, object] = {
        "expected_policy_hash": POLICY_HASH,
        "energy_params": _energy_params(),
        "aircraft_mass_kg": 1.28,
        "max_excess_thrust_n": 10.0,
        "gravity_mps2": 9.81,
        "reaction_time_s": 0.25,
        "sensor_lookahead_m": 12.0,
        "airspace_ceiling_agl_m": 35.0,
        "safe_rth_alt_agl_m": 20.0,
        "step_power_multiplier": 1.1,
    }
    base.update(over)
    return ValidatorConfig(**base)  # type: ignore[arg-type]


def _state(**over: object) -> AircraftState:
    base: dict[str, object] = {
        "position_enu_m": (0.0, 0.0, 10.0),
        "alt_amsl_m": 170.0,
        "agl_rangefinder_m": 10.0,
        "wind_ned_mps": (0.0, 0.0),
        "battery_remaining_wh": 60.0,
        "battery_soh_pct": 98.0,
        "battery_temp_c": 25.0,
        "battery_cell_voltages_v": (3.9, 3.9, 3.9, 3.9),
        "home_enu_m": (0.0, 0.0),
        "home_amsl_m": 160.0,
        "now_utc_ns": NOW_NS,
    }
    base.update(over)
    return AircraftState(**base)  # type: ignore[arg-type]


def _plan(steps: list[FlightSkillCall], *, policy_hash: str = POLICY_HASH) -> FlightPlan:
    return FlightPlan(
        plan_id="pln_1",
        idempotency_key="idem_1",
        mode=ArbiterMode.AGENT_CHOREOGRAPHY,
        operating_mode=OperatingMode.SOLO_REC_HANDS_FREE,
        context=ExecutionContext(
            tenant_id="tnt_1",
            org_id="org_1",
            user_id="usr_1",
            drone_id="drn_1",
            session_id="ses_1",
            mission_id="msn_1",
            command_id="cmd_1",
            correlation_id="cor_1",
        ),
        policy_hash=policy_hash,
        config_version=1,
        steps=steps,
        fallback=PlanFallback.RTH,
        created_utc_ns=NOW_NS,
    )


def _step(
    skill_id: str,
    params: dict[str, object],
    *,
    speed: float = 3.0,
    duration: float = 20.0,
    step_id: str = "s1",
) -> FlightSkillCall:
    return FlightSkillCall(
        step_id=step_id,
        skill_id=skill_id,
        skill_version="1.0.0",
        params=params,
        duration_s=duration,
        max_speed_mps=speed,
    )


def _fence(*zones: AirspaceZone) -> GeofenceEngine:
    return GeofenceEngine(
        operating_polygon_enu=validate_and_repair_polygon([(-200.0, -200.0), (200.0, -200.0), (200.0, 200.0), (-200.0, 200.0)]),
        nfz_zones=zones,
        soft_buffer_m=5.0,
        hard_buffer_m=2.0,
        home_enu_m=(0.0, 0.0),
    )


# 18 altitude / skill / speed clamping cases
@pytest.mark.parametrize(
    ("skill_id", "params", "speed", "expected_status", "expected_code"),
    [
        ("follow_behind", {"distance_m": 4.0, "altitude_agl_m": 3.0}, 3.0, GuardrailStatus.APPROVE, None),
        ("follow_behind", {"distance_m": 4.0, "altitude_agl_m": 0.3}, 3.0, GuardrailStatus.CLAMP, "ALTITUDE_CLAMPED"),
        ("follow_behind", {"distance_m": 4.0, "altitude_agl_m": 120.0}, 3.0, GuardrailStatus.CLAMP, "ALTITUDE_CLAMPED"),
        ("follow_behind", {"distance_m": 4.0, "altitude_agl_m": 3.0}, 20.0, GuardrailStatus.CLAMP, "SPEED_CLAMPED_BRAKING"),
        ("follow_behind", {"distance_m": 4.0, "altitude_agl_m": 1.5}, 6.0, GuardrailStatus.APPROVE, None),
        ("follow_behind", {"distance_m": 4.0, "altitude_agl_m": 35.0}, 6.0, GuardrailStatus.APPROVE, None),
        ("climb_reveal", {"target_altitude_agl_m": 10.0, "pullback_m": 5.0}, 3.0, GuardrailStatus.APPROVE, None),
        ("climb_reveal", {"target_altitude_agl_m": 0.5, "pullback_m": 5.0}, 3.0, GuardrailStatus.CLAMP, "ALTITUDE_CLAMPED"),
        ("climb_reveal", {"target_altitude_agl_m": 80.0, "pullback_m": 5.0}, 3.0, GuardrailStatus.CLAMP, "ALTITUDE_CLAMPED"),
        ("dolly_pullback", {"pullback_m": 8.0, "end_altitude_agl_m": 5.0}, 3.0, GuardrailStatus.APPROVE, None),
        ("dolly_pullback", {"pullback_m": 8.0, "end_altitude_agl_m": 0.4}, 3.0, GuardrailStatus.CLAMP, "ALTITUDE_CLAMPED"),
        ("dolly_pullback", {"pullback_m": 8.0, "end_altitude_agl_m": 60.0}, 3.0, GuardrailStatus.CLAMP, "ALTITUDE_CLAMPED"),
        ("return_to_home", {"safe_rth_alt_agl_m": 20.0}, 4.0, GuardrailStatus.APPROVE, None),
        ("return_to_home", {"safe_rth_alt_agl_m": 0.5}, 4.0, GuardrailStatus.CLAMP, "ALTITUDE_CLAMPED"),
        ("return_to_home", {"safe_rth_alt_agl_m": 99.0}, 4.0, GuardrailStatus.CLAMP, "ALTITUDE_CLAMPED"),
        ("orbit_subject", {"direction": "right", "angle_deg": 180.0, "radius_m": 4.0}, 3.0, GuardrailStatus.APPROVE, None),
        ("orbit_subject", {"direction": "left", "angle_deg": 180.0, "radius_m": 0.5}, 3.0, GuardrailStatus.CLAMP, "RADIUS_CLAMPED"),
        ("hold_position", {"yaw_track_subject": True}, 1.0, GuardrailStatus.APPROVE, None),
    ],
)
def test_skill_bounds_and_clamping_matrix(
    skill_id: str,
    params: dict[str, object],
    speed: float,
    expected_status: GuardrailStatus,
    expected_code: str | None,
) -> None:
    v = GuardrailValidator(_cfg())
    dec = v.validate_plan(_plan([_step(skill_id, params, speed=speed)]), _state(), _policy(), ConstantDem(160.0))
    assert dec.status == expected_status
    if expected_code is None:
        assert dec.violations == []
    else:
        assert any(x.code == expected_code for x in dec.violations)
        assert dec.approved_plan is not None
        assert dec.user_message


# 14 tailwind / braking / lookahead cases
@pytest.mark.parametrize(
    ("tailwind", "lookahead"),
    [
        (0.0, 2.0),
        (0.0, 5.0),
        (0.0, 10.0),
        (0.0, 20.0),
        (2.0, 5.0),
        (4.0, 5.0),
        (6.0, 8.0),
        (8.0, 10.0),
        (10.0, 12.0),
        (5.0, 0.0),
        (12.0, 15.0),
        (3.0, 6.0),
        (7.0, 12.0),
        (1.0, 3.0),
    ],
)
def test_tailwind_braking_inversion_matches_lookahead(tailwind: float, lookahead: float) -> None:
    decel = max_braking_decel_mps2(mass_kg=1.28, max_excess_thrust_n=10.0, max_tilt_deg=35.0, gravity_mps2=9.81)
    v_safe = solve_max_safe_speed_mps(
        lookahead_m=lookahead, v_tailwind_mps=tailwind, decel_mps2=decel, reaction_time_s=0.25
    )
    if v_safe > 0.0:
        d = braking_distance_m(
            v_ground_mps=v_safe, v_tailwind_mps=tailwind, decel_mps2=decel, reaction_time_s=0.25
        )
        assert d <= lookahead + 1e-6


# 12 critical rejection / sloped-hill / unified-energy / airspace cases (total 44 cases!)
def test_rejections_sloped_hill_unified_energy_and_airspace_matrix() -> None:
    v = GuardrailValidator(_cfg())
    pol = _policy()
    ok_plan = _plan([_step("follow_behind", {"distance_m": 4.0, "altitude_agl_m": 5.0}, duration=60.0)])

    # 1. Tampered policy_hash
    d1 = v.validate_plan(_plan(ok_plan.steps, policy_hash=BAD_HASH), _state(), pol, ConstantDem(160.0))
    assert d1.status == GuardrailStatus.REJECT and d1.approved_plan is None
    assert any(x.code == "POLICY_HASH_MISMATCH" for x in d1.violations)

    # 2. Stale airspace cache fails closed
    proj = EnuProjector(13.6288, 79.4192, origin_amsl_m=160.0)
    stale_cache = AirspaceCache.refresh(
        [DigitalSkyProvider([], ttl_s=10.0, grace_window_s=0.0, issued_utc_ns=NOW_NS - 50_000_000_000)],
        proj,
        NOW_NS,
    )
    d2 = v.validate_plan(ok_plan, _state(), pol, ConstantDem(160.0), airspace_cache=stale_cache)
    assert d2.status == GuardrailStatus.REJECT
    assert any(x.code == "AIRSPACE_CACHE_STALE" for x in d2.violations)

    # 3. Outside geofence
    d3 = v.validate_plan(ok_plan, _state(position_enu_m=(250.0, 0.0, 10.0)), pol, ConstantDem(160.0), geofence=_fence())
    assert d3.status == GuardrailStatus.REJECT and any(x.code == "OUTSIDE_GEOFENCE" for x in d3.violations)

    # 4. VLOS exceeded
    d4 = v.validate_plan(
        ok_plan, _state(position_enu_m=(180.0, 0.0, 10.0)), _policy(vlos_max_range_m=100.0), ConstantDem(160.0), geofence=_fence()
    )
    assert d4.status == GuardrailStatus.REJECT and any(x.code == "VLOS_EXCEEDED" for x in d4.violations)

    # 5. Inside RED NFZ
    red = make_cylinder_zone(zone_id="r1", kind="RED", center_enu=(0.0, 0.0), radius_m=20.0, min_alt_amsl_m=150.0, max_alt_amsl_m=300.0)
    d5 = v.validate_plan(ok_plan, _state(), pol, ConstantDem(160.0), geofence=_fence(red))
    assert d5.status == GuardrailStatus.REJECT and any(x.code == "NFZ_RED" for x in d5.violations)

    # 6. Inside CROWD_DENSE without waiver
    crowd = make_cylinder_zone(zone_id="c1", kind="CROWD_DENSE", center_enu=(0.0, 0.0), radius_m=20.0, min_alt_amsl_m=150.0, max_alt_amsl_m=300.0)
    d6 = v.validate_plan(ok_plan, _state(), pol, ConstantDem(160.0), geofence=_fence(crowd), waiver_layer_present=False)
    assert d6.status == GuardrailStatus.REJECT and any(x.code == "CROWD_DENSE_BLOCKED" for x in d6.violations)

    # 7. YELLOW ceiling lowers effective altitude clamp
    yellow = AirspaceZone(
        zone_id="y1",
        kind="YELLOW",
        polygon_enu=validate_and_repair_polygon([(-50.0, -50.0), (50.0, -50.0), (50.0, 50.0), (-50.0, 50.0)]),
        min_alt_amsl_m=150.0,
        max_alt_amsl_m=300.0,
        max_ceiling_agl_m=15.0,
    )
    high_plan = _plan([_step("climb_reveal", {"target_altitude_agl_m": 25.0, "pullback_m": 5.0})])
    d7 = v.validate_plan(high_plan, _state(), pol, ConstantDem(160.0), geofence=_fence(yellow))
    assert d7.status == GuardrailStatus.CLAMP
    assert d7.approved_plan is not None
    assert d7.approved_plan.steps[0].params.target_altitude_agl_m == 15.0  # type: ignore[union-attr]

    # 8. Sloped hillside DEM reduces true AGL below floor despite high home-relative altitude!
    hill = SlopedPlaneDem(origin_amsl_m=160.0, slope_east=0.2, slope_north=0.0)
    # At east=50 m, hill is 170 m AMSL -> drone at 171 m AMSL is only 1.0 m AGL (< 1.5 m floor)!
    d8 = v.validate_plan(
        ok_plan,
        _state(position_enu_m=(50.0, 0.0, 11.0), alt_amsl_m=171.0, agl_rangefinder_m=None),
        pol,
        hill,
    )
    assert d8.status == GuardrailStatus.REJECT
    assert any(x.code == "TERRAIN_AGL_FLOOR_BREACH" for x in d8.violations)

    # 9. Unified energy model parity: exact Sprint 3 compute_rth_energy_wh output matches rth_reserve_wh!
    expected_rth = compute_rth_energy_wh(
        current_alt_agl_m=10.0,
        rth_alt_agl_m=20.0,
        home_delta_ned_m=(0.0, -100.0),
        wind_ned_mps=(0.0, -5.0),
        battery_soh_pct=80.0,
        battery_temp_c=0.0,
        base_reserve_wh=10.0,
        params=_energy_params(),
    )
    d9 = v.validate_plan(
        ok_plan,
        _state(position_enu_m=(100.0, 0.0, 10.0), wind_ned_mps=(0.0, -5.0), battery_soh_pct=80.0, battery_temp_c=0.0, battery_remaining_wh=80.0),
        pol,
        ConstantDem(160.0),
    )
    assert d9.rth_reserve_wh == pytest.approx(expected_rth.e_needed_wh)

    # 10. Low-SoH / insufficient energy rejects
    d10 = v.validate_plan(ok_plan, _state(battery_remaining_wh=12.0, battery_soh_pct=75.0), pol, ConstantDem(160.0))
    assert d10.status == GuardrailStatus.REJECT
    assert any(x.code == "INSUFFICIENT_ENERGY_FOR_PLAN_PLUS_RTH" for x in d10.violations)

    # 11. Cell voltage sag below floor rejects
    d11 = v.validate_plan(ok_plan, _state(battery_cell_voltages_v=(3.9, 3.30, 3.9, 3.9)), pol, ConstantDem(160.0))
    assert d11.status == GuardrailStatus.REJECT
    assert any(x.code == "CELL_VOLTAGE_BELOW_FLOOR" for x in d11.violations)

    # 12. High tailwind clamps speed below policy cap
    d12 = v.validate_plan(
        _plan([_step("follow_behind", {"distance_m": 4.0, "altitude_agl_m": 5.0}, speed=5.5)]),
        _state(wind_ned_mps=(9.0, 0.0)),
        pol,
        ConstantDem(160.0),
    )
    assert d12.status == GuardrailStatus.CLAMP
    assert any(x.code == "SPEED_CLAMPED_BRAKING" for x in d12.violations)
