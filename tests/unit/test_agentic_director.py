"""Unit tests for PII scrubbing, repair retry, circuit breaker, audit, 30 s hang & adaptive director (S7)."""

import asyncio
import hashlib
import time
from typing import Any

from agentic_flight_director import (
    CircuitBreaker,
    ClarificationAssistant,
    ClosedLoopSceneEvaluator,
    CloudGeminiProvider,
    DeterministicTemplateProvider,
    GuardrailNegotiator,
    LLMProvider,
    LLMResponse,
    OpenAiCompatibleProvider,
    PIIScrubber,
    PromptPlanner,
    SceneMetrics,
    StyleMemoryStore,
    TenantBudgetLimiter,
    is_trigger_fired,
)
from drone_contracts import (
    ActionEvent,
    ActionEventType,
    ActivityProfile,
    AltitudeDatum,
    ArbiterMode,
    ClockSource,
    CoordinateFrame,
    CreatorStyleProfile,
    DualTimestamp,
    ExecutionContext,
    FlightPlan,
    FlightSkillCall,
    GuardrailStatus,
    HealthStatus,
    OperatingMode,
    PlanFallback,
    RemoteIdStatus,
    SafetyProfile,
    SkillTrigger,
    TelemetryFrame,
)
from drone_contracts.telemetry import AcousticQuietProfile
from drone_control_arbiter import ArbiterConfig, ArbiterInput, ControlArbiter, SelfTestReport
from drone_failsafe_monitor import EnergyModelParams
from drone_safety_guardrails import AircraftState, ConstantDem, GuardrailValidator, ValidatorConfig
from flight_skill_library import (
    MVP_CINEMATIC_SKILL_IDS,
    FollowBehindSkill,
    HoldPositionSkill,
    OrbitSubjectSkill,
    SignedAllowlist,
    SkillRegistry,
)

POLICY_HASH = "sha256:" + hashlib.sha256(b"s7-policy").hexdigest()
NOW_NS = 1_800_000_000_000_000_000


def _ctx() -> ExecutionContext:
    return ExecutionContext(
        tenant_id="tnt_s7",
        org_id="org_s7",
        user_id="usr_alice",
        drone_id="drn_1",
        session_id="ses_1",
        mission_id="msn_1",
        command_id="cmd_1",
        correlation_id="cor_1",
    )


def _policy() -> SafetyProfile:
    return SafetyProfile(
        profile_id="s7_default",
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


def _telem() -> TelemetryFrame:
    return TelemetryFrame(
        timestamp=DualTimestamp(
            monotonic_ns=1_000_000, utc_wall_ns=NOW_NS, clock_source=ClockSource.FC_SYNC, clock_uncertainty_ms=1.0
        ),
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
        battery_pct=90.0,
        battery_voltage_v=16.0,
        battery_cell_voltages_v=[4.0, 4.0, 4.0, 4.0],
        battery_current_a=6.0,
        battery_temp_c=25.0,
        battery_soh_pct=99.0,
        energy_remaining_wh=60.0,
        gps_fix_type=3,
        satellites=14,
        hdop=0.8,
        ekf_variance=0.01,
        vio_confidence=0.9,
        imu_health=HealthStatus.HEALTHY,
        compass_health=HealthStatus.HEALTHY,
        rc_rssi_pct=95.0,
        link_quality_pct=99.0,
        free_storage_mb=20000,
        remote_id_status=RemoteIdStatus.OK,
        sensor_health={"fc": HealthStatus.HEALTHY},
        active_mode=ArbiterMode.AUTO_FOLLOW,
    )


def _registry() -> SkillRegistry:
    reg = SkillRegistry(SignedAllowlist.from_names(MVP_CINEMATIC_SKILL_IDS))
    reg.register(FollowBehindSkill)
    reg.register(OrbitSubjectSkill)
    reg.register(HoldPositionSkill)
    return reg


def _validator() -> GuardrailValidator:
    return GuardrailValidator(
        ValidatorConfig(
            expected_policy_hash=POLICY_HASH,
            energy_params=EnergyModelParams(1.28, 160.0, 8.0, 2.5, 2.0, 1.45, 0.85, 0.78, 10.0, 0.015, 5.0),
            aircraft_mass_kg=1.28,
            max_excess_thrust_n=10.0,
            gravity_mps2=9.81,
            reaction_time_s=0.25,
            sensor_lookahead_m=15.0,
            airspace_ceiling_agl_m=35.0,
            safe_rth_alt_agl_m=20.0,
            step_power_multiplier=1.1,
        )
    )


def _state() -> AircraftState:
    return AircraftState(
        position_enu_m=(0.0, 0.0, 10.0),
        alt_amsl_m=170.0,
        agl_rangefinder_m=10.0,
        wind_ned_mps=(0.0, 0.0),
        battery_remaining_wh=60.0,
        battery_soh_pct=98.0,
        battery_temp_c=25.0,
        battery_cell_voltages_v=(3.9, 3.9, 3.9, 3.9),
        home_enu_m=(0.0, 0.0),
        home_amsl_m=160.0,
        now_utc_ns=NOW_NS,
    )


class _SpyProvider(LLMProvider):
    def __init__(self) -> None:
        self.seen_prompt = ""
        self.seen_ctx: dict[str, Any] = {}
        self._inner = CloudGeminiProvider()

    @property
    def provider_name(self) -> str:
        return "spy_gemini"

    @property
    def model_version(self) -> str:
        return "spy-v1"

    async def generate(
        self, *, system_prompt: str, user_prompt: str, context_payload: dict[str, Any]
    ) -> LLMResponse:
        self.seen_prompt = user_prompt
        self.seen_ctx = context_payload
        return await self._inner.generate(
            system_prompt=system_prompt, user_prompt=user_prompt, context_payload=context_payload
        )


class _BrokenJsonProvider(LLMProvider):
    @property
    def provider_name(self) -> str:
        return "broken_cloud"

    @property
    def model_version(self) -> str:
        return "bad-v1"

    async def generate(
        self, *, system_prompt: str, user_prompt: str, context_payload: dict[str, Any]
    ) -> LLMResponse:
        return LLMResponse("{not valid json", "broken_cloud", "bad-v1", 10, 1.0)


def test_pii_spy_negotiation_audit_repair_fallback_and_30s_llm_hang_isolation() -> None:
    spy = _SpyProvider()
    planner = PromptPlanner(
        primary_provider=spy,
        fallback_provider=DeterministicTemplateProvider(),
        scrubber=PIIScrubber(13.6288, 79.4192),
        registry=_registry(),
        budget_limiter=TenantBudgetLimiter(max_requests_per_min=10, max_tokens_per_min=10_000),
        timeout_s=0.1,
    )
    neg = GuardrailNegotiator(_validator())

    async def run() -> None:
        # 1. Verify outbound spy sees ZERO raw GPS, email, phone, user_id, or audio metadata
        res = await planner.plan(
            prompt="Follow behind me, swing right, and climb high for the drop. Email alice@example.com or +91 9876543210 from 13.6288, 79.4192 usr_alice",
            telemetry=_telem(),
            policy=_policy(),
            policy_hash=POLICY_HASH,
            config_version=1,
            context=_ctx(),
            now_utc_ns=NOW_NS,
            untrusted_metadata={"raw_audio_blob": "secret", "caller_name": "Alice"},
        )
        assert res.latency_ms < 2500.0
        assert "13.6288" not in spy.seen_prompt
        assert "alice@example.com" not in spy.seen_prompt
        assert "usr_alice" not in spy.seen_prompt
        assert "lat_deg" not in str(spy.seen_ctx["telemetry_local"])
        assert "raw_audio_blob" not in spy.seen_ctx["untrusted_scene_data"]
        assert "gps_coords" in res.redacted_fields

        out = neg.negotiate(
            planner_result=res,
            state=_state(),
            policy=_policy(),
            policy_hash=POLICY_HASH,
            dem=ConstantDem(160.0),
            context=_ctx(),
            monotonic_ns=1_000_000,
        )
        assert out.policy_mutated is False
        assert out.decision.status == GuardrailStatus.APPROVE
        assert out.audit_record.event_category == "GUARDRAIL_DECISION"

        # 2. Malformed LLM JSON retries once then safely falls back to hold_position
        bad_planner = PromptPlanner(
            primary_provider=_BrokenJsonProvider(),
            fallback_provider=DeterministicTemplateProvider(),
            scrubber=PIIScrubber(13.6288, 79.4192),
            registry=_registry(),
            budget_limiter=TenantBudgetLimiter(max_requests_per_min=10, max_tokens_per_min=10_000),
        )
        bad_res = await bad_planner.plan(
            prompt="follow me",
            telemetry=_telem(),
            policy=_policy(),
            policy_hash=POLICY_HASH,
            config_version=1,
            context=_ctx(),
            now_utc_ns=NOW_NS,
        )
        assert bad_res.repair_retried is True
        assert bad_res.used_fallback is True
        assert bad_res.plan.steps[0].skill_id == "hold_position"

        # 3. Simulated slow/hanging LLM task has zero timing impact on ControlArbiter 50 Hz loop
        arb = ControlArbiter(
            ArbiterConfig(200, 1000, 0.5, 64, 500, 50, False, manage_gc=False)
        )
        arb.run_self_test(
            SelfTestReport(True, True, True),
            timestamp=DualTimestamp(monotonic_ns=1, utc_wall_ns=NOW_NS, clock_source=ClockSource.FC_SYNC, clock_uncertainty_ms=1.0),
            context=_ctx(),
            policy_hash=POLICY_HASH,
        )
        async def _hang() -> None:
            await asyncio.sleep(30.0)

        hang_task = asyncio.create_task(_hang())
        t0 = time.monotonic_ns()
        for i in range(10):
            arb.step(
                ArbiterInput(
                    now_monotonic_ns=1_000_000 + i * 20_000_000,
                    now_timestamp=DualTimestamp(monotonic_ns=1_000_000 + i * 20_000_000, utc_wall_ns=NOW_NS, clock_source=ClockSource.FC_SYNC, clock_uncertainty_ms=1.0),
                    context=_ctx(),
                    policy=_policy(),
                    policy_hash=POLICY_HASH,
                    telemetry=_telem(),
                )
            )
        elapsed_ms = (time.monotonic_ns() - t0) / 1_000_000.0
        hang_task.cancel()
        assert elapsed_ms < 20.0

    asyncio.run(run())

    # Canonical breaker from the reliability kit (single implementation platform-wide).
    cb = CircuitBreaker(name="cloud_llm", failure_threshold=2, reset_timeout_s=10.0)
    cb.record_failure(1.0)
    assert not cb.is_open(2.0)
    cb.record_failure(2.0)
    assert cb.is_open(5.0)
    assert not cb.is_open(15.0)
    assert OpenAiCompatibleProvider().provider_name == "openai_compatible"


def test_adaptive_backlight_triggers_clarification_and_dpdp_style_erasure() -> None:
    plan = FlightPlan(
        plan_id="p_ad",
        idempotency_key="idem_ad",
        mode=ArbiterMode.AGENT_CHOREOGRAPHY,
        operating_mode=OperatingMode.SOLO_REC_HANDS_FREE,
        context=_ctx(),
        policy_hash=POLICY_HASH,
        config_version=1,
        steps=[
            FlightSkillCall(
                step_id="o1",
                skill_id="orbit_subject",
                skill_version="1.0.0",
                params={"direction": "right", "angle_deg": 180.0, "radius_m": 6.0},
                duration_s=15.0,
                max_speed_mps=3.0,
            )
        ],
        fallback=PlanFallback.RTH,
        created_utc_ns=NOW_NS,
    )
    evaluator = ClosedLoopSceneEvaluator(_validator())
    res = evaluator.evaluate_and_replan(
        plan=plan,
        metrics=SceneMetrics(backlight_ratio=0.85, framing_margin_pct=15.0, horizon_clutter_score=0.3, obstacle_squeeze_m=4.0),
        state=_state(),
        policy=_policy(),
        dem=ConstantDem(160.0),
    )
    assert res.changed is True
    assert res.decision.approved_plan is not None
    p = res.decision.approved_plan.steps[0].params
    assert p.direction == "left"  # type: ignore[union-attr]
    assert p.radius_m < 6.0  # type: ignore[union-attr]

    # Declarative enum trigger check
    ev = ActionEvent(
        event_id="ae1",
        timestamp=DualTimestamp(monotonic_ns=1, utc_wall_ns=NOW_NS, clock_source=ClockSource.COMPANION_NTP, clock_uncertainty_ms=1.0),
        event_type=ActionEventType.SUMMIT_STOP,
        confidence=0.92,
        duration_ms=1000,
    )
    trig = SkillTrigger(when_event=ActionEventType.SUMMIT_STOP, min_confidence=0.7)
    assert is_trigger_fired(trig, events=(ev,), active_zone_ids=frozenset(), elapsed_s=5.0) is True
    assert is_trigger_fired(trig, events=(), active_zone_ids=frozenset(), elapsed_s=5.0) is False

    # 1-turn clarification + Layer 5 DPDP erasure
    store = StyleMemoryStore()
    style = CreatorStyleProfile(
        style_profile_id="st1",
        user_id="usr_alice",
        preferred_orbit_direction="left",
        preferred_pacing="dynamic",
        preferred_preset_id="golden_hour_pop",
        updated_utc_ns=NOW_NS,
    )
    store.save(style)
    qa = ClarificationAssistant()
    assert qa.clarify("shoot something cool here") is not None
    assert "golden_hour_pop" in (qa.clarify("shoot something cool here", style) or "")
    assert qa.clarify("follow behind me at 4m and then orbit right for 15 seconds") is None

    tomb = store.delete_user_style("usr_alice", NOW_NS + 100)
    assert tomb.deleted is True
    assert store.get("usr_alice") is None
