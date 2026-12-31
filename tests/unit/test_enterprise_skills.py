"""Enterprise skills must be executable, not constructs (misalignment #12)."""

from __future__ import annotations

import pytest

from drone_contracts.common import DualTimestamp
from drone_contracts.enums import ActivityProfile, ClockSource, SkillStatus
from drone_contracts.telemetry import AcousticQuietProfile, SafetyProfile
from drone_failsafe_monitor.energy_model import EnergyModelParams
from flight_skill_library.base import SkillContext
from flight_skill_library.enterprise import (
    FeatureDisabledError,
    FeatureFlags,
    GridScanParams,
    GridScanSkill,
    HelicalInspectParams,
    HelicalInspectSkill,
)

ENTERPRISE = FeatureFlags.for_tier("ENTERPRISE")
CREATOR = FeatureFlags.for_tier("CREATOR_PRO")


def _policy() -> SafetyProfile:
    return SafetyProfile(
        profile_id="s6_enterprise",
        activity_profile=ActivityProfile.CASUAL,
        max_speed_mps=8.0,
        max_alt_agl_m=60.0,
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
        acoustic_quiet_profile=AcousticQuietProfile(
            enabled=False, max_tip_speed_ratio=0.9, min_standoff_m=5.0
        ),
        retention_ttl_days=30,
    )


def _ctx(pos: tuple[float, float, float] = (0.0, 0.0, -10.0)) -> SkillContext:
    return SkillContext(
        now_timestamp=DualTimestamp(
            monotonic_ns=1_000_000,
            utc_wall_ns=1_800_000_000_000_000_000,
            clock_source=ClockSource.FC_SYNC,
            clock_uncertainty_ms=0.5,
        ),
        drone_pos_ned_m=pos,
        target_pos_ned_m=(10.0, 0.0, -10.0),
        wind_ned_mps=(2.0, 1.0),
        rear_clearance_m=10.0,
        policy=_policy(),
        energy_params=EnergyModelParams(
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
        ),
        home_pos_ned_m=(0.0, 0.0, 0.0),
        home_amsl_m=160.0,
        current_alt_amsl_m=170.0,
        seq_num=1,
    )


def _grid(**overrides: float) -> GridScanSkill:
    params = dict(
        width_m=20.0,
        length_m=30.0,
        lane_spacing_m=5.0,
        altitude_agl_m=20.0,
        speed_mps=4.0,
    )
    params.update(overrides)
    return GridScanSkill(
        GridScanParams(**params),
        duration_s=120.0,
        max_speed_mps=6.0,
        max_accel_mps2=2.0,
        flags=ENTERPRISE,
    )


def _helical() -> HelicalInspectSkill:
    return HelicalInspectSkill(
        HelicalInspectParams(
            center_north_m=10.0,
            center_east_m=5.0,
            radius_m=8.0,
            start_alt_agl_m=10.0,
            end_alt_agl_m=25.0,
            turns=2,
        ),
        duration_s=90.0,
        max_speed_mps=6.0,
        max_accel_mps2=2.0,
        flags=ENTERPRISE,
    )


def test_enterprise_skills_are_real_base_skill_subclasses() -> None:
    from flight_skill_library.base import BaseSkill

    assert issubclass(GridScanSkill, BaseSkill)
    assert issubclass(HelicalInspectSkill, BaseSkill)
    assert _grid().skill_id == "grid_scan"
    assert _helical().skill_id == "helical_inspect"


def test_creator_tier_cannot_instantiate_enterprise_skills() -> None:
    with pytest.raises(FeatureDisabledError):
        GridScanSkill(
            GridScanParams(
                width_m=10.0,
                length_m=10.0,
                lane_spacing_m=5.0,
                altitude_agl_m=10.0,
                speed_mps=3.0,
            ),
            duration_s=60.0,
            max_speed_mps=5.0,
            max_accel_mps2=1.0,
            flags=CREATOR,
        )


def test_grid_scan_emits_bounded_velocity_and_advances_waypoints() -> None:
    skill = _grid()
    skill.validate_params(_policy())
    commands = [skill.step(0.1, _ctx()) for _ in range(40)]
    live = [command for command in commands if command is not None]

    assert live, "grid scan produced no commands"
    for command in live:
        speed = (command.vx_mps**2 + command.vy_mps**2 + command.vz_mps**2) ** 0.5
        assert speed <= 6.0 + 1e-6, "grid scan exceeded its speed cap"
    assert skill.waypoint_count >= 6


def test_grid_scan_rejects_out_of_envelope_altitude() -> None:
    skill = _grid(altitude_agl_m=90.0)
    with pytest.raises(ValueError, match="envelope"):
        skill.validate_params(_policy())


def test_helical_inspect_climbs_and_completes() -> None:
    skill = _helical()
    skill.validate_params(_policy())
    estimate = skill.estimate_energy_wh(_ctx().energy_params, (2.0, 1.0))
    assert estimate > 0.0

    for _ in range(200):
        skill.step(1.0, _ctx())
    assert skill.status is SkillStatus.COMPLETED
    assert skill.bookmarks and skill.bookmarks[-1].status is SkillStatus.COMPLETED


def test_helical_energy_grows_with_climb_gain() -> None:
    flat = HelicalInspectSkill(
        HelicalInspectParams(
            center_north_m=0.0,
            center_east_m=0.0,
            radius_m=8.0,
            start_alt_agl_m=10.0,
            end_alt_agl_m=10.0,
            turns=2,
        ),
        duration_s=90.0,
        max_speed_mps=6.0,
        max_accel_mps2=2.0,
        flags=ENTERPRISE,
    )
    climbing = _helical()
    params = _ctx().energy_params
    assert climbing.estimate_energy_wh(params, (0.0, 0.0)) > flat.estimate_energy_wh(
        params, (0.0, 0.0)
    )
