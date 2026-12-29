"""Guardrail negotiation loop & SHA-256 hash-chained AI decision audit (S7-T2)."""

import hashlib
import json
from dataclasses import dataclass

from agentic_flight_director.planner import PlannerResult
from drone_contracts.common import DualTimestamp, ExecutionContext
from drone_contracts.enums import ClockSource
from drone_contracts.skills import GuardrailDecision
from drone_contracts.telemetry import AuditRecord, SafetyProfile
from drone_safety_guardrails.geofence import AirspaceCache, GeofenceEngine
from drone_safety_guardrails.validator import AircraftState, DemProvider, GuardrailValidator

_GENESIS = "sha256:" + ("0" * 64)


@dataclass(frozen=True)
class NegotiationOutcome:
    decision: GuardrailDecision
    audit_record: AuditRecord
    operator_message: str
    policy_mutated: bool


class GuardrailNegotiator:
    """Routes 100% of AI plans through GuardrailValidator (zero bypass, zero policy write)."""

    def __init__(self, validator: GuardrailValidator) -> None:
        self._validator = validator
        self._prev_hash = _GENESIS
        self._seq = 0
        self._records: list[AuditRecord] = []

    @property
    def audit_records(self) -> tuple[AuditRecord, ...]:
        return tuple(self._records)

    def negotiate(
        self,
        *,
        planner_result: PlannerResult,
        state: AircraftState,
        policy: SafetyProfile,
        policy_hash: str,
        dem: DemProvider,
        context: ExecutionContext,
        monotonic_ns: int,
        airspace_cache: AirspaceCache | None = None,
        geofence: GeofenceEngine | None = None,
        waiver_layer_present: bool = False,
    ) -> NegotiationOutcome:
        before_policy = policy.model_dump_json()
        decision = self._validator.validate_plan(
            planner_result.plan,
            state,
            policy,
            dem,
            airspace_cache=airspace_cache,
            geofence=geofence,
            waiver_layer_present=waiver_layer_present,
        )
        policy_mutated = policy.model_dump_json() != before_policy

        self._seq += 1
        rec_id = f"ai_{self._seq:08d}"
        audit_payload = {
            "user_id": context.user_id,
            "plan_id": planner_result.plan.plan_id,
            "sanitized_prompt": planner_result.sanitized_prompt,
            "provider": planner_result.provider,
            "model_version": planner_result.model_version,
            "prompt_template_hash": planner_result.prompt_template_hash,
            "raw_response_sha256": "sha256:"
            + hashlib.sha256(planner_result.raw_response.encode("utf-8")).hexdigest(),
            "policy_hash": policy_hash,
            "decision_status": decision.status.value,
            "injection_blocked": planner_result.injection_blocked,
            "violation_codes": [v.code for v in decision.violations],
        }
        canonical = json.dumps(audit_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        digest = "sha256:" + hashlib.sha256(canonical).hexdigest()
        entry_hash = "sha256:" + hashlib.sha256(
            f"{self._prev_hash}|{rec_id}|{digest}".encode()
        ).hexdigest()

        rec = AuditRecord(
            record_id=rec_id,
            timestamp=DualTimestamp(
                monotonic_ns=monotonic_ns,
                utc_wall_ns=state.now_utc_ns,
                clock_source=ClockSource.COMPANION_NTP,
                clock_uncertainty_ms=1.0,
            ),
            context=context,
            event_category="GUARDRAIL_DECISION",
            policy_hash=policy_hash,
            payload_digest_sha256=digest,
            prev_hash=self._prev_hash,
            entry_hash=entry_hash,
            summary=(
                f"{planner_result.plan.plan_id}: {decision.status.value} "
                f"({planner_result.provider}/{planner_result.model_version})"
            ),
        )
        self._prev_hash = entry_hash
        self._records.append(rec)

        op_msg = (
            "Unsafe instruction blocked and switched to safe hover."
            if planner_result.injection_blocked
            else decision.user_message
        )
        return NegotiationOutcome(
            decision=decision,
            audit_record=rec,
            operator_message=op_msg,
            policy_mutated=policy_mutated,
        )
