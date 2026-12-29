"""Closed-loop aesthetic re-planning, enum triggers, 1-turn Q&A & Layer 5 style memory (S7-T4, BR-29)."""

from dataclasses import dataclass

from drone_contracts.enums import GuardrailStatus
from drone_contracts.skills import (
    FlightPlan,
    FlightSkillCall,
    GuardrailDecision,
    OrbitSubjectParams,
    SkillTrigger,
)
from drone_contracts.telemetry import ActionEvent, CreatorStyleProfile, SafetyProfile
from drone_safety_guardrails.validator import AircraftState, DemProvider, GuardrailValidator


@dataclass(frozen=True)
class SceneMetrics:
    backlight_ratio: float
    framing_margin_pct: float
    horizon_clutter_score: float
    obstacle_squeeze_m: float
    sun_azimuth_deg: float = 0.0


@dataclass(frozen=True)
class AdaptiveReplanResult:
    changed: bool
    reason: str
    decision: GuardrailDecision


class ClosedLoopSceneEvaluator:
    """Proposes bounded aesthetic adjustments; 100% pass through GuardrailValidator."""

    def __init__(self, validator: GuardrailValidator) -> None:
        self._validator = validator

    def evaluate_and_replan(
        self,
        *,
        plan: FlightPlan,
        metrics: SceneMetrics,
        state: AircraftState,
        policy: SafetyProfile,
        dem: DemProvider,
    ) -> AdaptiveReplanResult:
        new_steps: list[FlightSkillCall] = []
        reasons: list[str] = []
        changed = False
        for step in plan.steps:
            upd = step
            if isinstance(step.params, OrbitSubjectParams):
                # Swing orbit direction away from direct backlight glare (>0.65)
                if metrics.backlight_ratio > 0.65:
                    flipped = "left" if step.params.direction == "right" else "right"
                    upd = upd.model_copy(
                        update={"params": step.params.model_copy(update={"direction": flipped})}
                    )
                    changed = True
                    reasons.append(f"Flipped orbit azimuth to {flipped} to avoid silhouette backlight")
                # Tighten radius gently if obstacle squeeze approaches min_clearance_m
                if metrics.obstacle_squeeze_m < step.params.radius_m:
                    tightened = max(policy.min_clearance_m, metrics.obstacle_squeeze_m * 0.85)
                    if tightened < step.params.radius_m:
                        cur_p = upd.params
                        assert isinstance(cur_p, OrbitSubjectParams)
                        upd = upd.model_copy(update={"params": cur_p.model_copy(update={"radius_m": tightened})})
                        changed = True
                        reasons.append(f"Tightened orbit radius to {tightened:.1f} m for obstacle clearance")
            new_steps.append(upd)

        candidate = plan.model_copy(update={"steps": new_steps})
        dec = self._validator.validate_plan(candidate, state, policy, dem)
        if dec.status == GuardrailStatus.REJECT:
            return AdaptiveReplanResult(changed=False, reason="delta_rejected_by_guardrail", decision=dec)
        return AdaptiveReplanResult(
            changed=changed,
            reason="; ".join(reasons) if reasons else "optimal_framing",
            decision=dec,
        )


def is_trigger_fired(
    trigger: SkillTrigger,
    *,
    events: tuple[ActionEvent, ...],
    active_zone_ids: frozenset[str],
    elapsed_s: float,
) -> bool:
    """Strictly enum/zone/timer declarative trigger check (zero arbitrary eval)."""
    if trigger.when_event is not None and not any(
        ev.event_type == trigger.when_event and ev.confidence >= trigger.min_confidence
        for ev in events
    ):
        return False
    if trigger.when_zone_id is not None and trigger.when_zone_id not in active_zone_ids:
        return False
    return not (trigger.after_delay_s is not None and elapsed_s < trigger.after_delay_s)


class ClarificationAssistant:
    """1-turn concise Q&A for ambiguous prompts (uses Layer 5 style memory if available)."""

    def clarify(self, prompt: str, style: CreatorStyleProfile | None = None) -> str | None:
        p = prompt.strip().lower()
        ambiguous = len(p.split()) <= 5 and any(
            kw in p for kw in ("cool", "nice", "something", "surprise", "cinematic")
        )
        if not ambiguous:
            return None
        if style is not None:
            return (
                f"Using your saved '{style.preferred_preset_id}' vibe "
                f"({style.preferred_pacing}, orbit {style.preferred_orbit_direction}) — say 'change' to pick another."
            )
        return "Would you like a steady behind-follow, a right orbit reveal, or a high pullback shot?"


@dataclass(frozen=True)
class StyleErasureTombstone:
    user_id: str
    deleted: bool
    erased_utc_ns: int


class StyleMemoryStore:
    """Erasable Layer 5 user style preference memory (DPDP erasure compliant)."""

    def __init__(self) -> None:
        self._profiles: dict[str, CreatorStyleProfile] = {}

    def save(self, profile: CreatorStyleProfile) -> None:
        self._profiles[profile.user_id] = profile

    def get(self, user_id: str) -> CreatorStyleProfile | None:
        return self._profiles.get(user_id)

    def delete_user_style(self, user_id: str, now_utc_ns: int) -> StyleErasureTombstone:
        existed = self._profiles.pop(user_id, None) is not None
        return StyleErasureTombstone(user_id=user_id, deleted=existed, erased_utc_ns=now_utc_ns)
