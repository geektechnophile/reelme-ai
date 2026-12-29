"""Unit tests for S1-T2 frame-safe, dual-timestamp, multi-tenant, beacon, action & fleet contracts."""

import pytest
from pydantic import ValidationError

from drone_contracts import (
    ActionEvent,
    ActionEventType,
    ActivityProfile,
    AirspaceSlotReservation,
    AltitudeDatum,
    ArbiterMode,
    AuditRecord,
    BeaconPose,
    ClockSource,
    CommandSource,
    CoordinateFrame,
    CreatorStyleProfile,
    DualTimestamp,
    ExecutionContext,
    FleetAssignment,
    HealthStatus,
    RemoteIdStatus,
    SafetyEvent,
    SafetyProfile,
    SubjectClass,
    SubjectSelection,
    TelemetryFrame,
    VelocityCommand,
    Violation,
    ViolationSeverity,
    assert_compatible_frame,
    check_same_clock_domain,
    monotonic_elapsed_ms,
)
from drone_contracts.telemetry import AcousticQuietProfile

POLICY_HASH = "sha256:" + "a" * 64


def make_ctx() -> ExecutionContext:
    return ExecutionContext(
        tenant_id="tnt_creator_01",
        org_id="org_default",
        user_id="usr_pilot_07",
        pilot_rpl_id=None,
        drone_id="drn_micro_01",
        uin="UA00XXXXXXX",
        session_id="ses_901",
        mission_id="msn_042",
        plan_id="mission_042",
        command_id="cmd_104",
        correlation_id="cor_7e41",
    )


def make_ts(mono_ns: int = 1_000_000_000, src: ClockSource = ClockSource.FC_SYNC) -> DualTimestamp:
    return DualTimestamp(
        monotonic_ns=mono_ns,
        utc_wall_ns=1_797_937_200_000_000_000,
        clock_source=src,
        clock_uncertainty_ms=1.5,
    )


def make_telem(frame: CoordinateFrame = CoordinateFrame.WORLD_NED) -> TelemetryFrame:
    return TelemetryFrame(
        timestamp=make_ts(),
        context=make_ctx(),
        frame_id=frame,
        lat_deg=13.6288,
        lon_deg=79.4192,
        alt_m=225.0,
        alt_datum=AltitudeDatum.AMSL_WGS84,
        agl_m=4.5,
        vx_mps=1.2,
        vy_mps=-0.3,
        vz_mps=0.1,
        roll_deg=2.0,
        pitch_deg=-1.5,
        yaw_deg=178.0,
        armed=True,
        battery_pct=82.0,
        battery_voltage_v=15.6,
        battery_cell_voltages_v=[3.9, 3.9, 3.9, 3.9],
        battery_current_a=12.4,
        battery_temp_c=31.0,
        battery_soh_pct=96.0,
        energy_remaining_wh=58.0,
        gps_fix_type=3,
        satellites=14,
        hdop=0.8,
        ekf_variance=0.02,
        vio_confidence=0.95,
        imu_health=HealthStatus.HEALTHY,
        compass_health=HealthStatus.HEALTHY,
        rc_rssi_pct=90.0,
        beacon_rssi_dbm=-61.0,
        link_quality_pct=98.0,
        wind_est_vx_vy_mps=(2.0, -1.0),
        free_storage_mb=24000,
        remote_id_status=RemoteIdStatus.OK,
        sensor_health={"lidar": HealthStatus.HEALTHY, "tof": HealthStatus.HEALTHY},
        active_mode=ArbiterMode.VIO_LOCAL_NAV,
    )


def make_cmd(frame: CoordinateFrame = CoordinateFrame.WORLD_NED) -> VelocityCommand:
    return VelocityCommand(
        timestamp=make_ts(1_020_000_000),
        seq_num=7,
        nonce="abc12345",
        source=CommandSource.AUTO_FOLLOW,
        priority=5,
        frame_id=frame,
        vx_mps=1.0,
        vy_mps=0.0,
        vz_mps=0.0,
        yaw_rate_dps=5.0,
        ttl_ms=250,
    )


def test_arbiter_has_11_states_including_vio() -> None:
    assert len(ArbiterMode) == 11
    assert ArbiterMode.VIO_LOCAL_NAV in ArbiterMode


def test_telemetry_and_command_roundtrip_and_frozen() -> None:
    telem = make_telem()
    raw = telem.model_dump_json()
    assert TelemetryFrame.model_validate_json(raw) == telem
    assert_compatible_frame(telem, make_cmd())
    with pytest.raises(ValidationError):
        telem.battery_pct = 50.0  # type: ignore[misc]


def test_frame_mismatch_and_invalid_ranges_rejected() -> None:
    with pytest.raises(ValueError, match="Frame mismatch"):
        assert_compatible_frame(make_telem(CoordinateFrame.WORLD_NED), make_cmd(CoordinateFrame.WORLD_ENU))
    with pytest.raises(ValidationError):
        make_telem(CoordinateFrame.CAMERA_OPTICAL)
    with pytest.raises(ValidationError):
        make_cmd(CoordinateFrame.CAMERA_OPTICAL)
    with pytest.raises(ValidationError):
        TelemetryFrame.model_validate({**make_telem().model_dump(), "battery_pct": 105.0})
    with pytest.raises(ValidationError):
        TelemetryFrame.model_validate({**make_telem().model_dump(), "battery_cell_voltages_v": [6.1]})
    with pytest.raises(ValidationError):
        TelemetryFrame.model_validate({**make_telem().model_dump(), "schema_version": "bad-ver"})
    with pytest.raises(ValidationError):
        TelemetryFrame.model_validate({**make_telem().model_dump(), "extra_unexpected": 1})


def test_clock_domain_checks() -> None:
    t1 = make_ts(1_000_000_000, ClockSource.FC_SYNC)
    t2 = make_ts(1_025_000_000, ClockSource.FC_SYNC)
    t_other = make_ts(1_025_000_000, ClockSource.PHONE_EST)
    assert monotonic_elapsed_ms(t1, t2) == 25.0
    check_same_clock_domain(t1, t2)
    with pytest.raises(ValueError, match="different clock domains"):
        monotonic_elapsed_ms(t1, t_other)
    with pytest.raises(ValueError, match="backwards"):
        monotonic_elapsed_ms(t2, t1)


def test_v21_schemas_and_validators() -> None:
    prof = SafetyProfile(
        profile_id="micro_sport",
        activity_profile=ActivityProfile.SPORT_ACTION,
        max_speed_mps=15.0,
        max_alt_agl_m=60.0,
        min_safe_alt_agl_m=1.5,
        max_tilt_deg=35.0,
        max_descent_rate_mps=6.0,
        max_wind_mps=10.0,
        min_clearance_m=2.5,
        hard_stop_clearance_m=1.2,
        min_cell_voltage_v=3.45,
        reserve_energy_wh=12.0,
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
    assert prof.activity_profile == ActivityProfile.SPORT_ACTION

    with pytest.raises(ValidationError):
        SafetyProfile.model_validate({**prof.model_dump(), "min_safe_alt_agl_m": 70.0})
    with pytest.raises(ValidationError):
        SafetyProfile.model_validate({**prof.model_dump(), "hard_stop_clearance_m": 5.0})

    sel = SubjectSelection(
        timestamp=make_ts(),
        context=make_ctx(),
        track_id="trk_1",
        subject_class=SubjectClass.PERSON,
        bbox_norm=(0.2, 0.1, 0.6, 0.8),
        beacon_id="bcn_01",
    )
    assert sel.beacon_id == "bcn_01"
    with pytest.raises(ValidationError):
        SubjectSelection.model_validate({**sel.model_dump(), "bbox_norm": (0.8, 0.1, 0.2, 0.8)})

    beacon = BeaconPose(
        beacon_id="bcn_01",
        timestamp=make_ts(),
        frame_id=CoordinateFrame.WORLD_ENU,
        x_m=1.0,
        y_m=2.0,
        z_m=1.5,
        position_sigma_m=0.3,
        rssi_dbm=-58.0,
        source="UWB",
        sos_button_pressed=False,
        battery_pct=77.0,
    )
    assert beacon.source == "UWB"

    evt = ActionEvent(
        event_id="act_1",
        timestamp=make_ts(),
        event_type=ActionEventType.SUMMIT_STOP,
        confidence=0.92,
        subject_track_id="trk_1",
        duration_ms=2000,
    )
    assert evt.event_type == ActionEventType.SUMMIT_STOP

    style = CreatorStyleProfile(
        style_profile_id="sty_1",
        user_id="usr_pilot_07",
        preferred_orbit_direction="right",
        preferred_pacing="dynamic",
        preferred_preset_id="horizon_flip",
        preferred_lut_id="golden_hour",
        updated_utc_ns=1_797_937_200_000_000_000,
    )
    assert style.preferred_preset_id == "horizon_flip"

    se = SafetyEvent(
        event_id="se_1",
        timestamp=make_ts(),
        code="LOW_BATTERY_WARN",
        severity=HealthStatus.WARN,
        recommended_mode=ArbiterMode.RTH,
        details="Approaching dynamic Wh reserve",
    )
    assert se.recommended_mode == ArbiterMode.RTH

    vio = Violation(
        code="ALT_CLAMP",
        severity=ViolationSeverity.CLAMPED,
        field_path="steps[0].altitude_agl_m",
        requested_value="0.3",
        enforced_value="1.5",
        layer=2,
        message="Clamped to statutory AGL floor",
    )
    assert vio.layer == 2

    rec = AuditRecord(
        record_id="aud_1",
        timestamp=make_ts(),
        context=make_ctx(),
        event_category="MODE_TRANSITION",
        policy_hash=POLICY_HASH,
        payload_digest_sha256="b" * 64,
        prev_hash="0" * 64,
        entry_hash="c" * 64,
        summary="AUTO_FOLLOW -> VIO_LOCAL_NAV",
    )
    assert rec.policy_hash == POLICY_HASH
    with pytest.raises(ValidationError):
        AuditRecord.model_validate({**rec.model_dump(), "policy_hash": "bad-hash"})

    fa = FleetAssignment(
        assignment_id="fa_1",
        tenant_id="tnt_1",
        drone_id="drn_1",
        mission_id="msn_1",
        assigned_utc_ns=100,
        status="ACTIVE",
    )
    assert fa.status == "ACTIVE"

    slot = AirspaceSlotReservation(
        reservation_id="res_1",
        tenant_id="tnt_1",
        drone_id="drn_1",
        frame_id=CoordinateFrame.WORLD_ENU,
        min_x_m=0.0,
        max_x_m=10.0,
        min_y_m=0.0,
        max_y_m=10.0,
        min_z_m=5.0,
        max_z_m=20.0,
        start_utc_ns=100,
        end_utc_ns=500,
    )
    assert slot.max_z_m == 20.0
    with pytest.raises(ValidationError):
        AirspaceSlotReservation.model_validate({**slot.model_dump(), "min_x_m": 20.0})
    with pytest.raises(ValidationError):
        AirspaceSlotReservation.model_validate({**slot.model_dump(), "end_utc_ns": 50})
    with pytest.raises(ValidationError):
        AirspaceSlotReservation.model_validate({**slot.model_dump(), "frame_id": CoordinateFrame.BODY_FRD})
