"""Gate 1 Automated End-to-End Follow-Me & Takeover Scenario (S4-T3).

Runs the full 5-minute (300 s) closed-loop follow-me simulation over `sim/worlds/park.meta.yaml`
+ `sim/models/human_actor` `walk_loop` + isolated `ControlArbiter` + `FollowController`
+ `MockDroneAdapter` sign-convention regression check, emitting a structured JSON KPI artifact.
(Live Gazebo/PX4 SITL container execution of this scenario is tracked under S4-T3-ST1 In Review.)
"""

import asyncio
import hashlib
import json
import math
import time
from pathlib import Path

import yaml
from apps.drone_reel_me.follow_controller import (
    FollowController,
    FollowProfileConfig,
    SimGroundTruthProvider,
)
from sim.models.human_actor.controller import generate_trajectory, load_trajectories

from drone_contracts import (
    ActivityProfile,
    ArbiterMode,
    CommandSource,
    CoordinateFrame,
    ExecutionContext,
    SafetyProfile,
    VelocityCommand,
)
from drone_contracts.telemetry import AcousticQuietProfile
from drone_control_arbiter import ArbiterConfig, ArbiterInput, ControlArbiter, SelfTestReport
from drone_fc_bridge import MockDroneAdapter
from drone_fc_bridge.transforms import velocity_to_ned


def test_gate1_5min_follow_manual_takeover_and_kpis(tmp_path: Path) -> None:
    park_meta = yaml.safe_load(Path("sim/worlds/park.meta.yaml").read_text(encoding="utf-8"))
    assert park_meta["frame_id"] == CoordinateFrame.WORLD_ENU.value

    catalog = load_trajectories(Path("sim/models/human_actor/trajectories.yaml"))
    samples = generate_trajectory(catalog, "walk_loop", duration_s=300.0, seed=7)
    assert len(samples) == 300 * int(catalog["sample_rate_hz"])

    policy_hash = "sha256:" + hashlib.sha256(b"gate1-policy-v1").hexdigest()
    policy = SafetyProfile(
        profile_id="gate1_park",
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
    follow_cfg = FollowProfileConfig(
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
        measurement_sigma_m=0.05,
        command_ttl_ms=250,
    )
    ctx = ExecutionContext(
        tenant_id="tnt_sim",
        org_id="org_sim",
        user_id="usr_sim",
        drone_id="drn_gate1",
        session_id="ses_gate1",
        mission_id="msn_gate1",
        command_id="cmd_gate1",
        correlation_id="cor_gate1",
    )

    arb = ControlArbiter(
        ArbiterConfig(
            obstacle_resume_hysteresis_ms=200,
            obstacle_hover_timeout_ms=1000,
            min_vio_confidence=0.5,
            audit_queue_capacity=1024,
            companion_watchdog_timeout_ms=500,
            loop_hz=30,
            allow_manual_creep_override=False,
            manage_gc=False,  # avoid disabling GC globally across pytest suite
        )
    )
    assert arb.run_self_test(
        SelfTestReport(True, True, True),
        timestamp=samples[0].timestamp,
        context=ctx,
        policy_hash=policy_hash,
    )

    ctrl = FollowController(follow_cfg, SimGroundTruthProvider(samples))
    adapter = MockDroneAdapter(ctx, wind_ned_mps=(0.8, -0.5), control_frame=CoordinateFrame.WORLD_NED)

    async def run_sim() -> dict[str, object]:
        await adapter.connect()
        await adapter.arm()
        await adapter.takeoff(3.0)

        # Sign-convention regression check (NED descent = +vz, ENU descent = -vz)
        assert velocity_to_ned(0.0, 0.0, -2.5, CoordinateFrame.WORLD_ENU)[2] == 2.5
        assert velocity_to_ned(0.0, 0.0, 2.5, CoordinateFrame.WORLD_NED)[2] == 2.5

        s0 = samples[0]
        dn = s0.y_m + follow_cfg.follow_standoff_ned_m[0]
        de = s0.x_m + follow_cfg.follow_standoff_ned_m[1]
        dd = -s0.z_m + follow_cfg.follow_standoff_ned_m[2]
        vn = ve = vd = 0.0
        dt = 1.0 / float(catalog["sample_rate_hz"])

        radial_errors: list[float] = []
        tick_durations_ms: list[float] = []
        preemption_ms: list[float] = []
        collisions = 0
        alt_violations = 0
        takeover_idx = len(samples) // 2
        takeover_verified = False

        for i, s in enumerate(samples):
            t0 = time.monotonic_ns()
            snap = adapter.snapshot_telemetry()
            follow_res = ctrl.compute(
                drone_pos_ned_m=(dn, de, dd),
                telemetry=snap,
                now_monotonic_ns=s.timestamp.monotonic_ns,
                now_timestamp=s.timestamp,
            )
            assert follow_res is not None

            cmds: tuple[VelocityCommand, ...]
            if takeover_idx <= i < takeover_idx + 60:
                manual = VelocityCommand(
                    timestamp=s.timestamp,
                    seq_num=i,
                    source=CommandSource.MANUAL_APP,
                    priority=3,
                    frame_id=CoordinateFrame.WORLD_NED,
                    vx_mps=0.5,
                    vy_mps=0.0,
                    vz_mps=0.0,
                    yaw_rate_dps=0.0,
                    ttl_ms=250,
                )
                cmds = (follow_res.command, manual)
            else:
                cmds = (follow_res.command,)

            out = arb.step(
                ArbiterInput(
                    now_monotonic_ns=s.timestamp.monotonic_ns,
                    now_timestamp=s.timestamp,
                    context=ctx,
                    policy=policy,
                    policy_hash=policy_hash,
                    telemetry=snap,
                    commands=cmds,
                )
            )
            tick_ms = (time.monotonic_ns() - t0) / 1_000_000.0
            tick_durations_ms.append(tick_ms)
            if out.transitioned:
                preemption_ms.append(out.preemption_latency_ms)
            if i == takeover_idx:
                assert out.active_mode == ArbiterMode.MANUAL
                assert out.selected_source == CommandSource.MANUAL_APP
                takeover_verified = True

            assert out.selected_command is not None
            # Sample every 30th tick to adapter to keep test blazing fast while checking full loop
            if i % 30 == 0:
                await adapter.send_velocity(out.selected_command)

            alpha = min(1.0, dt * 8.0)
            vn += alpha * (out.selected_command.vx_mps - vn)
            ve += alpha * (out.selected_command.vy_mps - ve)
            vd += alpha * (out.selected_command.vz_mps - vd)
            dn += vn * dt
            de += ve * dt
            dd += vd * dt

            agl = -dd
            if agl <= 0.05:
                collisions += 1
            if agl < policy.min_safe_alt_agl_m or agl > policy.max_alt_agl_m:
                alt_violations += 1
            if not (takeover_idx <= i < takeover_idx + 120):
                radial_errors.append(follow_res.radial_error_m)

        await adapter.land()
        await adapter.disconnect()

        radial_errors.sort()
        tick_durations_ms.sort()
        preemption_ms.sort()
        p95_err = radial_errors[int(0.95 * (len(radial_errors) - 1))]
        # Compute loop jitter vs median tick duration
        med_tick = tick_durations_ms[len(tick_durations_ms) // 2]
        jitters = sorted(abs(x - med_tick) for x in tick_durations_ms)
        p99_jitter_ms = jitters[int(0.99 * (len(jitters) - 1))]
        p99_preempt_ms = preemption_ms[int(0.99 * (len(preemption_ms) - 1))]
        # Simulated E2E WSS-to-FC latency budget (LAN 3 ms + internal preemption + 1 ms IPC)
        sim_e2e_ms = p99_preempt_ms + 4.0
        assert math.isfinite(p95_err)
        return {
            "gate": "Gate 1",
            "mode": "mock_digital_twin",
            "sitl_container_run": "pending_docker_gpu_host",
            "world": park_meta["world_id"],
            "duration_s": 300.0,
            "samples_processed": len(samples),
            "radial_error_p95_m": round(p95_err, 4),
            "loop_jitter_p99_ms": round(p99_jitter_ms, 4),
            "internal_preemption_p99_ms": round(p99_preempt_ms, 4),
            "simulated_e2e_override_ms": round(sim_e2e_ms, 4),
            "manual_takeover_verified": takeover_verified,
            "collisions": collisions,
            "altitude_violations": alt_violations,
            "audit_records_emitted": len(arb.ledger.drain_records()),
            "audit_dropped": arb.ledger.dropped_count,
        }

    kpis = asyncio.run(run_sim())
    artifact = tmp_path / "gate1_kpis.json"
    artifact.write_text(json.dumps(kpis, indent=2), encoding="utf-8")
    loaded = json.loads(artifact.read_text(encoding="utf-8"))

    assert loaded["manual_takeover_verified"] is True
    assert loaded["collisions"] == 0
    assert loaded["altitude_violations"] == 0
    assert loaded["audit_dropped"] == 0
    assert loaded["radial_error_p95_m"] <= 0.8
    assert loaded["loop_jitter_p99_ms"] < 5.0
    assert loaded["internal_preemption_p99_ms"] < 20.0
    assert loaded["simulated_e2e_override_ms"] < 150.0
