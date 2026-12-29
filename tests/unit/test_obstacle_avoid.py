"""Unit & scenario tests for drone-obstacle-avoid (S9-T1 & S9-T3)."""

import math

from drone_contracts.enums import ActivityProfile, ArbiterMode, CommandSource
from drone_contracts.telemetry import AcousticQuietProfile, SafetyProfile
from drone_obstacle_avoid import (
    AvoidanceConfig,
    DynamicObstacle,
    GpsDeniedNavigator,
    HybridVfhVoReplanner,
    NavSensorHealth,
    Point3D,
    fuse_sensor_layers,
)


def _profile() -> SafetyProfile:
    return SafetyProfile(
        profile_id="s9_avoid",
        activity_profile=ActivityProfile.CASUAL,
        max_speed_mps=6.0,
        max_alt_agl_m=40.0,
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
        allow_crowd_overflight=False,
        bystander_blur_mandatory=True,
        acoustic_quiet_profile=AcousticQuietProfile(enabled=False, max_tip_speed_ratio=0.9, min_standoff_m=5.0),
        retention_ttl_days=30,
    )


def test_thin_wire_tof_fusion_and_hard_stop_brake() -> None:
    cfg = AvoidanceConfig.from_safety_profile(_profile())
    fused = fuse_sensor_layers(
        drone_pos=(0.0, 0.0, 3.0),
        lidar_points=[],
        short_range_hits=[Point3D(x=1.2, y=0.0, z=3.0, source="STEREO_TOF", radius_m=0.02)],
        cfg=cfg,
    )
    assert fused.thin_wire_detected is True
    assert fused.points[0].radius_m >= cfg.thin_wire_inflation_m
    assert fused.nearest_distance_m is not None and fused.nearest_distance_m < 0.5

    replanner = HybridVfhVoReplanner(cfg)
    cmd = replanner.plan(
        drone_pos=(0.0, 0.0, 3.0),
        goal_pos=(10.0, 0.0, 3.0),
        desired_vel=(2.0, 0.0, 0.0),
        lidar_points=[],
        short_range_hits=[Point3D(x=1.2, y=0.0, z=3.0, source="STEREO_TOF", radius_m=0.02)],
    )
    assert cmd.brake_triggered is True
    assert cmd.source == CommandSource.OBSTACLE_BRAKE
    assert cmd.thin_wire_active is True
    assert (cmd.vx_mps, cmd.vy_mps, cmd.vz_mps) == (0.0, 0.0, 0.0)


def test_clear_corridor_and_at_goal_and_moving_box_vo_avoidance() -> None:
    cfg = AvoidanceConfig.from_safety_profile(_profile())
    replanner = HybridVfhVoReplanner(cfg)

    at_goal = replanner.plan(
        drone_pos=(0.0, 0.0, 3.0),
        goal_pos=(0.0, 0.0, 3.0),
        desired_vel=(0.0, 0.0, 0.0),
        lidar_points=[],
    )
    assert at_goal.reason == "AT_GOAL"

    clear = replanner.plan(
        drone_pos=(0.0, 0.0, 3.0),
        goal_pos=(10.0, 0.0, 3.0),
        desired_vel=(0.0, 0.0, 0.0),
        lidar_points=[],
    )
    assert clear.reason == "CLEAR_CORRIDOR"
    assert clear.vx_mps > 0.0

    # Moving box crossing at 3 m/s straight into forward trajectory
    crossing_box = DynamicObstacle(
        obs_id="box_1", x=4.0, y=-3.0, z=3.0, vx=0.0, vy=3.0, vz=0.0, radius_m=0.8
    )
    dodged = replanner.plan(
        drone_pos=(0.0, 0.0, 3.0),
        goal_pos=(15.0, 0.0, 3.0),
        desired_vel=(4.0, 0.0, 0.0),
        lidar_points=[],
        dynamic_obstacles=[crossing_box],
    )
    assert dodged.brake_triggered is False
    assert dodged.reason in ("VFH_VO_AVOIDANCE", "ESCAPE_GRID_DETOUR")


def test_alley_dead_end_escape_grid_and_all_corridors_blocked() -> None:
    cfg = AvoidanceConfig.from_safety_profile(_profile(), lookahead_s=2.5)
    replanner = HybridVfhVoReplanner(cfg)

    # U-shaped dead-end pocket blocking forward, left, and right
    wall = [Point3D(x=3.0, y=float(y), z=3.0, radius_m=0.5) for y in range(-4, 5)]
    wall += [Point3D(x=float(x), y=3.0, z=3.0, radius_m=0.5) for x in range(-1, 4)]
    wall += [Point3D(x=float(x), y=-3.0, z=3.0, radius_m=0.5) for x in range(-1, 4)]
    # Cap top/bottom to force escape grid detour instead of vertical climb
    wall += [Point3D(x=2.0, y=0.0, z=5.0, radius_m=1.5), Point3D(x=2.0, y=0.0, z=1.0, radius_m=1.5)]

    esc = replanner.plan(
        drone_pos=(0.0, 0.0, 3.0),
        goal_pos=(8.0, 0.0, 3.0),
        desired_vel=(2.0, 0.0, 0.0),
        lidar_points=wall,
    )
    assert esc.brake_triggered is False
    assert esc.used_escape_grid is True or esc.vx_mps < 0.0

    # Complete sphere around drone -> OBSTACLE_BRAKE
    cage = [
        Point3D(
            x=2.2 * math.cos(el) * math.cos(az),
            y=2.2 * math.cos(el) * math.sin(az),
            z=3.0 + 2.2 * math.sin(el),
            radius_m=1.0,
        )
        for az in [i * math.pi / 4 for i in range(8)]
        for el in [-0.7, 0.0, 0.7]
    ]
    blocked = replanner.plan(
        drone_pos=(0.0, 0.0, 3.0),
        goal_pos=(10.0, 0.0, 3.0),
        desired_vel=(2.0, 0.0, 0.0),
        lidar_points=cage,
    )
    assert blocked.brake_triggered is True
    assert blocked.source == CommandSource.OBSTACLE_BRAKE


def test_gps_denied_vio_breadcrumb_backtrack_and_dual_fail_land() -> None:
    cfg = AvoidanceConfig.from_safety_profile(_profile())
    nav = GpsDeniedNavigator(cfg)

    # Healthy GPS walk recording breadcrumbs
    for i in range(5):
        dec = nav.step(
            local_pos=(float(i * 2), 0.0, 3.0),
            utc_ns=1_000_000_000 + i * 100_000_000,
            health=NavSensorHealth(True, 0.9, 0.9, True, 0.1),
        )
        assert dec.target_mode == ArbiterMode.AUTO_FOLLOW
    assert len(nav.breadcrumbs) >= 4

    # Enter GPS-denied forest_canopy pocket -> VIO_LOCAL_NAV hold & backtrack
    hold_dec = nav.step(
        local_pos=(10.0, 0.0, 3.0),
        utc_ns=2_000_000_000,
        health=NavSensorHealth(False, 0.85, 0.8, True, 0.1),
        backtrack_requested=False,
    )
    assert hold_dec.target_mode == ArbiterMode.VIO_LOCAL_NAV
    assert hold_dec.reason == "VIO_LOCAL_HOLD"

    back = nav.step(
        local_pos=(10.0, 0.0, 3.0),
        utc_ns=2_100_000_000,
        health=NavSensorHealth(False, 0.85, 0.8, True, 0.1),
        backtrack_requested=True,
    )
    assert back.target_mode == ArbiterMode.VIO_LOCAL_NAV
    assert back.backtracking is True
    assert back.vx_mps < 0.0

    # Pop breadcrumb upon reaching it
    arrived = nav.step(
        local_pos=(8.0, 0.0, 3.0),
        utc_ns=2_200_000_000,
        health=NavSensorHealth(False, 0.85, 0.8, True, 0.1),
        backtrack_requested=True,
    )
    assert arrived.target_mode == ArbiterMode.VIO_LOCAL_NAV

    # Dual failure grace window then EMERGENCY_LAND
    grace = nav.step(
        local_pos=(8.0, 0.0, 3.0),
        utc_ns=2_300_000_000,
        health=NavSensorHealth(False, 0.1, 0.1, False, 0.2),
    )
    assert grace.target_mode == ArbiterMode.VIO_LOCAL_NAV
    assert grace.reason == "VIO_DEGRADED_GRACE_HOLD"

    land = nav.step(
        local_pos=(8.0, 0.0, 3.0),
        utc_ns=2_700_000_000,
        health=NavSensorHealth(False, 0.1, 0.1, False, 0.4),
    )
    assert land.target_mode == ArbiterMode.EMERGENCY_LAND
    assert land.reason == "DUAL_FAILURE_GPS_AND_VIO_LOST"
