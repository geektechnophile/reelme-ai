"""Wired CompanionRuntime orchestrating gateway <-> agentic AI <-> guardrails <-> arbiter <-> FC (P0-P3)."""

from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass

from infra.observability.black_box import FlightBlackBoxLedger

from agentic_flight_director.negotiator import GuardrailNegotiator
from agentic_flight_director.planner import (
    DeterministicTemplateProvider,
    LLMProvider,
    PIIScrubber,
    PromptPlanner,
    TenantBudgetLimiter,
)
from drone_contracts.common import DualTimestamp, ExecutionContext
from drone_contracts.enums import (
    ActivityProfile,
    ArbiterMode,
    ClockSource,
    CommandSource,
    CoordinateFrame,
    GuardrailStatus,
)
from drone_contracts.telemetry import (
    AcousticQuietProfile,
    SafetyProfile,
    TelemetryFrame,
    VelocityCommand,
)
from drone_control_arbiter.arbiter import (
    PRIORITY_MANUAL_APP,
    ArbiterConfig,
    ArbiterInput,
    ControlArbiter,
    SelfTestReport,
)
from drone_failsafe_monitor.energy_model import EnergyModelParams
from drone_failsafe_monitor.monitor import FailsafeMonitor, WatchdogConfig
from drone_fc_bridge.adapter import DroneAdapter
from drone_fc_bridge.adapters.mavsdk import MavlinkSigningConfig
from drone_fc_bridge.adapters.mavsdk_live import MavsdkLiveConfig, MavsdkLiveTransport
from drone_fc_bridge.adapters.mock import MockDroneAdapter
from drone_safety_guardrails.validator import (
    AircraftState,
    ConstantDem,
    GuardrailValidator,
    ValidatorConfig,
)
from flight_skill_library.base import SignedAllowlist, SkillRegistry
from flight_skill_library.cinematic import (
    MVP_CINEMATIC_SKILL_IDS,
    ClimbRevealSkill,
    DollyPullbackSkill,
    FollowBehindSkill,
    HoldPositionSkill,
    OrbitSubjectSkill,
    ReturnToHomeSkill,
)


@dataclass(frozen=True, slots=True)
class PromptSubmissionResult:
    plan_id: str
    decision_status: str
    operator_message: str
    policy_hash: str
    injection_blocked: bool
    provider_name: str
    black_box_seq_id: int
    audit_integrity_ok: bool


def _default_policy() -> SafetyProfile:
    return SafetyProfile(
        profile_id="companion_default",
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


def _energy_params() -> EnergyModelParams:
    return EnergyModelParams(
        mass_kg=1.28,
        hover_power_w=160.0,
        cruise_speed_mps=6.0,
        climb_speed_mps=2.5,
        descent_speed_mps=2.0,
        climb_power_multiplier=1.35,
        descent_power_multiplier=0.85,
        propulsion_efficiency=0.78,
        cold_temp_threshold_c=5.0,
        cold_temp_penalty_per_c=0.015,
        warn_margin_wh=6.0,
    )


def _build_skill_registry() -> SkillRegistry:
    allow = SignedAllowlist.from_names(MVP_CINEMATIC_SKILL_IDS, signature_valid=True)
    reg = SkillRegistry(allow)
    for cls in (
        FollowBehindSkill,
        OrbitSubjectSkill,
        ClimbRevealSkill,
        DollyPullbackSkill,
        HoldPositionSkill,
        ReturnToHomeSkill,
    ):
        reg.register(cls)
    return reg


def _build_fc_adapter(ctx: ExecutionContext) -> DroneAdapter:
    backend = os.getenv("REELME_FC_BACKEND", "mock").strip().lower()
    if backend == "mavsdk":
        key_hex = os.getenv("REELME_MAVLINK_KEY_HEX", "").strip()
        key_bytes = bytes.fromhex(key_hex) if len(key_hex) >= 64 else None
        return MavsdkLiveTransport(
            ctx,
            MavsdkLiveConfig(
                system_address=os.getenv("REELME_MAVSDK_URL", "udpin://0.0.0.0:14540"),
                signing=MavlinkSigningConfig(link_id=1, secret_key=key_bytes, required=key_bytes is not None),
            ),
        )
    return MockDroneAdapter(ctx, base_home_amsl_m=160.0)


class CompanionRuntime:
    """Single executable runtime wiring AI planner, guardrails, arbiter, failsafe, FC & ledger."""

    def __init__(
        self,
        *,
        policy: SafetyProfile | None = None,
        llm_provider: LLMProvider | None = None,
        fc_adapter: DroneAdapter | None = None,
    ) -> None:
        self.policy = policy or _default_policy()
        self.policy_hash = "sha256:" + hashlib.sha256(self.policy.model_dump_json().encode()).hexdigest()
        self.context = ExecutionContext(
            tenant_id="tnt_companion",
            org_id="org_companion",
            user_id="usr_pilot",
            drone_id="drn_01",
            session_id="ses_01",
            mission_id="msn_live",
            command_id="cmd_01",
            correlation_id="cor_01",
        )
        self.fc_adapter: DroneAdapter = fc_adapter or _build_fc_adapter(self.context)
        self._fc_connected = False
        self.registry = _build_skill_registry()
        self.ledger = FlightBlackBoxLedger()
        self.monitor = FailsafeMonitor(
            WatchdogConfig(
                energy_params=_energy_params(),
                safe_rth_alt_agl_m=10.0,
                max_ekf_variance=0.4,
                min_rc_rssi_pct=20.0,
                max_battery_temp_c=60.0,
                debounce_ms=200,
                hysteresis_clear_ms=500,
                min_vio_confidence=0.45,
            )
        )
        self.arbiter = ControlArbiter(
            ArbiterConfig(
                obstacle_resume_hysteresis_ms=400,
                obstacle_hover_timeout_ms=5000,
                min_vio_confidence=0.45,
                audit_queue_capacity=256,
                companion_watchdog_timeout_ms=500,
                loop_hz=20,
                allow_manual_creep_override=False,
                manage_gc=False,
            )
        )
        validator = GuardrailValidator(
            ValidatorConfig(
                expected_policy_hash=self.policy_hash,
                energy_params=_energy_params(),
                aircraft_mass_kg=1.28,
                max_excess_thrust_n=18.0,
                gravity_mps2=9.81,
                reaction_time_s=0.25,
                sensor_lookahead_m=16.0,
                airspace_ceiling_agl_m=120.0,
                safe_rth_alt_agl_m=15.0,
                step_power_multiplier=1.1,
            )
        )
        self.negotiator = GuardrailNegotiator(validator)
        fallback = DeterministicTemplateProvider(provider_name="local_template_fallback", model_version="template-v1")
        self.planner = PromptPlanner(
            primary_provider=llm_provider or fallback,
            fallback_provider=fallback,
            scrubber=PIIScrubber(home_lat_deg=13.6288, home_lon_deg=79.4192),
            registry=self.registry,
            budget_limiter=TenantBudgetLimiter(max_requests_per_min=120, max_tokens_per_min=120_000),
        )
        self.armed = False
        self._last_mode = ArbiterMode.IDLE
        self.last_plan_action: str | None = None
        self.prompts_processed = 0
        self.prompts_blocked = 0
        self.guardrail_rejections = 0
        boot_ts = DualTimestamp(
            monotonic_ns=time.monotonic_ns(),
            utc_wall_ns=time.time_ns(),
            clock_source=ClockSource.FC_SYNC,
            clock_uncertainty_ms=1.0,
        )
        self.arbiter.run_self_test(
            SelfTestReport(
                config_signature_valid=True,
                fc_link_healthy=True,
                frame_check_ok=True,
            ),
            timestamp=boot_ts,
            context=self.context,
            policy_hash=self.policy_hash,
        )

    async def current_telemetry(self) -> TelemetryFrame:
        if not self._fc_connected:
            await self.fc_adapter.connect()
            self._fc_connected = True
        frame = await self.fc_adapter.telemetry_stream().__anext__()
        return frame.model_copy(update={"armed": self.armed, "active_mode": self._last_mode})

    async def submit_prompt(self, *, prompt: str, actor_id: str, tenant_id: str) -> PromptSubmissionResult:
        now_ns = time.monotonic_ns()
        utc_ns = time.time_ns()
        frame = await self.current_telemetry()
        ctx = self.context.model_copy(update={"tenant_id": tenant_id, "user_id": actor_id})

        planner_res = await self.planner.plan(
            prompt=prompt,
            telemetry=frame,
            policy=self.policy,
            policy_hash=self.policy_hash,
            config_version=1,
            context=ctx,
            now_utc_ns=utc_ns,
        )
        agl = float(frame.agl_m) if frame.agl_m is not None else 3.0
        wind = frame.wind_est_vx_vy_mps if frame.wind_est_vx_vy_mps is not None else (0.0, 0.0)
        state = AircraftState(
            position_enu_m=(0.0, 0.0, max(agl, 3.0)),
            alt_amsl_m=frame.alt_m,
            agl_rangefinder_m=max(agl, 3.0),
            wind_ned_mps=wind,
            battery_remaining_wh=frame.energy_remaining_wh,
            battery_soh_pct=frame.battery_soh_pct,
            battery_temp_c=frame.battery_temp_c,
            battery_cell_voltages_v=tuple(frame.battery_cell_voltages_v),
            home_enu_m=(0.0, 0.0),
            home_amsl_m=160.0,
            now_utc_ns=utc_ns,
        )
        outcome = self.negotiator.negotiate(
            planner_result=planner_res,
            state=state,
            policy=self.policy,
            policy_hash=self.policy_hash,
            dem=ConstantDem(160.0),
            context=ctx,
            monotonic_ns=now_ns,
        )
        self.prompts_processed += 1
        if planner_res.injection_blocked:
            self.prompts_blocked += 1
        if outcome.decision.status == GuardrailStatus.REJECT:
            self.guardrail_rejections += 1

        entry = self.ledger.append(
            mission_id=ctx.mission_id,
            correlation_id=ctx.correlation_id,
            stage="AI_PROMPT_NEGOTIATED",
            actor_id=actor_id,
            payload={
                "plan_id": planner_res.plan.plan_id,
                "status": outcome.decision.status.value,
                "injection_blocked": planner_res.injection_blocked,
                "provider": planner_res.provider,
                "prompt_len": len(prompt),
                "policy_hash": self.policy_hash,
            },
        )
        ok, _ = self.ledger.verify_integrity()
        return PromptSubmissionResult(
            plan_id=planner_res.plan.plan_id,
            decision_status=outcome.decision.status.value,
            operator_message=outcome.operator_message,
            policy_hash=self.policy_hash,
            injection_blocked=planner_res.injection_blocked,
            provider_name=planner_res.provider,
            black_box_seq_id=entry.seq_id,
            audit_integrity_ok=ok,
        )

    async def apply_plan_control(self, action: str, actor_id: str) -> ArbiterMode:
        now_ns = time.monotonic_ns()
        ts = DualTimestamp(
            monotonic_ns=now_ns,
            utc_wall_ns=time.time_ns(),
            clock_source=ClockSource.FC_SYNC,
            clock_uncertainty_ms=1.0,
        )
        frame = await self.current_telemetry()
        events = self.monitor.evaluate(frame, self.policy, (0.0, 0.0), now_ns)
        out = self.arbiter.step(
            ArbiterInput(
                now_monotonic_ns=now_ns,
                now_timestamp=ts,
                context=self.context,
                policy=self.policy,
                policy_hash=self.policy_hash,
                telemetry=frame,
                safety_events=tuple(events),
                request_hover=action in ("pause", "stop_recording"),
                request_rth=action == "abort_salvage",
                commands=(
                    VelocityCommand(
                        timestamp=ts,
                        seq_num=1,
                        source=CommandSource.MANUAL_APP,
                        priority=PRIORITY_MANUAL_APP,
                        frame_id=CoordinateFrame.WORLD_NED,
                        vx_mps=0.0,
                        vy_mps=0.0,
                        vz_mps=0.0,
                        yaw_rate_dps=0.0,
                        ttl_ms=250,
                    ),
                )
                if action in ("pause", "resume")
                else (),
            )
        )
        self._last_mode = out.active_mode
        self.last_plan_action = action
        self.ledger.append(
            mission_id=self.context.mission_id,
            correlation_id=self.context.correlation_id,
            stage="PLAN_CONTROL",
            actor_id=actor_id,
            payload={"action": action, "active_mode": out.active_mode.value},
        )
        return out.active_mode
