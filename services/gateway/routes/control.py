"""Subject selection and mid-flight plan control."""

from __future__ import annotations

from typing import Final

from fastapi import APIRouter

from drone_contracts import SubjectSelection
from services.gateway.deps import Claims, Runtime
from services.gateway.schemas import PlanControlRequest
from services.platform.errors import BadRequestError

router = APIRouter(prefix="/v1", tags=["control"])

ALLOWED_PLAN_ACTIONS: Final[frozenset[str]] = frozenset(
    {"pause", "resume", "skip_step", "retry_shot", "stop_recording", "abort_salvage"}
)


@router.post("/subject/select")
async def select_subject(body: SubjectSelection, claims: Claims, runtime: Runtime) -> dict[str, object]:
    """Record the operator's subject selection (tracker correlation)."""
    del claims  # authenticated by the dependency; no per-role restriction
    runtime.selected_subject = body
    return {"accepted": True, "track_id": body.track_id}


@router.post("/plan/control")
async def plan_control(
    body: PlanControlRequest, claims: Claims, runtime: Runtime
) -> dict[str, object]:
    """Apply an operator plan control (pause/resume/skip/retry/stop/abort-salvage)."""
    if body.action not in ALLOWED_PLAN_ACTIONS:
        # 400 (not 422) to keep the historical contract for unsupported actions.
        raise BadRequestError(f"Unsupported plan control action: {body.action}")
    active_mode = await runtime.companion.apply_plan_control(body.action, claims.sub)
    runtime.last_plan_action = body.action
    return {"action": body.action, "status": "APPLIED", "active_mode": active_mode.value}
