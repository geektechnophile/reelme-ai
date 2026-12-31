"""Pilot authentication / control-lease endpoints."""

from __future__ import annotations

from fastapi import APIRouter

from services.gateway.auth import AuthError
from services.gateway.deps import Claims, Runtime
from services.gateway.schemas import LeaseRequest
from services.platform.errors import ForbiddenError

router = APIRouter(prefix="/v1/auth", tags=["auth"])


@router.post("/lease")
async def acquire_lease(body: LeaseRequest, claims: Claims, runtime: Runtime) -> dict[str, object]:
    """Acquire the exclusive single-pilot control lease (epoch-fencing aware)."""
    try:
        lease = runtime.leases.acquire(claims, force_takeover=body.force_takeover)
    except AuthError as exc:
        raise ForbiddenError(str(exc)) from exc
    return {
        "pilot_lease_id": lease.pilot_lease_id,
        "epoch": lease.epoch,
        "holder_user_id": lease.holder_user_id,
    }
