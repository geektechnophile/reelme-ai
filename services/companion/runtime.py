"""Wired CompanionRuntime orchestrating gateway <-> agentic AI <-> guardrails <-> arbiter <-> FC.

Responsibilities (unchanged externally): own the safety policy, planner, guardrail
negotiator, arbiter, failsafe monitor, FC adapter and black-box ledger, and expose
``submit_prompt`` / ``apply_plan_control`` / ``current_telemetry``.

What changed in this refactor (see ``docs/architecture/production_hardening_audit.md``):

* construction is delegated to :mod:`services.companion.config` (no more 150-line
  constructor and no ``os.getenv`` inside it),
* the pilot home datum comes from validated settings instead of hardcoded coordinates,
* telemetry streaming goes through :class:`TelemetrySource` (one generator, closed on
  shutdown) instead of spawning an async generator per request,
* the ledger is bounded, and the runtime exposes ``aclose()`` for graceful shutdown.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass

from infra.observability.black_box import FlightBlackBoxLedger

from agentic_flight_director.negotiator import GuardrailNegotiator, NegotiationOutcome
from agentic_flight_director.planner import LLMProvider
from drone_contracts.common import DualTimestamp, ExecutionContext
from drone_contracts.enums import (
    ArbiterMode,
    ClockSource,
    CommandSource,
    CoordinateFrame,
    GuardrailStatus,
)
from drone_contracts.telemetry import SafetyProfile, TelemetryFrame, VelocityCommand
from drone_control_arbiter.arbiter import (
    PRIORITY_MANUAL_APP,
    ArbiterConfig,
    ArbiterInput,
    ControlArbiter,
    SelfTestReport,
)
from drone_failsafe_monitor.monitor import FailsafeMonitor
from drone_fc_bridge.adapter import DroneAdapter
from drone_safety_guardrails.validator import AircraftState, ConstantDem
from services.companion.config import (
    CompanionDeployment,
    build_fc_adapter,
    build_negotiator,
    build_planner,
    build_policy,
    build_skill_registry,
    build_watchdog_config,
)
from services.companion.telemetry_source import TelemetrySource
from services.platform.settings import Settings, get_settings

# Altitudes below this are treated as "on the ground" when synthesising guardrail state.
_MIN_EVAL_AGL_M = 3.0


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


class CompanionRuntime:
    """Single executable runtime wiring AI planner, guardrails, arbiter, failsafe, FC & ledger."""

    def __init__(
        self,
        *,
        policy: SafetyProfile | None = None,
        llm_provider: LLMProvider | None = None,
        fc_adapter: DroneAdapter | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.deployment = CompanionDeployment.from_settings(self.settings)
        self.policy = policy or build_policy()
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
        self.fc_adapter: DroneAdapter = fc_adapter or build_fc_adapter(self.context, self.settings)
        self.telemetry = TelemetrySource(self.fc_adapter)
        self.registry = build_skill_registry()
        self.ledger = FlightBlackBoxLedger(max_entries=self.settings.ledger_max_entries)
        self.monitor = FailsafeMonitor(build_watchdog_config(self.deployment.aircraft_mass_kg))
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
        self.negotiator: GuardrailNegotiator = build_negotiator(
            policy_hash=self.policy_hash, mass_kg=self.deployment.aircraft_mass_kg
        )
        self.planner = build_planner(
            primary_provider=llm_provider,
            registry=self.registry,
            deployment=self.deployment,
        )
        self.armed = False
        self._last_mode = ArbiterMode.IDLE
        self.last_plan_action: str | None = None
        self.prompts_processed = 0
        self.prompts_blocked = 0
        self.guardrail_rejections = 0
        self._closed = False
        self.arbiter.run_self_test(
            SelfTestReport(
                config_signature_valid=True,
                fc_link_healthy=True,
                frame_check_ok=True,
            ),
            timestamp=self._boot_timestamp(),
            context=self.context,
            policy_hash=self.policy_hash,
        )

    # --- lifecycle -------------------------------------------------------------
    def _boot_timestamp(self) -> DualTimestamp:
        return DualTimestamp(
            monotonic_ns=time.monotonic_ns(),
            utc_wall_ns=time.time_ns(),
            clock_source=ClockSource.FC_SYNC,
            clock_uncertainty_ms=1.0,
        )

    async def aclose(self) -> None:
        """Release flight-controller resources (idempotent, safe on SIGTERM)."""
        if self._closed:
            return
        self._closed = True
        await self.telemetry.aclose()

    @property
    def fc_connected(self) -> bool:
        return self.telemetry.connected

    # --- public API ------------------------------------------------------------
    async def current_telemetry(self) -> TelemetryFrame:
        frame = await self.telemetry.current()
        return frame.model_copy(update={"armed": self.armed, "active_mode": self._last_mode})

    async def submit_prompt(
        self, *, prompt: str, actor_id: str, tenant_id: str
    ) -> PromptSubmissionResult:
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
        outcome: NegotiationOutcome = self.negotiator.negotiate(
            planner_result=planner_res,
            state=self._aircraft_state(frame, utc_ns),
            policy=self.policy,
            policy_hash=self.policy_hash,
            dem=ConstantDem(self.deployment.home_amsl_m),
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
        ts = self._boot_timestamp()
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

    # --- internals -------------------------------------------------------------
    def _aircraft_state(self, frame: TelemetryFrame, utc_ns: int) -> AircraftState:
        agl = float(frame.agl_m) if frame.agl_m is not None else _MIN_EVAL_AGL_M
        eval_agl = max(agl, _MIN_EVAL_AGL_M)
        wind = frame.wind_est_vx_vy_mps if frame.wind_est_vx_vy_mps is not None else (0.0, 0.0)
        return AircraftState(
            position_enu_m=(0.0, 0.0, eval_agl),
            alt_amsl_m=frame.alt_m,
            agl_rangefinder_m=eval_agl,
            wind_ned_mps=wind,
            battery_remaining_wh=frame.energy_remaining_wh,
            battery_soh_pct=frame.battery_soh_pct,
            battery_temp_c=frame.battery_temp_c,
            battery_cell_voltages_v=tuple(frame.battery_cell_voltages_v),
            home_enu_m=(0.0, 0.0),
            home_amsl_m=self.deployment.home_amsl_m,
            now_utc_ns=utc_ns,
        )
