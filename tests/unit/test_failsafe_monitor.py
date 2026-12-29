"""Unit tests for S3-T3 FailsafeMonitor & shared dynamic Wh energy_model (100% branch target)."""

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
    SafetyProfile,
    TelemetryFrame,
)
from drone_contracts.telemetry import AcousticQuietProfile
from drone_failsafe_monitor import (
    EnergyModelParams,
    FailsafeMonitor,
    WatchdogConfig,
    compute_rth_energy_wh,
)


def _policy() -> SafetyProfile:
    return SafetyProfile(
        profile_id="micro_default",
        activity_profile=ActivityProfile.CASUAL,
        max_speed_mps=6.0,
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
        acoustic_quiet_profile=AcousticQuietProfile(enabled=False, max_tip_speed_ratio=0.9, min_standoff_m=5.0),
        retention_ttl_days=30,
    )


def _cfg() -> WatchdogConfig:
    return WatchdogConfig(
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
        safe_rth_alt_agl_m=20.0,
        max_ekf_variance=0.5,
        min_rc_rssi_pct=25.0,
        max_battery_temp_c=55.0,
        debounce_ms=100,
        hysteresis_clear_ms=200,
        min_vio_confidence=0.5,
    )


def _frame(**overrides: object) -> TelemetryFrame:
    base: dict[str, object] = {
        "timestamp": DualTimestamp(
            monotonic_ns=1_000_000_000,
            utc_wall_ns=1_797_937_200_000_000_000,
            clock_source=ClockSource.FC_SYNC,
            clock_uncertainty_ms=1.0,
        ),
        "context": ExecutionContext(
            tenant_id="tnt_1",
            org_id="org_1",
            user_id="usr_1",
            drone_id="drn_1",
            session_id="ses_1",
            mission_id="msn_1",
            command_id="cmd_1",
            correlation_id="cor_1",
        ),
        "frame_id": CoordinateFrame.WORLD_NED,
        "lat_deg": 13.6288,
        "lon_deg": 79.4192,
        "alt_m": 170.0,
        "alt_datum": AltitudeDatum.AMSL_WGS84,
        "agl_m": 10.0,
        "vx_mps": 0.0,
        "vy_mps": 0.0,
        "vz_mps": 0.0,
        "roll_deg": 0.0,
        "pitch_deg": 0.0,
        "yaw_deg": 0.0,
        "armed": True,
        "battery_pct": 80.0,
        "battery_voltage_v": 15.6,
        "battery_cell_voltages_v": [3.9, 3.9, 3.9, 3.9],
        "battery_current_a": 10.0,
        "battery_temp_c": 28.0,
        "battery_soh_pct": 98.0,
        "energy_remaining_wh": 55.0,
        "gps_fix_type": 3,
        "satellites": 14,
        "hdop": 0.8,
        "ekf_variance": 0.02,
        "vio_confidence": 0.9,
        "imu_health": HealthStatus.HEALTHY,
        "compass_health": HealthStatus.HEALTHY,
        "rc_rssi_pct": 90.0,
        "beacon_rssi_dbm": -60.0,
        "link_quality_pct": 98.0,
        "wind_est_vx_vy_mps": (0.0, 0.0),
        "free_storage_mb": 20000,
        "remote_id_status": RemoteIdStatus.OK,
        "sensor_health": {"fc": HealthStatus.HEALTHY},
        "active_mode": ArbiterMode.AUTO_FOLLOW,
    }
    base.update(overrides)
    return TelemetryFrame.model_validate(base)


def test_ned_freefall_triggers_and_climb_does_not() -> None:
    mon = FailsafeMonitor(_cfg())
    pol = _policy()

    # Fast CLIMB in NED is -7.5 m/s -> MUST NOT trigger RAPID_DESCENT
    climb_events = mon.evaluate(_frame(vz_mps=-7.5), pol, (0.0, 0.0), 1_000_000_000)
    assert all(e.code != "RAPID_DESCENT" for e in climb_events)

    # Fast DESCENT in NED is +7.5 m/s -> MUST trigger RAPID_DESCENT immediately
    desc_events = mon.evaluate(_frame(vz_mps=7.5), pol, (0.0, 0.0), 1_010_000_000)
    assert any(e.code == "RAPID_DESCENT" and e.recommended_mode == ArbiterMode.EMERGENCY_LAND for e in desc_events)

    # Same semantics from ENU frame (-7.5 m/s UP->DOWN -> +7.5 NED!)
    enu_desc = mon.evaluate(
        _frame(frame_id=CoordinateFrame.WORLD_ENU, vz_mps=-7.5), pol, (0.0, 0.0), 1_020_000_000
    )
    assert any(e.code == "RAPID_DESCENT" for e in enu_desc)


def test_headwind_energy_cell_sag_at_35pct_and_clock_skew_immunity() -> None:
    params = _cfg().energy_params
    calm = compute_rth_energy_wh(
        current_alt_agl_m=10.0,
        rth_alt_agl_m=20.0,
        home_delta_ned_m=(200.0, 0.0),
        wind_ned_mps=(0.0, 0.0),
        battery_soh_pct=100.0,
        battery_temp_c=25.0,
        base_reserve_wh=10.0,
        params=params,
    )
    headwind = compute_rth_energy_wh(
        current_alt_agl_m=10.0,
        rth_alt_agl_m=20.0,
        home_delta_ned_m=(200.0, 0.0),
        wind_ned_mps=(-6.0, 0.0),  # blowing opposite North home vector!
        battery_soh_pct=80.0,
        battery_temp_c=0.0,
        base_reserve_wh=10.0,
        params=params,
    )
    assert headwind.e_cruise_wh > calm.e_cruise_wh
    assert headwind.e_reserve_wh > calm.e_reserve_wh

    mon = FailsafeMonitor(_cfg())
    pol = _policy()

    # Cell sag at 35% SoC triggers CRITICAL_BATTERY_RTH immediately!
    sag_evts = mon.evaluate(
        _frame(battery_pct=35.0, energy_remaining_wh=40.0, battery_cell_voltages_v=[3.8, 3.8, 3.30, 3.8]),
        pol,
        (0.0, 0.0),
        1_000_000_000,
    )
    assert any(e.code == "CRITICAL_BATTERY_RTH" and e.recommended_mode == ArbiterMode.RTH for e in sag_evts)

    # UTC wall clock jumps wildly backward/forward -> staleness MUST ignore UTC & use monotonic_ns!
    skewed_ts = DualTimestamp(
        monotonic_ns=1_000_000_000,
        utc_wall_ns=1_000_000,  # bogus jumped UTC
        clock_source=ClockSource.FC_SYNC,
        clock_uncertainty_ms=1.0,
    )
    fresh = mon.evaluate(_frame(timestamp=skewed_ts), pol, (0.0, 0.0), 1_100_000_000)
    assert all(e.code != "TELEMETRY_STALE" for e in fresh)
    stale = mon.evaluate(_frame(timestamp=skewed_ts), pol, (0.0, 0.0), 1_700_000_000)
    assert any(e.code == "TELEMETRY_STALE" for e in stale)


def test_all_watchdogs_debounce_hysteresis_and_vio_recommendation() -> None:
    mon = FailsafeMonitor(_cfg())
    pol = _policy()
    bad_ts = DualTimestamp(
        monotonic_ns=1_000_000_000,
        utc_wall_ns=1_797_937_200_000_000_000,
        clock_source=ClockSource.FC_SYNC,
        clock_uncertainty_ms=1.0,
    )

    def mk(mono: int, **kw: object) -> TelemetryFrame:
        return _frame(
            timestamp=DualTimestamp(
                monotonic_ns=mono,
                utc_wall_ns=bad_ts.utc_wall_ns,
                clock_source=ClockSource.FC_SYNC,
                clock_uncertainty_ms=1.0,
            ),
            **kw,
        )

    # Initial breach at t=0 -> suppressed by 100 ms debounce (except immediate criticals)
    f0 = mk(
        1_000_000_000,
        roll_deg=42.0,
        energy_remaining_wh=14.0,  # inside warn margin
        gps_fix_type=1,
        vio_confidence=0.85,
        ekf_variance=0.9,
        compass_health=HealthStatus.CRITICAL,
        wind_est_vx_vy_mps=(11.0, 2.0),
        rc_rssi_pct=10.0,
        free_storage_mb=512,
        battery_temp_c=60.0,
    )
    e0 = {e.code for e in mon.evaluate(f0, pol, (0.0, 0.0), 1_000_000_000)}
    assert "ATTITUDE_CRITICAL" in e0
    assert "GPS_DEGRADED" not in e0

    # After 120 ms continuous breach -> all debounced rules fire!
    f1 = mk(
        1_120_000_000,
        roll_deg=0.0,
        energy_remaining_wh=14.0,
        gps_fix_type=1,
        vio_confidence=0.85,
        ekf_variance=0.9,
        compass_health=HealthStatus.CRITICAL,
        wind_est_vx_vy_mps=(11.0, 2.0),
        rc_rssi_pct=10.0,
        free_storage_mb=512,
        battery_temp_c=60.0,
    )
    evts = mon.evaluate(f1, pol, (0.0, 0.0), 1_120_000_000)
    codes = {e.code for e in evts}
    assert {
        "LOW_BATTERY_WARN",
        "GPS_DEGRADED",
        "EKF_UNHEALTHY",
        "COMPASS_INTERFERENCE",
        "WIND_EXCEEDS_ENVELOPE",
        "RC_LINK_DEGRADED",
        "STORAGE_LOW",
        "THERMAL_THROTTLE",
    }.issubset(codes)
    gps_evt = next(e for e in evts if e.code == "GPS_DEGRADED")
    assert gps_evt.recommended_mode == ArbiterMode.VIO_LOCAL_NAV

    # Cleared for only 50 ms -> hysteresis KEEPS alerts active (prevents flapping)
    f2 = mk(1_170_000_000, wind_est_vx_vy_mps=None)
    e2 = {e.code for e in mon.evaluate(f2, pol, (0.0, 0.0), 1_170_000_000)}
    assert "GPS_DEGRADED" in e2

    # Still breached after already active (line 55: steady-state active return True)
    f2b = mk(1_200_000_000, gps_fix_type=1, vio_confidence=0.2)
    evts2b = mon.evaluate(f2b, pol, (0.0, 0.0), 1_200_000_000)
    gps2b = next(e for e in evts2b if e.code == "GPS_DEGRADED")
    assert gps2b.recommended_mode == ArbiterMode.EMERGENCY_LAND

    # First clean sample after re-breach starts clear timer (hysteresis still holds alert)
    f3 = mk(1_450_000_000)
    e3 = {e.code for e in mon.evaluate(f3, pol, (0.0, 0.0), 1_450_000_000)}
    assert "GPS_DEGRADED" in e3
    assert "EKF_UNHEALTHY" not in e3

    # Cleared past 200 ms hysteresis -> cleanly drops!
    f4 = mk(1_660_000_000)
    e4 = {e.code for e in mon.evaluate(f4, pol, (0.0, 0.0), 1_660_000_000)}
    assert "GPS_DEGRADED" not in e4
