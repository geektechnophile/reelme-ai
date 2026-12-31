"""Pre-flight attestation submission and the server-side arm() gate."""

from __future__ import annotations

import time
from typing import Annotated

from fastapi import APIRouter, Depends

from services.gateway.auth import JwtClaims, Role
from services.gateway.deps import Claims, Runtime, require_roles
from services.gateway.preflight import PreflightSubmission
from services.platform.errors import PreconditionFailedError

router = APIRouter(prefix="/v1", tags=["preflight"])

ArmingClaims = Annotated[
    JwtClaims, Depends(require_roles(Role.PILOT, Role.SAFETY_SUPERVISOR, Role.ADMIN))
]


@router.post("/preflight/submit")
async def submit_preflight(
    body: PreflightSubmission, claims: Claims, runtime: Runtime
) -> dict[str, object]:
    """Evaluate a pre-flight submission and record the attestation in the black box."""
    attestation = runtime.preflight.evaluate(body, now_utc_ns=runtime_now_ns())
    runtime.companion.ledger.append(
        mission_id=runtime.companion.context.mission_id,
        correlation_id=runtime.companion.context.correlation_id,
        stage="PREFLIGHT_SUBMIT",
        actor_id=claims.sub,
        payload={
            "passed": attestation.passed,
            "status": attestation.summary_card_status,
            "digest": attestation.digest_sha256,
        },
    )
    return {
        "attestation_id": attestation.attestation_id,
        "passed": attestation.passed,
        "summary_card_status": attestation.summary_card_status,
        "summary_message": attestation.summary_message,
        "blocking_items": list(attestation.blocking_items),
        "digest_sha256": attestation.digest_sha256,
    }


@router.post("/arm")
async def arm_aircraft(claims: ArmingClaims, runtime: Runtime) -> dict[str, object]:
    """Arm the aircraft. Requires a *passing* server-side pre-flight attestation."""
    try:
        attestation = runtime.preflight.require_cleared_for_arm()
    except PermissionError as exc:
        raise PreconditionFailedError(str(exc)) from exc
    runtime.armed = True
    runtime.companion.armed = True
    runtime.companion.ledger.append(
        mission_id=runtime.companion.context.mission_id,
        correlation_id=runtime.companion.context.correlation_id,
        stage="AIRCRAFT_ARMED",
        actor_id=claims.sub,
        payload={"attestation_id": attestation.attestation_id},
    )
    return {"armed": True, "attestation_id": attestation.attestation_id}


def runtime_now_ns() -> int:
    """Wall-clock nanoseconds (indirection keeps the route testable/freezable)."""
    return time.time_ns()
