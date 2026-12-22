"""Unit tests for S1-T3 typed FlightSkillCall, mission_042, GuardrailDecision & CutPlan."""

import pytest
from pydantic import ValidationError

from drone_contracts import (
    ArbiterMode,
    AudioSourceType,
    CutPlan,
    CutSegment,
    FlightPlan,
    FlightSkillCall,
    GuardrailDecision,
    GuardrailStatus,
    HoldPositionParams,
    OrbitSubjectParams,
    SkillStatus,
    SkillTrigger,
)

FULL_POLICY_HASH = "sha256:" + "9" * 64


def mission_042_payload() -> dict[str, object]:
    """Canonical mission_042 payload matching HLD v2.1 §3.3 (full 64-hex policy_hash)."""
    return {
        "schema_version": "1.1.0",
        "plan_id": "mission_042",
        "idempotency_key": "8f3c1b9e-2d1a-4c77-a201-5b9e0d3f7a11",
        "mode": "AGENT_CHOREOGRAPHY",
        "operating_mode": "SOLO_REC_HANDS_FREE",
        "style_profile_id": "sty_cinematic_warm",
        "policy_hash": FULL_POLICY_HASH,
        "config_version": 42,
        "created_utc_ns": 1797937200000000000,
        "context": {
            "tenant_id": "tnt_creator_01",
            "org_id": "org_default",
            "user_id": "usr_pilot_07",
            "pilot_rpl_id": None,
            "drone_id": "drn_micro_01",
            "uin": "UA00XXXXXXX",
            "session_id": "ses_901",
            "mission_id": "msn_042",
            "command_id": "cmd_104",
            "correlation_id": "cor_7e41",
        },
        "steps": [
            {
                "step_id": "step_1",
                "skill_id": "follow_behind",
                "skill_version": "1.0.0",
                "params": {"distance_m": 4.0, "altitude_agl_m": 2.2},
                "duration_s": 8.0,
                "max_speed_mps": 4.5,
                "status": "PENDING",
            },
            {
                "step_id": "step_2",
                "skill_id": "orbit_subject",
                "skill_version": "1.0.0",
                "params": {"direction": "right", "angle_deg": 180.0, "radius_m": 5.0},
                "duration_s": 10.0,
                "max_speed_mps": 4.0,
                "trigger": {"when_event": "SUMMIT_STOP", "min_confidence": 0.75},
                "status": "PENDING",
            },
            {
                "step_id": "step_3",
                "skill_id": "climb_reveal",
                "skill_version": "1.0.0",
                "params": {"target_altitude_agl_m": 12.0, "pullback_m": 10.0},
                "duration_s": 6.0,
                "max_speed_mps": 5.0,
                "status": "PENDING",
            },
        ],
        "reel_hint": "sync_climb_with_audio_drop",
        "fallback": "hover_and_follow",
    }


def test_mission_042_validates_and_binds_typed_params() -> None:
    plan = FlightPlan.model_validate(mission_042_payload())
    assert plan.plan_id == "mission_042"
    assert plan.mode == ArbiterMode.AGENT_CHOREOGRAPHY
    assert isinstance(plan.steps[1].params, OrbitSubjectParams)
    assert plan.steps[1].trigger is not None
    assert plan.steps[1].trigger.when_event is not None
    assert plan.steps[0].status == SkillStatus.PENDING


def test_unknown_field_extra_param_and_missing_policy_hash_fail() -> None:
    bad_root = mission_042_payload()
    bad_root["rogue_field"] = True
    with pytest.raises(ValidationError):
        FlightPlan.model_validate(bad_root)

    no_hash = mission_042_payload()
    no_hash.pop("policy_hash")
    with pytest.raises(ValidationError):
        FlightPlan.model_validate(no_hash)

    with pytest.raises(ValidationError):
        FlightSkillCall(
            step_id="s1",
            skill_id="unknown_skill",
            skill_version="1.0.0",
            params={},
            duration_s=5.0,
            max_speed_mps=2.0,
        )

    with pytest.raises(ValidationError):
        FlightSkillCall(
            step_id="s1",
            skill_id="follow_behind",
            skill_version="1.0.0",
            params={"distance_m": 3.0, "altitude_agl_m": 2.0, "extra_untyped": 99},
            duration_s=5.0,
            max_speed_mps=2.0,
        )

    with pytest.raises(ValidationError):
        FlightSkillCall(
            step_id="s1",
            skill_id="follow_behind",
            skill_version="1.0.0",
            params=HoldPositionParams(),
            duration_s=5.0,
            max_speed_mps=2.0,
        )

    with pytest.raises(ValidationError):
        SkillTrigger()


def test_guardrail_decision_invariants() -> None:
    plan = FlightPlan.model_validate(mission_042_payload())
    approved = GuardrailDecision(
        status=GuardrailStatus.APPROVE,
        policy_hash=FULL_POLICY_HASH,
        original_plan=plan,
        approved_plan=plan,
        energy_estimate_wh=14.2,
        rth_reserve_wh=10.0,
        user_message="Approved within active policy.",
        decided_utc_ns=1797937200000000100,
    )
    assert approved.approved_plan is not None

    with pytest.raises(ValidationError):
        GuardrailDecision(
            status=GuardrailStatus.APPROVE,
            policy_hash=FULL_POLICY_HASH,
            original_plan=plan,
            approved_plan=None,
            energy_estimate_wh=14.2,
            rth_reserve_wh=10.0,
            user_message="Missing approved plan",
            decided_utc_ns=1797937200000000100,
        )

    with pytest.raises(ValidationError):
        GuardrailDecision(
            status=GuardrailStatus.REJECT,
            policy_hash=FULL_POLICY_HASH,
            original_plan=plan,
            approved_plan=plan,
            energy_estimate_wh=14.2,
            rth_reserve_wh=10.0,
            user_message="Should not carry approved plan",
            decided_utc_ns=1797937200000000100,
        )


def test_cut_plan_non_overlapping_and_license_checks() -> None:
    cp = CutPlan(
        cut_plan_id="cp_1",
        bundle_id="bnd_1",
        audio_source_type=AudioSourceType.LICENSED_CATALOG,
        license_id="lic_royalty_free_01",
        bpm=124.0,
        segments=[
            CutSegment(segment_id="c1", start_ms=0, end_ms=3000, source_bundle_segment_idx=0, lut_id="golden"),
            CutSegment(segment_id="c2", start_ms=3000, end_ms=6500, source_bundle_segment_idx=1, speed_ramp=0.5),
        ],
        preset_id="horizon_flip",
        platform_target="instagram_reels",
    )
    assert cp.preset_id == "horizon_flip"

    with pytest.raises(ValidationError, match="Overlapping"):
        CutPlan(
            cut_plan_id="cp_bad",
            bundle_id="bnd_1",
            audio_source_type=AudioSourceType.BYO_CUE_HANDOFF,
            bpm=120.0,
            segments=[
                CutSegment(segment_id="c1", start_ms=0, end_ms=4000, source_bundle_segment_idx=0),
                CutSegment(segment_id="c2", start_ms=3500, end_ms=6000, source_bundle_segment_idx=1),
            ],
            preset_id="beat_sync_cuts",
            platform_target="youtube_shorts",
        )

    with pytest.raises(ValidationError, match="license_id"):
        CutPlan(
            cut_plan_id="cp_nolic",
            bundle_id="bnd_1",
            audio_source_type=AudioSourceType.LICENSED_CATALOG,
            bpm=120.0,
            segments=[CutSegment(segment_id="c1", start_ms=0, end_ms=1000, source_bundle_segment_idx=0)],
            preset_id="beat_sync_cuts",
            platform_target="tiktok",
        )

    with pytest.raises(ValidationError):
        CutSegment(segment_id="bad", start_ms=2000, end_ms=1000, source_bundle_segment_idx=0)
