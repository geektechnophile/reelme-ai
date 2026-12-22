"""Runtime manual clamper & A* NFZ-aware RTH planner tests (S5-T3)."""

import pytest
from shapely.geometry import LineString

from drone_contracts import (
    ClockSource,
    CommandSource,
    CoordinateFrame,
    DualTimestamp,
    VelocityCommand,
)
from drone_safety_guardrails import (
    AirspaceZone,
    GeofenceEngine,
    ManualClampConfig,
    ManualClamper,
    NfzAwareRthPlanner,
    validate_and_repair_polygon,
)


def _cfg() -> ManualClampConfig:
    return ManualClampConfig(
        soft_buffer_m=6.0,
        hard_buffer_m=2.0,
        min_safe_alt_agl_m=1.5,
        max_alt_agl_m=40.0,
        grid_resolution_m=5.0,
        max_grid_expansions=5000,
    )


def _cmd(source: CommandSource, frame: CoordinateFrame, vx: float, vy: float, vz: float) -> VelocityCommand:
    return VelocityCommand(
        timestamp=DualTimestamp(
            monotonic_ns=1_000_000,
            utc_wall_ns=1_800_000_000_000_000_000,
            clock_source=ClockSource.FC_SYNC,
            clock_uncertainty_ms=0.5,
        ),
        seq_num=1,
        source=source,
        priority=3 if source == CommandSource.MANUAL_APP else 1,
        frame_id=frame,
        vx_mps=vx,
        vy_mps=vy,
        vz_mps=vz,
        yaw_rate_dps=0.0,
        ttl_ms=250,
    )


def test_full_throttle_into_concave_nfz_and_estop_bypass_invariant() -> None:
    op = validate_and_repair_polygon([(-100.0, -100.0), (100.0, -100.0), (100.0, 100.0), (-100.0, 100.0)])
    # Concave C-shaped airport/building NFZ blocking +East
    c_nfz = AirspaceZone(
        zone_id="concave_bldg",
        kind="RED",
        polygon_enu=validate_and_repair_polygon(
            [(20.0, -25.0), (50.0, -25.0), (50.0, 25.0), (20.0, 25.0), (20.0, 15.0), (40.0, 15.0), (40.0, -15.0), (20.0, -15.0)]
        ),
        min_alt_amsl_m=150.0,
        max_alt_amsl_m=220.0,
    )
    gf = GeofenceEngine(operating_polygon_enu=op, nfz_zones=(c_nfz,), soft_buffer_m=6.0, hard_buffer_m=2.0)
    clamper = ManualClamper(_cfg())

    # Full-throttle ENU +East stick right at hard buffer (x=38 m inside C-pocket facing wall at x=40 m)
    clamped = clamper.clamp_velocity(
        _cmd(CommandSource.MANUAL_APP, CoordinateFrame.WORLD_ENU, 10.0, 3.0, 0.0),
        position_enu_m=(38.2, 0.0),
        alt_amsl_m=170.0,
        ground_amsl_m=160.0,
        geofence=gf,
    )
    # Inward +East component clamped to 0 while parallel +North component preserved!
    assert clamped.vx_mps == pytest.approx(0.0, abs=1e-6)
    assert clamped.vy_mps == pytest.approx(3.0, abs=1e-6)

    # Retreat (-East) is untouched
    retreat = clamper.clamp_velocity(
        _cmd(CommandSource.MANUAL_APP, CoordinateFrame.WORLD_ENU, -6.0, 0.0, 0.0),
        position_enu_m=(38.2, 0.0),
        alt_amsl_m=170.0,
        ground_amsl_m=160.0,
        geofence=gf,
    )
    assert retreat.vx_mps == pytest.approx(-6.0)

    # Mid-buffer smooth deceleration (distance 4 m between hard=2 and soft=6 -> 50% scale)
    mid = clamper.clamp_velocity(
        _cmd(CommandSource.MANUAL_APP, CoordinateFrame.WORLD_ENU, 8.0, 0.0, 0.0),
        position_enu_m=(36.0, 0.0),
        alt_amsl_m=170.0,
        ground_amsl_m=160.0,
        geofence=gf,
    )
    assert 3.9 < mid.vx_mps < 4.1

    # NED AGL floor (+vz down clamped to 0 at 1.5 m AGL) & ceiling (-vz up clamped to 0 at 40 m AGL)
    floor_cmd = clamper.clamp_velocity(
        _cmd(CommandSource.MANUAL_APP, CoordinateFrame.WORLD_NED, 0.0, 0.0, 5.0),
        position_enu_m=(0.0, 0.0),
        alt_amsl_m=161.5,
        ground_amsl_m=160.0,
        geofence=gf,
    )
    assert floor_cmd.vz_mps == pytest.approx(0.0, abs=1e-6)

    ceil_cmd = clamper.clamp_velocity(
        _cmd(CommandSource.MANUAL_APP, CoordinateFrame.WORLD_NED, 0.0, 0.0, -5.0),
        position_enu_m=(0.0, 0.0),
        alt_amsl_m=200.0,
        ground_amsl_m=160.0,
        geofence=gf,
    )
    assert ceil_cmd.vz_mps == pytest.approx(0.0, abs=1e-6)

    # Outside fence cannot move further out
    out_cmd = clamper.clamp_velocity(
        _cmd(CommandSource.MANUAL_APP, CoordinateFrame.WORLD_ENU, 6.0, 0.0, 0.0),
        position_enu_m=(105.0, 0.0),
        alt_amsl_m=170.0,
        ground_amsl_m=160.0,
        geofence=gf,
    )
    assert out_cmd.vx_mps == pytest.approx(0.0, abs=1e-6)

    # Unsupported body frame rejected loudly
    with pytest.raises(ValueError, match="world frame"):
        clamper.clamp_velocity(
            _cmd(CommandSource.MANUAL_APP, CoordinateFrame.BODY_FRD, 1.0, 0.0, 0.0),
            position_enu_m=(0.0, 0.0),
            alt_amsl_m=170.0,
            ground_amsl_m=160.0,
            geofence=gf,
        )

    # Single-flag MANUAL does NOT bypass clamp; ONLY dual-confirmed FAILSAFE ESTOP bypasses!
    non_bypass = clamper.clamp_velocity(
        _cmd(CommandSource.MANUAL_APP, CoordinateFrame.WORLD_ENU, 10.0, 0.0, 0.0),
        position_enu_m=(38.2, 0.0),
        alt_amsl_m=170.0,
        ground_amsl_m=160.0,
        geofence=gf,
        estop_dual_confirmed=True,
    )
    assert non_bypass.vx_mps == pytest.approx(0.0, abs=1e-6)

    estop_cmd = _cmd(CommandSource.FAILSAFE, CoordinateFrame.WORLD_ENU, 10.0, 0.0, 0.0)
    bypass = clamper.clamp_velocity(
        estop_cmd,
        position_enu_m=(38.2, 0.0),
        alt_amsl_m=170.0,
        ground_amsl_m=160.0,
        geofence=gf,
        estop_dual_confirmed=True,
    )
    assert bypass == estop_cmd


def test_nfz_aware_rth_planner_detours_and_vertical_climb_bypass() -> None:
    op = validate_and_repair_polygon([(-100.0, -100.0), (100.0, -100.0), (100.0, 100.0), (-100.0, 100.0)])
    # Blocking airport/building prism straight across direct path (0,0) -> (60,0)
    prism = AirspaceZone(
        zone_id="airport_prism",
        kind="RED",
        polygon_enu=validate_and_repair_polygon([(20.0, -25.0), (40.0, -25.0), (40.0, 25.0), (20.0, 25.0)]),
        min_alt_amsl_m=150.0,
        max_alt_amsl_m=210.0,
    )
    gf = GeofenceEngine(operating_polygon_enu=op, nfz_zones=(prism,), soft_buffer_m=6.0, hard_buffer_m=2.0)
    planner = NfzAwareRthPlanner(_cfg())

    # 1. At 180 m AMSL (inside prism height) -> MUST detour cleanly around prism!
    detour = planner.plan_path(
        start_enu_m=(60.0, 0.0),
        home_enu_m=(0.0, 0.0),
        start_alt_amsl_m=180.0,
        safe_rth_alt_amsl_m=180.0,
        geofence=gf,
    )
    assert detour.strategy == "astar_nfz_detour"
    assert detour.total_length_m > 60.0
    xy = [(p[0], p[1]) for p in detour.waypoints_enu_m]
    assert not LineString(xy).intersects(prism.polygon_enu)

    # 2. Safe RTH altitude above prism top (220 m > 210 m) -> direct climb-over bypass!
    climb_over = planner.plan_path(
        start_enu_m=(60.0, 0.0),
        home_enu_m=(0.0, 0.0),
        start_alt_amsl_m=180.0,
        safe_rth_alt_amsl_m=220.0,
        geofence=gf,
    )
    assert climb_over.strategy == "direct_climb_clear"
    assert len(climb_over.waypoints_enu_m) == 2

    # 3. Unreachable goal within expansion budget raises RuntimeError loudly
    tiny_planner = NfzAwareRthPlanner(
        ManualClampConfig(
            soft_buffer_m=6.0,
            hard_buffer_m=2.0,
            min_safe_alt_agl_m=1.5,
            max_alt_agl_m=40.0,
            grid_resolution_m=5.0,
            max_grid_expansions=2,
        )
    )
    with pytest.raises(RuntimeError, match="No collision-free"):
        tiny_planner.plan_path(
            start_enu_m=(60.0, 0.0),
            home_enu_m=(0.0, 0.0),
            start_alt_amsl_m=180.0,
            safe_rth_alt_amsl_m=180.0,
            geofence=gf,
        )
