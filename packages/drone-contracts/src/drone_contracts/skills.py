"""Strictly typed flight skill params, declarative triggers, plans, guardrails & cut_plan."""

import itertools
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from drone_contracts.common import (
    ExecutionContext,
    StrictModel,
    VersionedRootModel,
    validate_policy_hash,
)
from drone_contracts.enums import (
    ActionEventType,
    ArbiterMode,
    AudioSourceType,
    GuardrailStatus,
    OperatingMode,
    PlanFallback,
    SkillStatus,
)
from drone_contracts.telemetry import Violation


class FollowBehindParams(StrictModel):
    distance_m: float = Field(gt=0.0)
    altitude_agl_m: float = Field(gt=0.0)


class OrbitSubjectParams(StrictModel):
    direction: Literal["left", "right"]
    angle_deg: float = Field(gt=0.0, le=720.0)
    radius_m: float = Field(gt=0.0)


class ClimbRevealParams(StrictModel):
    target_altitude_agl_m: float = Field(gt=0.0)
    pullback_m: float = Field(ge=0.0)


class DollyPullbackParams(StrictModel):
    pullback_m: float = Field(gt=0.0)
    end_altitude_agl_m: float = Field(gt=0.0)


class HoldPositionParams(StrictModel):
    yaw_track_subject: bool = True


class ReturnToHomeParams(StrictModel):
    safe_rth_alt_agl_m: float = Field(gt=0.0)


SkillParamPayload = (
    FollowBehindParams
    | OrbitSubjectParams
    | ClimbRevealParams
    | DollyPullbackParams
    | HoldPositionParams
    | ReturnToHomeParams
)

SKILL_PARAM_REGISTRY: dict[str, type[StrictModel]] = {
    "follow_behind": FollowBehindParams,
    "orbit_subject": OrbitSubjectParams,
    "climb_reveal": ClimbRevealParams,
    "dolly_pullback": DollyPullbackParams,
    "hold_position": HoldPositionParams,
    "return_to_home": ReturnToHomeParams,
}


class SkillTrigger(StrictModel):
    """Declarative event/zone/timer trigger bound strictly to enums (zero arbitrary eval)."""

    when_event: ActionEventType | None = None
    when_zone_id: str | None = None
    after_delay_s: float | None = Field(default=None, ge=0.0)
    min_confidence: float = Field(default=0.7, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _at_least_one_condition(self) -> "SkillTrigger":
        if self.when_event is None and self.when_zone_id is None and self.after_delay_s is None:
            raise ValueError("SkillTrigger requires at least one of when_event, when_zone_id, or after_delay_s")
        return self


class FlightSkillCall(StrictModel):
    step_id: str = Field(min_length=1)
    skill_id: str = Field(min_length=1)
    skill_version: str = Field(min_length=1)
    params: dict[str, object] | SkillParamPayload
    duration_s: float = Field(gt=0.0)
    max_speed_mps: float = Field(gt=0.0)
    trigger: SkillTrigger | None = None
    status: SkillStatus = SkillStatus.PENDING

    @model_validator(mode="after")
    def _bind_typed_skill_params(self) -> "FlightSkillCall":
        model_cls = SKILL_PARAM_REGISTRY.get(self.skill_id)
        if model_cls is None:
            raise ValueError(f"Unregistered skill_id: {self.skill_id!r}")
        if isinstance(self.params, dict):
            validated = model_cls.model_validate(self.params)
            object.__setattr__(self, "params", validated)
        elif not isinstance(self.params, model_cls):
            raise ValueError(
                f"Skill {self.skill_id!r} requires {model_cls.__name__}, "
                f"got {type(self.params).__name__}"
            )
        return self


class FlightPlan(VersionedRootModel):
    """Typed, policy-bound choreography plan emitted by AgenticFlightDirector."""

    plan_id: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    mode: ArbiterMode
    operating_mode: OperatingMode
    style_profile_id: str | None = None
    context: ExecutionContext
    policy_hash: str
    config_version: int = Field(ge=1)
    steps: list[FlightSkillCall] = Field(min_length=1)
    reel_hint: str | None = None
    fallback: PlanFallback
    created_utc_ns: int = Field(gt=0)

    @field_validator("policy_hash")
    @classmethod
    def _validate_ph(cls, value: str) -> str:
        return validate_policy_hash(value)


class GuardrailDecision(VersionedRootModel):
    status: GuardrailStatus
    policy_hash: str
    original_plan: FlightPlan
    approved_plan: FlightPlan | None = None
    violations: list[Violation] = Field(default_factory=list)
    energy_estimate_wh: float = Field(ge=0.0)
    rth_reserve_wh: float = Field(ge=0.0)
    user_message: str = Field(min_length=1)
    decided_utc_ns: int = Field(gt=0)

    @field_validator("policy_hash")
    @classmethod
    def _validate_ph(cls, value: str) -> str:
        return validate_policy_hash(value)

    @model_validator(mode="after")
    def _check_decision_invariant(self) -> "GuardrailDecision":
        if self.status in (GuardrailStatus.APPROVE, GuardrailStatus.CLAMP) and self.approved_plan is None:
            raise ValueError(f"{self.status.value} decision must include approved_plan")
        if self.status == GuardrailStatus.REJECT and self.approved_plan is not None:
            raise ValueError("REJECT decision must not include approved_plan")
        return self


class CutSegment(StrictModel):
    segment_id: str = Field(min_length=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    source_bundle_segment_idx: int = Field(ge=0)
    lut_id: str | None = None
    speed_ramp: Annotated[float, Field(gt=0.0, le=8.0)] = 1.0
    transition_id: str | None = None

    @model_validator(mode="after")
    def _check_range(self) -> "CutSegment":
        if self.end_ms <= self.start_ms:
            raise ValueError(f"CutSegment end_ms ({self.end_ms}) must exceed start_ms ({self.start_ms})")
        return self


class CutPlan(VersionedRootModel):
    """Non-overlapping beat-synced vertical reel edit descriptor (cut_plan.json)."""

    cut_plan_id: str = Field(min_length=1)
    bundle_id: str = Field(min_length=1)
    audio_source_type: AudioSourceType
    license_id: str | None = None
    bpm: float = Field(gt=0.0)
    segments: list[CutSegment] = Field(min_length=1)
    caption_track: str | None = None
    cover_frame_idx: int | None = Field(default=None, ge=0)
    preset_id: str = Field(min_length=1)
    platform_target: Literal["instagram_reels", "youtube_shorts", "tiktok"]

    @model_validator(mode="after")
    def _check_non_overlapping_and_license(self) -> "CutPlan":
        if self.audio_source_type == AudioSourceType.LICENSED_CATALOG and not self.license_id:
            raise ValueError("LICENSED_CATALOG audio requires license_id")
        ordered = sorted(self.segments, key=lambda s: s.start_ms)
        for prev, curr in itertools.pairwise(ordered):
            if curr.start_ms < prev.end_ms:
                raise ValueError(
                    f"Overlapping CutSegments: {prev.segment_id} [{prev.start_ms}, {prev.end_ms}) "
                    f"overlaps {curr.segment_id} [{curr.start_ms}, {curr.end_ms})"
                )
        return self
