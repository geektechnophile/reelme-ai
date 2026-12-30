"""Isolated 6-tier priority multiplexer & complete 11-state control arbiter (S4-T1)."""

import gc
import multiprocessing
import os
import time
from dataclasses import dataclass
from multiprocessing.process import BaseProcess
from multiprocessing.synchronize import Event as MpEvent
from pathlib import Path
from typing import Final

from reliability_kit.arbitration.priority import (
    dual_confirmation,
    is_fresh,
    select_highest_priority,
)

from drone_contracts.common import DualTimestamp, ExecutionContext
from drone_contracts.enums import ArbiterMode, CommandSource, CoordinateFrame
from drone_contracts.telemetry import (
    AuditRecord,
    SafetyEvent,
    SafetyProfile,
    TelemetryFrame,
    VelocityCommand,
)
from drone_control_arbiter.audit import TransitionAuditLedger, TransitionDetail
from drone_control_arbiter.ipc import CompanionWatchdog, UdsCommandChannel

PRIORITY_HARDWARE_RC: Final[int] = 0
PRIORITY_FAILSAFE: Final[int] = 1
PRIORITY_OBSTACLE_BRAKE: Final[int] = 2
PRIORITY_MANUAL_APP: Final[int] = 3
PRIORITY_AGENT_CHOREOGRAPHY: Final[int] = 4
PRIORITY_AUTO_FOLLOW: Final[int] = 5

SOURCE_PRIORITY: Final[dict[CommandSource, int]] = {
    CommandSource.HARDWARE_RC: PRIORITY_HARDWARE_RC,
    CommandSource.FAILSAFE: PRIORITY_FAILSAFE,
    CommandSource.OBSTACLE_BRAKE: PRIORITY_OBSTACLE_BRAKE,
    CommandSource.MANUAL_APP: PRIORITY_MANUAL_APP,
    CommandSource.AGENT_CHOREOGRAPHY: PRIORITY_AGENT_CHOREOGRAPHY,
    CommandSource.AUTO_FOLLOW: PRIORITY_AUTO_FOLLOW,
    CommandSource.SKILL_RUNNER: PRIORITY_AGENT_CHOREOGRAPHY,
}

_AIRBORNE_MODES: Final[frozenset[ArbiterMode]] = frozenset(
    {
        ArbiterMode.AUTO_FOLLOW,
        ArbiterMode.AGENT_CHOREOGRAPHY,
        ArbiterMode.MANUAL,
        ArbiterMode.OBSTACLE_AVOID,
        ArbiterMode.VIO_LOCAL_NAV,
        ArbiterMode.HOVER,
        ArbiterMode.RTH,
        ArbiterMode.EMERGENCY_LAND,
    }
)


@dataclass(frozen=True)
class ArbiterConfig:
    """Explicit arbiter parameters loaded from signed config (zero hardcoded limits)."""

    obstacle_resume_hysteresis_ms: int
    obstacle_hover_timeout_ms: int
    min_vio_confidence: float
    audit_queue_capacity: int
    companion_watchdog_timeout_ms: int
    loop_hz: int
    allow_manual_creep_override: bool
    cpu_affinity: tuple[int, ...] | None = None
    manage_gc: bool = True


@dataclass(frozen=True)
class SelfTestReport:
    config_signature_valid: bool
    fc_link_healthy: bool
    frame_check_ok: bool

    @property
    def passed(self) -> bool:
        return self.config_signature_valid and self.fc_link_healthy and self.frame_check_ok


@dataclass(frozen=True)
class ArbiterInput:
    """Snapshot evaluated atomically inside a single arbiter control tick."""

    now_monotonic_ns: int
    now_timestamp: DualTimestamp
    context: ExecutionContext
    policy: SafetyProfile
    policy_hash: str
    telemetry: TelemetryFrame
    safety_events: tuple[SafetyEvent, ...] = ()
    rc_override_active: bool = False
    rc_kill_switch_engaged: bool = False
    estop_confirm_token_a: str | None = None
    estop_confirm_token_b: str | None = None
    obstacle_clearance_m: float | None = None
    pic_override_hold: bool = False
    manual_heartbeat_monotonic_ns: int | None = None
    agent_heartbeat_monotonic_ns: int | None = None
    commands: tuple[VelocityCommand, ...] = ()
    request_idle: bool = False
    request_rth: bool = False
    request_hover: bool = False


@dataclass(frozen=True)
class ArbiterOutput:
    active_mode: ArbiterMode
    selected_command: VelocityCommand | None
    selected_source: CommandSource | None
    priority: int | None
    preemption_latency_ms: float
    gc_paused: bool
    motor_cut_commanded: bool
    nfz_aware_rth_requested: bool
    transitioned: bool
    audit_record: AuditRecord | None


def _zero_velocity(
    ts: DualTimestamp, frame: CoordinateFrame, source: CommandSource, priority: int, ttl_ms: int
) -> VelocityCommand:
    return VelocityCommand(
        timestamp=ts,
        seq_num=0,
        source=source,
        priority=priority,
        frame_id=frame,
        vx_mps=0.0,
        vy_mps=0.0,
        vz_mps=0.0,
        yaw_rate_dps=0.0,
        ttl_ms=ttl_ms,
    )


def _dual_estop_confirmed(token_a: str | None, token_b: str | None) -> bool:
    """Two distinct operator tokens; the rule itself lives in the kit (component C05)."""
    return dual_confirmation(token_a, token_b)


class ControlArbiter:
    """Deterministic 6-tier priority multiplexer & 11-state control machine."""

    def __init__(self, config: ArbiterConfig) -> None:
        self._cfg = config
        self._mode = ArbiterMode.BOOT
        self._previous_mode = ArbiterMode.IDLE
        self._ledger = TransitionAuditLedger(config.audit_queue_capacity)
        self._companion_watchdog = CompanionWatchdog(config.companion_watchdog_timeout_ms)
        self._gc_paused = False
        self._obstacle_entered_ns: int | None = None
        self._obstacle_clear_since_ns: int | None = None
        self._hover_loss_entered_ns: int | None = None
        self._last_mode_source = CommandSource.FAILSAFE
        self._estop_latched = False

    @property
    def mode(self) -> ArbiterMode:
        return self._mode

    @property
    def gc_paused(self) -> bool:
        return self._gc_paused

    @property
    def estop_latched(self) -> bool:
        return self._estop_latched

    @property
    def ledger(self) -> TransitionAuditLedger:
        return self._ledger

    @property
    def companion_watchdog(self) -> CompanionWatchdog:
        return self._companion_watchdog

    def _sync_gc_state(self) -> None:
        if not self._cfg.manage_gc:
            return
        should_pause = self._mode in _AIRBORNE_MODES
        if should_pause and not self._gc_paused:
            gc.disable()
            self._gc_paused = True
        elif not should_pause and self._gc_paused:
            gc.enable()
            gc.collect()
            self._gc_paused = False

    def _transition(
        self,
        new_mode: ArbiterMode,
        *,
        source: CommandSource,
        reason: str,
        inp: ArbiterInput,
        tick_start_ns: int,
    ) -> AuditRecord | None:
        if new_mode == self._mode:
            return None
        old_mode = self._mode
        self._mode = new_mode
        self._last_mode_source = source
        # Measure preemption latency before post-disarm GC housekeeping
        latency_ms = max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0)
        self._sync_gc_state()
        return self._ledger.record(
            timestamp=inp.now_timestamp,
            context=inp.context,
            detail=TransitionDetail(
                from_mode=old_mode,
                to_mode=new_mode,
                trigger_reason=reason,
                source=source,
                preemption_latency_ms=latency_ms,
                policy_hash=inp.policy_hash,
                command_id=inp.context.command_id,
            ),
        )

    def run_self_test(
        self,
        report: SelfTestReport,
        *,
        timestamp: DualTimestamp,
        context: ExecutionContext,
        policy_hash: str,
    ) -> bool:
        """Gate BOOT -> IDLE. Fails closed in BOOT on any failed self-test check."""
        if self._mode != ArbiterMode.BOOT or self._estop_latched:
            return False
        if not report.passed:
            return False
        tick_start = time.monotonic_ns()
        self._mode = ArbiterMode.IDLE
        self._sync_gc_state()
        latency_ms = max(0.0, (time.monotonic_ns() - tick_start) / 1_000_000.0)
        self._ledger.record(
            timestamp=timestamp,
            context=context,
            detail=TransitionDetail(
                from_mode=ArbiterMode.BOOT,
                to_mode=ArbiterMode.IDLE,
                trigger_reason="boot_self_test_passed",
                source=CommandSource.FAILSAFE,
                preemption_latency_ms=latency_ms,
                policy_hash=policy_hash,
                command_id=context.command_id,
            ),
        )
        return True

    def reset_estop(
        self,
        *,
        ground_safe: bool,
        manual_reset_confirmed: bool,
        preflight_gate_passed: bool,
        timestamp: DualTimestamp,
        context: ExecutionContext,
        policy_hash: str,
    ) -> bool:
        """Release terminal latched ESTOP only after ground-safe + manual reset + pre-flight gate."""
        if self._mode != ArbiterMode.ESTOP:
            return False
        if not (ground_safe and manual_reset_confirmed and preflight_gate_passed):
            return False
        tick_start = time.monotonic_ns()
        self._estop_latched = False
        self._mode = ArbiterMode.BOOT
        self._obstacle_entered_ns = None
        self._obstacle_clear_since_ns = None
        self._hover_loss_entered_ns = None
        self._sync_gc_state()
        latency_ms = max(0.0, (time.monotonic_ns() - tick_start) / 1_000_000.0)
        self._ledger.record(
            timestamp=timestamp,
            context=context,
            detail=TransitionDetail(
                from_mode=ArbiterMode.ESTOP,
                to_mode=ArbiterMode.BOOT,
                trigger_reason="estop_manual_reset_to_boot",
                source=CommandSource.MANUAL_APP,
                preemption_latency_ms=latency_ms,
                policy_hash=policy_hash,
                command_id=context.command_id,
            ),
        )
        return True

    def _pick_highest_priority_cmd(self, inp: ArbiterInput) -> VelocityCommand | None:
        """Admit fresh commands only, then pick by tier / priority / newest seq.

        The selection rule lives in ``reliability_kit.arbitration.priority`` (component C05).
        The final source-name tie-break is load-bearing: ``SKILL_RUNNER`` and
        ``AGENT_CHOREOGRAPHY`` share tier 4, so without it two commands that also match on
        priority and seq_num would be resolved by *input order*.
        """
        fresh = [
            cmd
            for cmd in inp.commands
            if is_fresh(
                now_monotonic_ns=inp.now_monotonic_ns,
                command_monotonic_ns=cmd.timestamp.monotonic_ns,
                ttl_ms=cmd.ttl_ms,
                same_frame=cmd.frame_id == inp.telemetry.frame_id,
            )
        ]
        return select_highest_priority(
            fresh,
            tier_of=lambda c: SOURCE_PRIORITY[c.source],
            priority_of=lambda c: c.priority,
            seq_of=lambda c: c.seq_num,
            tie_break_of=lambda c: c.source.value,
        )

    def step(self, inp: ArbiterInput) -> ArbiterOutput:
        tick_start_ns = time.monotonic_ns()
        frame = inp.telemetry.frame_id
        ttl = inp.policy.command_ttl_ms

        # Priority 0: Hardware RC kill switch -> immediate terminal ESTOP latch
        if inp.rc_kill_switch_engaged:
            self._estop_latched = True
            rec = self._transition(
                ArbiterMode.ESTOP,
                source=CommandSource.HARDWARE_RC,
                reason="hardware_rc_kill_switch",
                inp=inp,
                tick_start_ns=tick_start_ns,
            )
            return ArbiterOutput(
                active_mode=self._mode,
                selected_command=None,
                selected_source=CommandSource.HARDWARE_RC,
                priority=PRIORITY_HARDWARE_RC,
                preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                gc_paused=self._gc_paused,
                motor_cut_commanded=True,
                nfz_aware_rth_requested=False,
                transitioned=rec is not None,
                audit_record=rec,
            )

        # Terminal ESTOP stays latched regardless of incoming commands
        if self._estop_latched or self._mode == ArbiterMode.ESTOP:
            return ArbiterOutput(
                active_mode=ArbiterMode.ESTOP,
                selected_command=None,
                selected_source=CommandSource.FAILSAFE,
                priority=PRIORITY_FAILSAFE,
                preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                gc_paused=self._gc_paused,
                motor_cut_commanded=True,
                nfz_aware_rth_requested=False,
                transitioned=False,
                audit_record=None,
            )

        # Priority 1: Dual-confirmed software ESTOP interlock (single token never cuts motors!)
        if _dual_estop_confirmed(inp.estop_confirm_token_a, inp.estop_confirm_token_b):
            self._estop_latched = True
            rec = self._transition(
                ArbiterMode.ESTOP,
                source=CommandSource.FAILSAFE,
                reason="dual_confirmed_estop",
                inp=inp,
                tick_start_ns=tick_start_ns,
            )
            return ArbiterOutput(
                active_mode=self._mode,
                selected_command=None,
                selected_source=CommandSource.FAILSAFE,
                priority=PRIORITY_FAILSAFE,
                preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                gc_paused=self._gc_paused,
                motor_cut_commanded=True,
                nfz_aware_rth_requested=False,
                transitioned=rec is not None,
                audit_record=rec,
            )

        # BOOT stays fail-closed until run_self_test() succeeds
        if self._mode == ArbiterMode.BOOT:
            return ArbiterOutput(
                active_mode=ArbiterMode.BOOT,
                selected_command=None,
                selected_source=None,
                priority=None,
                preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                gc_paused=self._gc_paused,
                motor_cut_commanded=False,
                nfz_aware_rth_requested=False,
                transitioned=False,
                audit_record=None,
            )

        # Priority 0: Hardware RC physical stick override -> yield immediately & mirror state
        if inp.rc_override_active:
            rec = self._transition(
                ArbiterMode.MANUAL,
                source=CommandSource.HARDWARE_RC,
                reason="hardware_rc_override",
                inp=inp,
                tick_start_ns=tick_start_ns,
            )
            return ArbiterOutput(
                active_mode=self._mode,
                selected_command=None,
                selected_source=CommandSource.HARDWARE_RC,
                priority=PRIORITY_HARDWARE_RC,
                preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                gc_paused=self._gc_paused,
                motor_cut_commanded=False,
                nfz_aware_rth_requested=False,
                transitioned=rec is not None,
                audit_record=rec,
            )

        # Priority 1: Active safety failsafes (descent/attitude -> EMERGENCY_LAND, energy -> RTH, GPS/VIO)
        for ev in inp.safety_events:
            if ev.recommended_mode == ArbiterMode.EMERGENCY_LAND:
                rec = self._transition(
                    ArbiterMode.EMERGENCY_LAND,
                    source=CommandSource.FAILSAFE,
                    reason=ev.code,
                    inp=inp,
                    tick_start_ns=tick_start_ns,
                )
                return ArbiterOutput(
                    active_mode=self._mode,
                    selected_command=VelocityCommand(
                        timestamp=inp.now_timestamp,
                        seq_num=0,
                        source=CommandSource.FAILSAFE,
                        priority=PRIORITY_FAILSAFE,
                        frame_id=CoordinateFrame.WORLD_NED,
                        vx_mps=0.0,
                        vy_mps=0.0,
                        vz_mps=min(1.5, inp.policy.max_descent_rate_mps),
                        yaw_rate_dps=0.0,
                        ttl_ms=ttl,
                    ),
                    selected_source=CommandSource.FAILSAFE,
                    priority=PRIORITY_FAILSAFE,
                    preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                    gc_paused=self._gc_paused,
                    motor_cut_commanded=False,
                    nfz_aware_rth_requested=False,
                    transitioned=rec is not None,
                    audit_record=rec,
                )
            if ev.recommended_mode == ArbiterMode.RTH and ev.code == "CRITICAL_BATTERY_RTH":
                rec = self._transition(
                    ArbiterMode.RTH,
                    source=CommandSource.FAILSAFE,
                    reason=ev.code,
                    inp=inp,
                    tick_start_ns=tick_start_ns,
                )
                return ArbiterOutput(
                    active_mode=self._mode,
                    selected_command=_zero_velocity(
                        inp.now_timestamp, frame, CommandSource.FAILSAFE, PRIORITY_FAILSAFE, ttl
                    ),
                    selected_source=CommandSource.FAILSAFE,
                    priority=PRIORITY_FAILSAFE,
                    preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                    gc_paused=self._gc_paused,
                    motor_cut_commanded=False,
                    nfz_aware_rth_requested=True,
                    transitioned=rec is not None,
                    audit_record=rec,
                )

        # GPS degradation -> VIO_LOCAL_NAV if VIO healthy, else EMERGENCY_LAND
        gps_degraded = any(ev.code == "GPS_DEGRADED" for ev in inp.safety_events) or (
            inp.telemetry.gps_fix_type < inp.policy.min_gps_fix
        )
        if gps_degraded and self._mode not in (ArbiterMode.IDLE, ArbiterMode.EMERGENCY_LAND, ArbiterMode.RTH):
            vio_ok = (
                inp.telemetry.vio_confidence is not None
                and inp.telemetry.vio_confidence >= self._cfg.min_vio_confidence
            )
            if vio_ok:
                rec = self._transition(
                    ArbiterMode.VIO_LOCAL_NAV,
                    source=CommandSource.FAILSAFE,
                    reason="gps_degraded_vio_healthy",
                    inp=inp,
                    tick_start_ns=tick_start_ns,
                )
                best_cmd = self._pick_highest_priority_cmd(inp) or _zero_velocity(
                    inp.now_timestamp, frame, CommandSource.FAILSAFE, PRIORITY_FAILSAFE, ttl
                )
                return ArbiterOutput(
                    active_mode=self._mode,
                    selected_command=best_cmd,
                    selected_source=best_cmd.source,
                    priority=SOURCE_PRIORITY[best_cmd.source],
                    preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                    gc_paused=self._gc_paused,
                    motor_cut_commanded=False,
                    nfz_aware_rth_requested=False,
                    transitioned=rec is not None,
                    audit_record=rec,
                )
            rec = self._transition(
                ArbiterMode.EMERGENCY_LAND,
                source=CommandSource.FAILSAFE,
                reason="gps_and_vio_lost",
                inp=inp,
                tick_start_ns=tick_start_ns,
            )
            return ArbiterOutput(
                active_mode=self._mode,
                selected_command=VelocityCommand(
                    timestamp=inp.now_timestamp,
                    seq_num=0,
                    source=CommandSource.FAILSAFE,
                    priority=PRIORITY_FAILSAFE,
                    frame_id=CoordinateFrame.WORLD_NED,
                    vx_mps=0.0,
                    vy_mps=0.0,
                    vz_mps=min(1.5, inp.policy.max_descent_rate_mps),
                    yaw_rate_dps=0.0,
                    ttl_ms=ttl,
                ),
                selected_source=CommandSource.FAILSAFE,
                priority=PRIORITY_FAILSAFE,
                preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                gc_paused=self._gc_paused,
                motor_cut_commanded=False,
                nfz_aware_rth_requested=False,
                transitioned=rec is not None,
                audit_record=rec,
            )

        # Priority 2: OBSTACLE_BRAKE (clearance < policy.hard_stop_clearance_m)
        in_brake_zone = (
            inp.obstacle_clearance_m is not None
            and inp.obstacle_clearance_m < inp.policy.hard_stop_clearance_m
        )
        manual_creep_allowed = (
            self._mode == ArbiterMode.MANUAL
            and self._cfg.allow_manual_creep_override
            and inp.pic_override_hold
        )
        if in_brake_zone and not manual_creep_allowed:
            self._obstacle_clear_since_ns = None
            if self._mode != ArbiterMode.OBSTACLE_AVOID:
                self._previous_mode = self._mode
                self._obstacle_entered_ns = inp.now_monotonic_ns
                rec = self._transition(
                    ArbiterMode.OBSTACLE_AVOID,
                    source=CommandSource.OBSTACLE_BRAKE,
                    reason="hard_stop_clearance_breach",
                    inp=inp,
                    tick_start_ns=tick_start_ns,
                )
            else:
                rec = None
                entered = self._obstacle_entered_ns or inp.now_monotonic_ns
                if (inp.now_monotonic_ns - entered) >= self._cfg.obstacle_hover_timeout_ms * 1_000_000:
                    rec = self._transition(
                        ArbiterMode.HOVER,
                        source=CommandSource.OBSTACLE_BRAKE,
                        reason="obstacle_avoid_hover_timeout",
                        inp=inp,
                        tick_start_ns=tick_start_ns,
                    )
            return ArbiterOutput(
                active_mode=self._mode,
                selected_command=_zero_velocity(
                    inp.now_timestamp, frame, CommandSource.OBSTACLE_BRAKE, PRIORITY_OBSTACLE_BRAKE, ttl
                ),
                selected_source=CommandSource.OBSTACLE_BRAKE,
                priority=PRIORITY_OBSTACLE_BRAKE,
                preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                gc_paused=self._gc_paused,
                motor_cut_commanded=False,
                nfz_aware_rth_requested=False,
                transitioned=rec is not None,
                audit_record=rec,
            )

        if self._mode == ArbiterMode.OBSTACLE_AVOID and not in_brake_zone:
            if self._obstacle_clear_since_ns is None:
                self._obstacle_clear_since_ns = inp.now_monotonic_ns
            clear_ms = (inp.now_monotonic_ns - self._obstacle_clear_since_ns) / 1_000_000.0
            if clear_ms >= self._cfg.obstacle_resume_hysteresis_ms:
                rec = self._transition(
                    self._previous_mode,
                    source=CommandSource.OBSTACLE_BRAKE,
                    reason="obstacle_cleared_resume",
                    inp=inp,
                    tick_start_ns=tick_start_ns,
                )
                self._obstacle_entered_ns = None
                self._obstacle_clear_since_ns = None
                return ArbiterOutput(
                    active_mode=self._mode,
                    selected_command=self._pick_highest_priority_cmd(inp),
                    selected_source=CommandSource.OBSTACLE_BRAKE,
                    priority=PRIORITY_OBSTACLE_BRAKE,
                    preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                    gc_paused=self._gc_paused,
                    motor_cut_commanded=False,
                    nfz_aware_rth_requested=False,
                    transitioned=rec is not None,
                    audit_record=rec,
                )
            return ArbiterOutput(
                active_mode=self._mode,
                selected_command=_zero_velocity(
                    inp.now_timestamp, frame, CommandSource.OBSTACLE_BRAKE, PRIORITY_OBSTACLE_BRAKE, ttl
                ),
                selected_source=CommandSource.OBSTACLE_BRAKE,
                priority=PRIORITY_OBSTACLE_BRAKE,
                preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                gc_paused=self._gc_paused,
                motor_cut_commanded=False,
                nfz_aware_rth_requested=False,
                transitioned=False,
                audit_record=None,
            )

        # Monotonic MANUAL/AGENT heartbeat loss -> HOVER -> link_loss_hover_wait_s -> NFZ-aware RTH
        timeout_ns = inp.policy.manual_heartbeat_timeout_ms * 1_000_000
        manual_lost = (
            self._mode == ArbiterMode.MANUAL
            and inp.manual_heartbeat_monotonic_ns is not None
            and (inp.now_monotonic_ns - inp.manual_heartbeat_monotonic_ns) > timeout_ns
        )
        agent_lost = (
            self._mode == ArbiterMode.AGENT_CHOREOGRAPHY
            and inp.agent_heartbeat_monotonic_ns is not None
            and (inp.now_monotonic_ns - inp.agent_heartbeat_monotonic_ns) > timeout_ns
        )
        if manual_lost or agent_lost:
            self._hover_loss_entered_ns = inp.now_monotonic_ns
            rec = self._transition(
                ArbiterMode.HOVER,
                source=CommandSource.FAILSAFE,
                reason="manual_heartbeat_loss" if manual_lost else "agent_heartbeat_loss",
                inp=inp,
                tick_start_ns=tick_start_ns,
            )
            return ArbiterOutput(
                active_mode=self._mode,
                selected_command=_zero_velocity(
                    inp.now_timestamp, frame, CommandSource.FAILSAFE, PRIORITY_FAILSAFE, ttl
                ),
                selected_source=CommandSource.FAILSAFE,
                priority=PRIORITY_FAILSAFE,
                preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                gc_paused=self._gc_paused,
                motor_cut_commanded=False,
                nfz_aware_rth_requested=False,
                transitioned=rec is not None,
                audit_record=rec,
            )

        if self._mode == ArbiterMode.HOVER and self._hover_loss_entered_ns is not None:
            wait_ns = int(inp.policy.link_loss_hover_wait_s * 1_000_000_000)
            if (inp.now_monotonic_ns - self._hover_loss_entered_ns) >= wait_ns:
                self._hover_loss_entered_ns = None
                rec = self._transition(
                    ArbiterMode.RTH,
                    source=CommandSource.FAILSAFE,
                    reason="link_loss_hover_expired_rth",
                    inp=inp,
                    tick_start_ns=tick_start_ns,
                )
                return ArbiterOutput(
                    active_mode=self._mode,
                    selected_command=_zero_velocity(
                        inp.now_timestamp, frame, CommandSource.FAILSAFE, PRIORITY_FAILSAFE, ttl
                    ),
                    selected_source=CommandSource.FAILSAFE,
                    priority=PRIORITY_FAILSAFE,
                    preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                    gc_paused=self._gc_paused,
                    motor_cut_commanded=False,
                    nfz_aware_rth_requested=True,
                    transitioned=rec is not None,
                    audit_record=rec,
                )

        # Explicit operator requests (IDLE / RTH / HOVER)
        if inp.request_rth:
            rec = self._transition(
                ArbiterMode.RTH,
                source=CommandSource.MANUAL_APP,
                reason="operator_rth_request",
                inp=inp,
                tick_start_ns=tick_start_ns,
            )
            return ArbiterOutput(
                active_mode=self._mode,
                selected_command=_zero_velocity(
                    inp.now_timestamp, frame, CommandSource.MANUAL_APP, PRIORITY_MANUAL_APP, ttl
                ),
                selected_source=CommandSource.MANUAL_APP,
                priority=PRIORITY_MANUAL_APP,
                preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                gc_paused=self._gc_paused,
                motor_cut_commanded=False,
                nfz_aware_rth_requested=True,
                transitioned=rec is not None,
                audit_record=rec,
            )

        if inp.request_hover:
            rec = self._transition(
                ArbiterMode.HOVER,
                source=CommandSource.MANUAL_APP,
                reason="operator_hover_request",
                inp=inp,
                tick_start_ns=tick_start_ns,
            )
            return ArbiterOutput(
                active_mode=self._mode,
                selected_command=_zero_velocity(
                    inp.now_timestamp, frame, CommandSource.MANUAL_APP, PRIORITY_MANUAL_APP, ttl
                ),
                selected_source=CommandSource.MANUAL_APP,
                priority=PRIORITY_MANUAL_APP,
                preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                gc_paused=self._gc_paused,
                motor_cut_commanded=False,
                nfz_aware_rth_requested=False,
                transitioned=rec is not None,
                audit_record=rec,
            )

        if inp.request_idle:
            self._hover_loss_entered_ns = None
            rec = self._transition(
                ArbiterMode.IDLE,
                source=CommandSource.MANUAL_APP,
                reason="operator_idle_request",
                inp=inp,
                tick_start_ns=tick_start_ns,
            )
            return ArbiterOutput(
                active_mode=self._mode,
                selected_command=None,
                selected_source=None,
                priority=None,
                preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                gc_paused=self._gc_paused,
                motor_cut_commanded=False,
                nfz_aware_rth_requested=False,
                transitioned=rec is not None,
                audit_record=rec,
            )

        # Priorities 3 / 4 / 5: MANUAL_APP > AGENT_CHOREOGRAPHY > AUTO_FOLLOW
        best = self._pick_highest_priority_cmd(inp)
        if best is None:
            return ArbiterOutput(
                active_mode=self._mode,
                selected_command=None,
                selected_source=None,
                priority=None,
                preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
                gc_paused=self._gc_paused,
                motor_cut_commanded=False,
                nfz_aware_rth_requested=False,
                transitioned=False,
                audit_record=None,
            )

        mode_map = {
            CommandSource.MANUAL_APP: ArbiterMode.MANUAL,
            CommandSource.AGENT_CHOREOGRAPHY: ArbiterMode.AGENT_CHOREOGRAPHY,
            CommandSource.SKILL_RUNNER: ArbiterMode.AGENT_CHOREOGRAPHY,
            CommandSource.AUTO_FOLLOW: ArbiterMode.AUTO_FOLLOW,
        }
        target_mode = mode_map.get(best.source, self._mode)
        if target_mode == ArbiterMode.MANUAL:
            self._hover_loss_entered_ns = None
        rec = self._transition(
            target_mode,
            source=best.source,
            reason=f"command_selected_{best.source.value.lower()}",
            inp=inp,
            tick_start_ns=tick_start_ns,
        )
        return ArbiterOutput(
            active_mode=self._mode,
            selected_command=best,
            selected_source=best.source,
            priority=SOURCE_PRIORITY[best.source],
            preemption_latency_ms=max(0.0, (time.monotonic_ns() - tick_start_ns) / 1_000_000.0),
            gc_paused=self._gc_paused,
            motor_cut_commanded=False,
            nfz_aware_rth_requested=target_mode == ArbiterMode.RTH,
            transitioned=rec is not None,
            audit_record=rec,
        )


def _apply_cpu_affinity(cpus: tuple[int, ...] | None) -> bool:
    if not cpus:
        return False
    if hasattr(os, "sched_setaffinity"):
        try:
            os.sched_setaffinity(0, set(cpus))
            return True
        except OSError:
            return False
    return False


def _arbiter_worker_main(socket_path: str, ready_event: MpEvent, stop_event: MpEvent, cpus: tuple[int, ...] | None) -> None:
    _apply_cpu_affinity(cpus)
    chan = UdsCommandChannel(Path(socket_path), bind=True)
    ready_event.set()
    try:
        while not stop_event.is_set():
            msg = chan.recv_nowait()
            if msg is not None and msg.get("kind") == "ping":
                reply_path = Path(str(msg["reply_to"]))
                reply = UdsCommandChannel(reply_path, bind=False)
                reply.send({"kind": "pong", "pid": os.getpid(), "recv_ns": time.monotonic_ns()})
                reply.close()
            else:
                time.sleep(0.0005)
    finally:
        chan.close()


class ArbiterProcessRunner:
    """Spawns ControlArbiter worker in a dedicated OS process (CPU-pinned, UDS IPC)."""

    def __init__(self, socket_path: Path, cpu_affinity: tuple[int, ...] | None = None) -> None:
        self._socket_path = socket_path
        self._cpu_affinity = cpu_affinity
        ctx = multiprocessing.get_context("spawn")
        self._ready = ctx.Event()
        self._stop = ctx.Event()
        self._proc: BaseProcess = ctx.Process(
            target=_arbiter_worker_main,
            args=(str(socket_path), self._ready, self._stop, cpu_affinity),
            daemon=True,
        )

    @property
    def pid(self) -> int | None:
        return self._proc.pid

    def start(self, timeout_s: float = 5.0) -> None:
        self._proc.start()
        if not self._ready.wait(timeout=timeout_s):
            self.stop()
            raise RuntimeError("Isolated ControlArbiter process failed to bind UDS socket")

    def stop(self, timeout_s: float = 3.0) -> None:
        self._stop.set()
        if self._proc.is_alive():
            self._proc.join(timeout=timeout_s)
        if self._proc.is_alive():
            self._proc.terminate()
            self._proc.join(timeout=1.0)
