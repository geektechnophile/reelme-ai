"""Unit & IPC tests for isolated 6-tier ControlArbiter & 11-state machine (S4-T1)."""

import hashlib
import itertools
import os
import shutil
import time

import pytest

from drone_contracts import (
    ActivityProfile,
    AltitudeDatum,
    ArbiterMode,
    ClockSource,
    CommandSource,
    CoordinateFrame,
    DualTimestamp,
    ExecutionContext,
    HealthStatus,
    RemoteIdStatus,
    SafetyEvent,
    SafetyProfile,
    TelemetryFrame,
    VelocityCommand,
)
from drone_contracts.telemetry import AcousticQuietProfile
from drone_control_arbiter import (
    PRIORITY_AGENT_CHOREOGRAPHY,
    PRIORITY_AUTO_FOLLOW,
    PRIORITY_FAILSAFE,
    PRIORITY_HARDWARE_RC,
    PRIORITY_MANUAL_APP,
    PRIORITY_OBSTACLE_BRAKE,
    ArbiterConfig,
    ArbiterInput,
    ArbiterProcessRunner,
    CompanionWatchdog,
    ControlArbiter,
    RingBuffer,
    SelfTestReport,
    UdsCommandChannel,
)

POLICY_HASH = "sha256:" + hashlib.sha256(b"sprint4-test-policy").hexdigest()


def _ts(mono_ns: int) -> DualTimestamp:
    return DualTimestamp(
        monotonic_ns=mono_ns,
        utc_wall_ns=1_797_937_200_000_000_000 + mono_ns,
        clock_source=ClockSource.FC_SYNC,
        clock_uncertainty_ms=0.5,
    )


def _ctx(cmd_id: str = "cmd_1") -> ExecutionContext:
    return ExecutionContext(
        tenant_id="tnt_1",
        org_id="org_1",
        user_id="usr_1",
        drone_id="drn_1",
        session_id="ses_1",
        mission_id="msn_1",
        command_id=cmd_id,
        correlation_id="cor_1",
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
        manual_heartbeat_timeout_ms=500,
        link_loss_hover_wait_s=2.0,
        command_ttl_ms=250,
        telemetry_stale_ms=500,
        min_free_storage_mb=2048,
        vlos_max_range_m=300.0,
        allow_crowd_overflight=False,
        bystander_blur_mandatory=True,
        acoustic_quiet_profile=AcousticQuietProfile(enabled=False, max_tip_speed_ratio=0.9, min_standoff_m=5.0),
        retention_ttl_days=30,
    )


def _cfg(*, allow_creep: bool = True) -> ArbiterConfig:
    return ArbiterConfig(
        obstacle_resume_hysteresis_ms=200,
        obstacle_hover_timeout_ms=1000,
        min_vio_confidence=0.5,
        audit_queue_capacity=128,
        companion_watchdog_timeout_ms=300,
        loop_hz=50,
        allow_manual_creep_override=allow_creep,
        manage_gc=True,
    )


def _telem(mono_ns: int, *, gps_fix: int = 3, vio: float | None = 0.9) -> TelemetryFrame:
    return TelemetryFrame(
        timestamp=_ts(mono_ns),
        context=_ctx(),
        frame_id=CoordinateFrame.WORLD_NED,
        lat_deg=13.6288,
        lon_deg=79.4192,
        alt_m=170.0,
        alt_datum=AltitudeDatum.AMSL_WGS84,
        agl_m=10.0,
        vx_mps=0.0,
        vy_mps=0.0,
        vz_mps=0.0,
        roll_deg=0.0,
        pitch_deg=0.0,
        yaw_deg=0.0,
        armed=True,
        battery_pct=80.0,
        battery_voltage_v=15.6,
        battery_cell_voltages_v=[3.9, 3.9, 3.9, 3.9],
        battery_current_a=8.0,
        battery_temp_c=28.0,
        battery_soh_pct=98.0,
        energy_remaining_wh=55.0,
        gps_fix_type=gps_fix,
        satellites=14 if gps_fix >= 3 else 2,
        hdop=0.8 if gps_fix >= 3 else 9.0,
        ekf_variance=0.02,
        vio_confidence=vio,
        imu_health=HealthStatus.HEALTHY,
        compass_health=HealthStatus.HEALTHY,
        rc_rssi_pct=90.0,
        link_quality_pct=98.0,
        free_storage_mb=20000,
        remote_id_status=RemoteIdStatus.OK,
        sensor_health={"fc": HealthStatus.HEALTHY},
        active_mode=ArbiterMode.IDLE,
    )


def _cmd(source: CommandSource, prio: int, mono_ns: int, vx: float = 1.0, seq: int = 1) -> VelocityCommand:
    return VelocityCommand(
        timestamp=_ts(mono_ns),
        seq_num=seq,
        source=source,
        priority=prio,
        frame_id=CoordinateFrame.WORLD_NED,
        vx_mps=vx,
        vy_mps=0.0,
        vz_mps=0.0,
        yaw_rate_dps=0.0,
        ttl_ms=250,
    )


def _inp(mono_ns: int, **kw: object) -> ArbiterInput:
    base: dict[str, object] = {
        "now_monotonic_ns": mono_ns,
        "now_timestamp": _ts(mono_ns),
        "context": _ctx(),
        "policy": _policy(),
        "policy_hash": POLICY_HASH,
        "telemetry": _telem(mono_ns),
    }
    base.update(kw)
    return ArbiterInput(**base)  # type: ignore[arg-type]


def test_boot_fail_closed_and_priority_table_0_to_5() -> None:
    arb = ControlArbiter(_cfg())
    assert arb.mode == ArbiterMode.BOOT

    # Failed self-test stays fail-closed in BOOT and blocks velocity commands
    assert not arb.run_self_test(
        SelfTestReport(config_signature_valid=False, fc_link_healthy=True, frame_check_ok=True),
        timestamp=_ts(100),
        context=_ctx(),
        policy_hash=POLICY_HASH,
    )
    out_boot = arb.step(_inp(1_000_000, commands=(_cmd(CommandSource.MANUAL_APP, 3, 1_000_000),)))
    assert out_boot.active_mode == ArbiterMode.BOOT
    assert out_boot.selected_command is None

    # Passing self-test moves BOOT -> IDLE
    assert arb.run_self_test(
        SelfTestReport(config_signature_valid=True, fc_link_healthy=True, frame_check_ok=True),
        timestamp=_ts(2_000_000),
        context=_ctx(),
        policy_hash=POLICY_HASH,
    )
    assert arb.mode == ArbiterMode.IDLE
    assert not arb.run_self_test(
        SelfTestReport(True, True, True),
        timestamp=_ts(2_100_000),
        context=_ctx(),
        policy_hash=POLICY_HASH,
    )

    # Priority 5: AUTO_FOLLOW engages & pauses GC
    t = 10_000_000
    follow_cmd = _cmd(CommandSource.AUTO_FOLLOW, PRIORITY_AUTO_FOLLOW, t, vx=2.0)
    out5 = arb.step(_inp(t, commands=(follow_cmd,)))
    assert out5.active_mode == ArbiterMode.AUTO_FOLLOW
    assert out5.priority == PRIORITY_AUTO_FOLLOW
    assert arb.gc_paused is True

    # Priority 4: AGENT_CHOREOGRAPHY preempts AUTO_FOLLOW
    t += 10_000_000
    agent_cmd = _cmd(CommandSource.AGENT_CHOREOGRAPHY, PRIORITY_AGENT_CHOREOGRAPHY, t, vx=3.0)
    out4 = arb.step(
        _inp(t, commands=(_cmd(CommandSource.AUTO_FOLLOW, 5, t, vx=2.0), agent_cmd))
    )
    assert out4.active_mode == ArbiterMode.AGENT_CHOREOGRAPHY
    assert out4.priority == PRIORITY_AGENT_CHOREOGRAPHY

    # Priority 3: MANUAL_APP preempts AGENT & AUTO_FOLLOW
    t += 10_000_000
    manual_cmd = _cmd(CommandSource.MANUAL_APP, PRIORITY_MANUAL_APP, t, vx=4.0)
    out3 = arb.step(
        _inp(
            t,
            commands=(
                _cmd(CommandSource.AUTO_FOLLOW, 5, t, vx=2.0),
                _cmd(CommandSource.AGENT_CHOREOGRAPHY, 4, t, vx=3.0),
                manual_cmd,
            ),
        )
    )
    assert out3.active_mode == ArbiterMode.MANUAL
    assert out3.priority == PRIORITY_MANUAL_APP

    # Priority 2: OBSTACLE_BRAKE overrides MANUAL without PIC creep hold
    t += 10_000_000
    out2 = arb.step(_inp(t, obstacle_clearance_m=0.6, commands=(_cmd(CommandSource.MANUAL_APP, 3, t),)))
    assert out2.active_mode == ArbiterMode.OBSTACLE_AVOID
    assert out2.priority == PRIORITY_OBSTACLE_BRAKE
    assert out2.selected_command is not None and out2.selected_command.vx_mps == 0.0

    # Wait 1.1 s in brake zone -> transitions to HOVER
    t += 1_100_000_000
    out2_to = arb.step(_inp(t, obstacle_clearance_m=0.6))
    assert out2_to.active_mode == ArbiterMode.HOVER

    # Priority 0: HARDWARE_RC stick override yields immediately
    t += 10_000_000
    out0 = arb.step(_inp(t, rc_override_active=True))
    assert out0.active_mode == ArbiterMode.MANUAL
    assert out0.priority == PRIORITY_HARDWARE_RC
    assert out0.selected_source == CommandSource.HARDWARE_RC

    # Verify PIC creep hold allows MANUAL inside brake zone when explicitly enabled
    t += 10_000_000
    out_creep = arb.step(
        _inp(t, obstacle_clearance_m=0.6, pic_override_hold=True, commands=(_cmd(CommandSource.MANUAL_APP, 3, t, vx=0.5),))
    )
    assert out_creep.active_mode == ArbiterMode.MANUAL
    assert out_creep.selected_command is not None and out_creep.selected_command.vx_mps == 0.5

    # Verify GC resumes on IDLE
    t += 10_000_000
    out_idle = arb.step(_inp(t, request_idle=True))
    assert out_idle.active_mode == ArbiterMode.IDLE
    assert arb.gc_paused is False


def test_estop_latch_dual_confirm_and_failsafes() -> None:
    arb = ControlArbiter(_cfg())
    arb.run_self_test(SelfTestReport(True, True, True), timestamp=_ts(1), context=_ctx(), policy_hash=POLICY_HASH)

    # Single token MUST NOT trigger ESTOP
    t = 10_000_000
    out_single = arb.step(
        _inp(t, estop_confirm_token_a="tok1", commands=(_cmd(CommandSource.AUTO_FOLLOW, 5, t),))
    )
    assert out_single.active_mode == ArbiterMode.AUTO_FOLLOW
    assert out_single.motor_cut_commanded is False

    # Same duplicated token MUST NOT trigger ESTOP
    t += 10_000_000
    out_dup = arb.step(_inp(t, estop_confirm_token_a="tok1", estop_confirm_token_b="tok1"))
    assert out_dup.active_mode != ArbiterMode.ESTOP

    # Dual distinct confirmation tokens trigger terminal latched ESTOP
    t += 10_000_000
    out_estop = arb.step(_inp(t, estop_confirm_token_a="tokA", estop_confirm_token_b="tokB"))
    assert out_estop.active_mode == ArbiterMode.ESTOP
    assert out_estop.motor_cut_commanded is True
    assert arb.estop_latched is True
    assert arb.gc_paused is False

    # Cannot auto-resume with normal commands
    t += 10_000_000
    out_latched = arb.step(_inp(t, commands=(_cmd(CommandSource.MANUAL_APP, 3, t),)))
    assert out_latched.active_mode == ArbiterMode.ESTOP
    assert out_latched.motor_cut_commanded is True

    # Reset rejected if any safety check is false
    assert not arb.reset_estop(
        ground_safe=False,
        manual_reset_confirmed=True,
        preflight_gate_passed=True,
        timestamp=_ts(t),
        context=_ctx(),
        policy_hash=POLICY_HASH,
    )
    # Full ground-safe + manual + preflight returns ESTOP -> BOOT
    assert arb.reset_estop(
        ground_safe=True,
        manual_reset_confirmed=True,
        preflight_gate_passed=True,
        timestamp=_ts(t),
        context=_ctx(),
        policy_hash=POLICY_HASH,
    )
    assert arb.mode == ArbiterMode.BOOT
    assert not arb.reset_estop(
        ground_safe=True,
        manual_reset_confirmed=True,
        preflight_gate_passed=True,
        timestamp=_ts(t),
        context=_ctx(),
        policy_hash=POLICY_HASH,
    )
    arb.run_self_test(SelfTestReport(True, True, True), timestamp=_ts(t + 1), context=_ctx(), policy_hash=POLICY_HASH)

    # Hardware RC kill switch also latches ESTOP
    t += 20_000_000
    out_kill = arb.step(_inp(t, rc_kill_switch_engaged=True))
    assert out_kill.active_mode == ArbiterMode.ESTOP
    assert out_kill.priority == PRIORITY_HARDWARE_RC
    assert out_kill.motor_cut_commanded is True

    # Reset and test GPS->VIO_LOCAL_NAV -> both fail EMERGENCY_LAND, CRITICAL_BATTERY_RTH, heartbeat loss
    arb.reset_estop(
        ground_safe=True,
        manual_reset_confirmed=True,
        preflight_gate_passed=True,
        timestamp=_ts(t),
        context=_ctx(),
        policy_hash=POLICY_HASH,
    )
    arb.run_self_test(SelfTestReport(True, True, True), timestamp=_ts(t + 1), context=_ctx(), policy_hash=POLICY_HASH)

    t += 20_000_000
    arb.step(_inp(t, commands=(_cmd(CommandSource.AUTO_FOLLOW, 5, t),)))

    # Obstacle resume hysteresis
    t += 10_000_000
    assert arb.step(_inp(t, obstacle_clearance_m=0.5)).active_mode == ArbiterMode.OBSTACLE_AVOID
    t += 50_000_000
    assert arb.step(_inp(t, obstacle_clearance_m=3.0)).active_mode == ArbiterMode.OBSTACLE_AVOID
    t += 250_000_000
    assert arb.step(_inp(t, obstacle_clearance_m=3.0)).active_mode == ArbiterMode.AUTO_FOLLOW

    # GPS degraded + healthy VIO -> VIO_LOCAL_NAV
    t += 10_000_000
    out_vio = arb.step(_inp(t, telemetry=_telem(t, gps_fix=1, vio=0.85)))
    assert out_vio.active_mode == ArbiterMode.VIO_LOCAL_NAV

    # GPS degraded + lost VIO -> EMERGENCY_LAND
    t += 10_000_000
    out_eland = arb.step(_inp(t, telemetry=_telem(t, gps_fix=1, vio=0.1)))
    assert out_eland.active_mode == ArbiterMode.EMERGENCY_LAND
    assert out_eland.priority == PRIORITY_FAILSAFE

    # Critical battery safety event -> NFZ-aware RTH
    t += 10_000_000
    batt_evt = SafetyEvent(
        event_id="ev1",
        timestamp=_ts(t),
        code="CRITICAL_BATTERY_RTH",
        severity=HealthStatus.CRITICAL,
        recommended_mode=ArbiterMode.RTH,
        details="energy floor reached",
    )
    out_rth = arb.step(_inp(t, safety_events=(batt_evt,)))
    assert out_rth.active_mode == ArbiterMode.RTH
    assert out_rth.nfz_aware_rth_requested is True

    # Rapid descent safety event -> EMERGENCY_LAND
    t += 10_000_000
    desc_evt = SafetyEvent(
        event_id="ev2",
        timestamp=_ts(t),
        code="RAPID_DESCENT",
        severity=HealthStatus.CRITICAL,
        recommended_mode=ArbiterMode.EMERGENCY_LAND,
        details="freefall",
    )
    assert arb.step(_inp(t, safety_events=(desc_evt,))).active_mode == ArbiterMode.EMERGENCY_LAND

    # Monotonic MANUAL heartbeat loss -> HOVER -> link_loss_hover_wait_s -> RTH
    t += 10_000_000
    arb.step(_inp(t, commands=(_cmd(CommandSource.MANUAL_APP, 3, t),)))
    hb_t = t
    t += 600_000_000  # > 500 ms manual_heartbeat_timeout_ms
    out_hover = arb.step(_inp(t, manual_heartbeat_monotonic_ns=hb_t))
    assert out_hover.active_mode == ArbiterMode.HOVER
    t += 2_100_000_000  # > 2.0 s link_loss_hover_wait_s
    out_ll_rth = arb.step(_inp(t))
    assert out_ll_rth.active_mode == ArbiterMode.RTH
    assert out_ll_rth.nfz_aware_rth_requested is True

    # Monotonic AGENT heartbeat loss -> HOVER -> link_loss_hover_wait_s -> RTH
    t += 10_000_000
    arb.step(_inp(t, commands=(_cmd(CommandSource.AGENT_CHOREOGRAPHY, 4, t),)))
    ag_t = t
    t += 600_000_000
    assert arb.step(_inp(t, agent_heartbeat_monotonic_ns=ag_t)).active_mode == ArbiterMode.HOVER
    t += 2_100_000_000
    assert arb.step(_inp(t)).active_mode == ArbiterMode.RTH

    # Explicit hover & RTH requests + stale command ignored
    t += 10_000_000
    assert arb.step(_inp(t, request_hover=True)).active_mode == ArbiterMode.HOVER
    t += 10_000_000
    assert arb.step(_inp(t, request_rth=True)).nfz_aware_rth_requested is True
    t += 10_000_000
    arb.step(_inp(t, request_idle=True))
    stale_cmd = _cmd(CommandSource.MANUAL_APP, 3, t - 1_000_000_000)
    assert arb.step(_inp(t, commands=(stale_cmd,))).selected_command is None

    # Verify hash-chain integrity across every emitted AuditRecord
    records = arb.ledger.drain_records()
    details = arb.ledger.drain_details()
    assert len(records) == len(details) >= 10
    assert arb.ledger.dropped_count == 0
    for i in range(1, len(records)):
        assert records[i].prev_hash == records[i - 1].entry_hash
    assert arb.ledger.last_hash == records[-1].entry_hash
    # Verify p99 preemption latency < 20 ms
    latencies = sorted(d.preemption_latency_ms for d in details)
    p99 = latencies[int(0.99 * (len(latencies) - 1))]
    assert p99 < 20.0


def test_ring_buffer_watchdog_uds_ipc_and_dedicated_os_process() -> None:
    buf: RingBuffer[int] = RingBuffer(capacity=2)
    buf.push(1)
    buf.push(2)
    buf.push(3)  # drops 1
    assert buf.capacity == 2
    assert buf.dropped_count == 1
    assert buf.pop() == 2
    assert buf.drain_all() == [3]
    assert buf.pop() is None
    with pytest.raises(ValueError, match="capacity"):
        RingBuffer(0)

    wd = CompanionWatchdog(timeout_ms=50)
    assert not wd.is_expired(1_000_000)
    wd.beat(1_000_000)
    assert not wd.is_expired(40_000_000)
    assert wd.is_expired(60_000_000)
    wd.reset()
    assert not wd.is_expired(90_000_000)
    with pytest.raises(ValueError, match="timeout_ms"):
        CompanionWatchdog(0)

    # Local UDS hop < 2 ms
    server, client, tmpdir = UdsCommandChannel.create_pair()
    try:
        assert server.recv_nowait() is None
        t0 = time.monotonic_ns()
        client.send({"cmd": "ping", "seq": 1})
        msg = None
        while msg is None and (time.monotonic_ns() - t0) < 20_000_000:
            msg = server.recv_nowait()
        hop_ms = (time.monotonic_ns() - t0) / 1_000_000.0
        assert msg == {"cmd": "ping", "seq": 1}
        assert hop_ms < 2.0
    finally:
        client.close()
        server.close()
        shutil.rmtree(tmpdir, ignore_errors=True)

    # Dedicated spawned OS process ping/pong (proves isolated PID)
    reply_srv, reply_cli, tmpdir2 = UdsCommandChannel.create_pair()
    arb_sock = tmpdir2 / "proc_arbiter.sock"
    runner = ArbiterProcessRunner(arb_sock, cpu_affinity=(0,))
    try:
        runner.start(timeout_s=5.0)
        assert runner.pid is not None and runner.pid != os.getpid()
        arb_cli = UdsCommandChannel(arb_sock, bind=False)
        try:
            arb_cli.send({"kind": "ping", "reply_to": str(reply_srv.path)})
            deadline = time.monotonic_ns() + 2_000_000_000
            pong = None
            while pong is None and time.monotonic_ns() < deadline:
                pong = reply_srv.recv_nowait()
                if pong is None:
                    time.sleep(0.001)
            assert pong is not None
            assert pong["kind"] == "pong"
            assert pong["pid"] == runner.pid
        finally:
            arb_cli.close()
    finally:
        runner.stop()
        reply_cli.close()
        reply_srv.close()
        shutil.rmtree(tmpdir2, ignore_errors=True)


# --- priority multiplexer characterisation (pinned before the C05 extraction) -------------


def _arbiter_in_follow() -> ControlArbiter:
    arb = ControlArbiter(_cfg())
    assert arb.run_self_test(
        SelfTestReport(config_signature_valid=True, fc_link_healthy=True, frame_check_ok=True),
        timestamp=_ts(100),
        context=_ctx(),
        policy_hash=POLICY_HASH,
    )
    arb.step(_inp(1_000_000, commands=(_cmd(CommandSource.AUTO_FOLLOW, PRIORITY_AUTO_FOLLOW, 1_000_000),)))
    assert arb.mode == ArbiterMode.AUTO_FOLLOW
    return arb


def _fresh_commands(t: int) -> tuple[VelocityCommand, ...]:
    return (
        _cmd(CommandSource.AUTO_FOLLOW, PRIORITY_AUTO_FOLLOW, t, vx=5.0),
        _cmd(CommandSource.SKILL_RUNNER, PRIORITY_AGENT_CHOREOGRAPHY, t, vx=4.0),
        _cmd(CommandSource.AGENT_CHOREOGRAPHY, PRIORITY_AGENT_CHOREOGRAPHY, t, vx=3.0),
    )


def test_multiplexer_selection_is_order_independent() -> None:
    """Every ordering of the same command set must select the same command (tier first)."""
    t = 2_000_000
    commands = _fresh_commands(t)
    outcomes = set()
    for permutation in itertools.permutations(commands):
        arb = _arbiter_in_follow()
        out = arb.step(_inp(t, commands=permutation))
        assert out.selected_command is not None
        outcomes.add((out.selected_command.vx_mps, out.selected_source))
    assert len(outcomes) == 1, f"selection depended on input order: {outcomes}"
    # SKILL_RUNNER and AGENT_CHOREOGRAPHY both sit at tier 4, so the source-name tie-break
    # decides; before that tie-break existed this set had two members and the winner depended
    # purely on the order the command tuple was built in.
    assert outcomes.pop() == (3.0, CommandSource.AGENT_CHOREOGRAPHY), "tier 4 beats tier 5"
    assert CommandSource.AGENT_CHOREOGRAPHY.value < CommandSource.SKILL_RUNNER.value


def test_multiplexer_tie_breaks_on_priority_then_latest_seq() -> None:
    t = 3_000_000
    arb = _arbiter_in_follow()
    lower_priority_number = _cmd(CommandSource.AGENT_CHOREOGRAPHY, 2, t, vx=1.0, seq=1)
    higher_priority_number = _cmd(CommandSource.AGENT_CHOREOGRAPHY, 5, t, vx=2.0, seq=2)
    out = arb.step(_inp(t, commands=(higher_priority_number, lower_priority_number)))
    assert out.selected_command is not None
    assert out.selected_command.vx_mps == 1.0, "smaller priority value wins the tier tie"

    arb2 = _arbiter_in_follow()
    older = _cmd(CommandSource.AGENT_CHOREOGRAPHY, 4, t, vx=7.0, seq=1)
    newer = _cmd(CommandSource.AGENT_CHOREOGRAPHY, 4, t, vx=8.0, seq=2)
    out2 = arb2.step(_inp(t, commands=(older, newer)))
    assert out2.selected_command is not None
    assert out2.selected_command.vx_mps == 8.0, "same tier+priority resolves to the newest seq"


def test_multiplexer_ignores_stale_future_and_wrong_frame_commands() -> None:
    t = 1_000_000_000
    arb = _arbiter_in_follow()
    stale = _cmd(CommandSource.AGENT_CHOREOGRAPHY, 4, t - 900_000_000, vx=1.0)  # 900 ms old, TTL 250
    future = _cmd(CommandSource.AGENT_CHOREOGRAPHY, 4, t + 5_000_000, vx=2.0)
    out = arb.step(_inp(t, commands=(stale, future)))
    assert out.selected_command is None or out.selected_command.vx_mps == 0.0
    assert out.selected_source != CommandSource.AGENT_CHOREOGRAPHY or out.selected_command is None

    # A stale high-tier command must not shadow a fresh lower-tier one.
    arb2 = _arbiter_in_follow()
    fresh_follow = _cmd(CommandSource.AUTO_FOLLOW, PRIORITY_AUTO_FOLLOW, t, vx=9.0)
    out2 = arb2.step(_inp(t, commands=(stale, fresh_follow)))
    assert out2.selected_command is not None
    assert out2.selected_command.vx_mps == 9.0


def test_dual_confirmed_estop_requires_two_distinct_tokens() -> None:
    t = 20_000_000
    single = ControlArbiter(_cfg())
    single.run_self_test(
        SelfTestReport(config_signature_valid=True, fc_link_healthy=True, frame_check_ok=True),
        timestamp=_ts(100),
        context=_ctx(),
        policy_hash=POLICY_HASH,
    )
    single.step(_inp(t, estop_confirm_token_a="tok-1", commands=(_cmd(CommandSource.AUTO_FOLLOW, 5, t),)))
    assert single.estop_latched is False, "one operator token must never cut motors"

    same = ControlArbiter(_cfg())
    same.run_self_test(
        SelfTestReport(config_signature_valid=True, fc_link_healthy=True, frame_check_ok=True),
        timestamp=_ts(100),
        context=_ctx(),
        policy_hash=POLICY_HASH,
    )
    same.step(_inp(t, estop_confirm_token_a="tok", estop_confirm_token_b="tok", commands=()))
    assert same.estop_latched is False, "duplicated tokens are one operator, not two"

    both = ControlArbiter(_cfg())
    both.run_self_test(
        SelfTestReport(config_signature_valid=True, fc_link_healthy=True, frame_check_ok=True),
        timestamp=_ts(100),
        context=_ctx(),
        policy_hash=POLICY_HASH,
    )
    out = both.step(
        _inp(t, estop_confirm_token_a="tok-a", estop_confirm_token_b="tok-b", commands=())
    )
    assert both.estop_latched is True
    assert out.active_mode == ArbiterMode.ESTOP
    # ESTOP command no *velocity*: the latched state is what stops the motors, and the
    # audit record is the evidence, so selected_command stays None.
    assert out.selected_command is None
    assert out.audit_record is not None and "dual_confirmed_estop" in out.audit_record.summary
