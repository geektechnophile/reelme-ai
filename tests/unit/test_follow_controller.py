"""Unit & trajectory tracking tests for FollowController & wind decoupling (S4-T2)."""

import math
from pathlib import Path

from apps.drone_reel_me.follow_controller import (
    FollowController,
    FollowProfileConfig,
    SimGroundTruthProvider,
    TargetPose,
)
from sim.models.human_actor.controller import generate_trajectory, load_trajectories

from drone_contracts import (
    ActivityProfile,
    AltitudeDatum,
    ArbiterMode,
    ClockSource,
    CoordinateFrame,
    DualTimestamp,
    ExecutionContext,
    HealthStatus,
    RemoteIdStatus,
    TelemetryFrame,
)


def _profile(kind: ActivityProfile) -> FollowProfileConfig:
    if kind == ActivityProfile.CASUAL:
        return FollowProfileConfig(
            activity_profile=ActivityProfile.CASUAL,
            max_ground_speed_mps=6.0,
            max_air_speed_mps=13.0,
            wind_reserve_mps=6.0,
            max_vertical_speed_mps=3.0,
            max_decel_mps2=3.0,
            lookahead_m=10.0,
            follow_standoff_ned_m=(-4.0, 0.0, -3.0),
            kp=1.6,
            ki=0.05,
            kd=0.35,
            integral_clamp=2.0,
            process_noise_accel_mps2=1.5,
            measurement_sigma_m=0.08,
            command_ttl_ms=250,
        )
    return FollowProfileConfig(
        activity_profile=ActivityProfile.SPORT_ACTION,
        max_ground_speed_mps=15.0,
        max_air_speed_mps=23.0,
        wind_reserve_mps=8.0,
        max_vertical_speed_mps=5.0,
        max_decel_mps2=4.5,
        lookahead_m=28.0,
        follow_standoff_ned_m=(-5.0, 0.0, -3.5),
        kp=2.2,
        ki=0.08,
        kd=0.45,
        integral_clamp=3.0,
        process_noise_accel_mps2=3.0,
        measurement_sigma_m=0.08,
        command_ttl_ms=250,
    )


def _telem(mono_ns: int, vel: tuple[float, float, float], wind: tuple[float, float]) -> TelemetryFrame:
    return TelemetryFrame(
        timestamp=DualTimestamp(
            monotonic_ns=mono_ns,
            utc_wall_ns=1_797_937_200_000_000_000 + mono_ns,
            clock_source=ClockSource.FC_SYNC,
            clock_uncertainty_ms=0.5,
        ),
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
        frame_id=CoordinateFrame.WORLD_NED,
        lat_deg=13.6288,
        lon_deg=79.4192,
        alt_m=170.0,
        alt_datum=AltitudeDatum.AMSL_WGS84,
        agl_m=3.0,
        vx_mps=vel[0],
        vy_mps=vel[1],
        vz_mps=vel[2],
        roll_deg=0.0,
        pitch_deg=0.0,
        yaw_deg=0.0,
        armed=True,
        battery_pct=90.0,
        battery_voltage_v=16.0,
        battery_cell_voltages_v=[4.0, 4.0, 4.0, 4.0],
        battery_current_a=8.0,
        battery_temp_c=25.0,
        battery_soh_pct=99.0,
        energy_remaining_wh=60.0,
        gps_fix_type=3,
        satellites=15,
        hdop=0.7,
        ekf_variance=0.01,
        vio_confidence=0.95,
        imu_health=HealthStatus.HEALTHY,
        compass_health=HealthStatus.HEALTHY,
        rc_rssi_pct=95.0,
        link_quality_pct=99.0,
        wind_est_vx_vy_mps=wind,
        free_storage_mb=20000,
        remote_id_status=RemoteIdStatus.OK,
        sensor_health={"fc": HealthStatus.HEALTHY},
        active_mode=ArbiterMode.AUTO_FOLLOW,
    )


def _simulate_track(
    traj_name: str,
    profile_kind: ActivityProfile,
    *,
    duration_s: float = 30.0,
    wind_ned: tuple[float, float] = (0.0, 0.0),
) -> tuple[list[float], bool]:
    catalog = load_trajectories(Path("sim/models/human_actor/trajectories.yaml"))
    samples = generate_trajectory(catalog, traj_name, duration_s=duration_s, seed=42)
    cfg = _profile(profile_kind)
    ctrl = FollowController(cfg, SimGroundTruthProvider(samples))
    # Start right behind the initial pose (converted ENU -> NED)
    s0 = samples[0]
    dn = s0.y_m + cfg.follow_standoff_ned_m[0]
    de = s0.x_m + cfg.follow_standoff_ned_m[1]
    dd = -s0.z_m + cfg.follow_standoff_ned_m[2]
    vn = ve = vd = 0.0
    dt = 1.0 / float(catalog["sample_rate_hz"])
    errors: list[float] = []
    wind_flag = False
    for s in samples:
        mono = s.timestamp.monotonic_ns
        res = ctrl.compute(
            drone_pos_ned_m=(dn, de, dd),
            telemetry=_telem(mono, (vn, ve, vd), wind_ned),
            now_monotonic_ns=mono,
            now_timestamp=s.timestamp,
        )
        assert res is not None
        assert res.command.frame_id == CoordinateFrame.WORLD_NED
        assert res.commanded_ground_speed_mps <= cfg.max_ground_speed_mps + 1e-6
        wind_flag = wind_flag or res.wind_reserve_active
        errors.append(res.radial_error_m)
        # First-order velocity plant
        alpha = min(1.0, dt * 8.0)
        vn += alpha * (res.command.vx_mps - vn)
        ve += alpha * (res.command.vy_mps - ve)
        vd += alpha * (res.command.vz_mps - vd)
        dn += vn * dt
        de += ve * dt
        dd += vd * dt
    return errors, wind_flag


def test_walk_loop_and_sprint_and_stop_tracking() -> None:
    walk_errs, _ = _simulate_track("walk_loop", ActivityProfile.CASUAL, duration_s=30.0)
    walk_errs.sort()
    p95_walk = walk_errs[int(0.95 * (len(walk_errs) - 1))]
    assert p95_walk <= 0.8

    # sprint_and_stop hits 6.0 m/s step (exact casual cap): bounded under casual, <=0.8 m under sport_action
    sprint_casual_errs, _ = _simulate_track("sprint_and_stop", ActivityProfile.CASUAL, duration_s=25.0)
    sprint_casual_errs.sort()
    assert sprint_casual_errs[int(0.95 * (len(sprint_casual_errs) - 1))] <= 1.8

    sprint_sport_errs, _ = _simulate_track("sprint_and_stop", ActivityProfile.SPORT_ACTION, duration_s=25.0)
    sprint_sport_errs.sort()
    assert sprint_sport_errs[int(0.95 * (len(sprint_sport_errs) - 1))] <= 0.8


def test_sport_bike_15mps_and_crosswind_reserve_decoupling() -> None:
    # 15 m/s athlete tracking with 10 m/s crosswind gust triggers wind reserve decoupling
    errs, wind_flag = _simulate_track(
        "sprint_bike_15mps", ActivityProfile.SPORT_ACTION, duration_s=25.0, wind_ned=(0.0, 10.0)
    )
    errs.sort()
    p95 = errs[int(0.95 * (len(errs) - 1))]
    assert wind_flag is True
    assert math.isfinite(p95) and p95 < 4.0

    # Empty provider returns None cleanly
    empty_ctrl = FollowController(_profile(ActivityProfile.CASUAL), SimGroundTruthProvider([]))
    ts = DualTimestamp(
        monotonic_ns=100,
        utc_wall_ns=1_797_937_200_000_000_100,
        clock_source=ClockSource.FC_SYNC,
        clock_uncertainty_ms=0.5,
    )
    assert empty_ctrl.compute(drone_pos_ned_m=(0.0, 0.0, -3.0), telemetry=_telem(100, (0, 0, 0), (0, 0)), now_monotonic_ns=100, now_timestamp=ts) is None

    # Reject unsupported pose frame loudly
    class _BadProvider(SimGroundTruthProvider):
        def get_pose_at(self, now_monotonic_ns: int) -> TargetPose:
            return TargetPose(ts, CoordinateFrame.CAMERA_OPTICAL, 0.0, 0.0, 0.0, 1.0, "bad")

    bad_ctrl = FollowController(_profile(ActivityProfile.CASUAL), _BadProvider([]))
    try:
        bad_ctrl.compute(drone_pos_ned_m=(0.0, 0.0, -3.0), telemetry=_telem(100, (0, 0, 0), (0, 0)), now_monotonic_ns=100, now_timestamp=ts)
    except ValueError as exc:
        assert "CAMERA_OPTICAL" in str(exc)
    else:
        raise AssertionError("Expected ValueError for CAMERA_OPTICAL TargetPose")
