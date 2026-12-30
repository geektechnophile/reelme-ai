"""Tenant-scoped control-plane HTTP API (BR-22) for jobs, bundles, policies and fleet ops.

This is the FastAPI surface the HLD specifies but the repo only had as a library: persistence,
object-storage presigning, Policy Studio and fleet support all existed as importable services
with no transport. Every route is tenant-scoped from the JWT claim (never from a request body),
so a caller cannot address another tenant's job or object key.
"""

from __future__ import annotations

from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import APIRouter, FastAPI, Header, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from reliability_kit.errors import (
    NotFoundError,
    ProblemDetail,
    ValidationFailedError,
    install_exception_handlers,
)
from reliability_kit.logging import configure_logging, get_logger
from reliability_kit.middleware import RequestContextMiddleware
from reliability_kit.otel import OtelConfig, configure_otel, instrument_fastapi

from services.cloud_api.admin.fleet_ops import ComponentLifecycle, FleetSupportOpsService
from services.cloud_api.admin.policies.service import PolicyStudioService
from services.cloud_api.persistence import SqliteCloudStore
from services.cloud_api.storage import TenantIsolatedS3Store
from services.gateway.auth import AuthError, JwtClaims, Role, verify_jwt
from services.platform.settings import Settings, get_settings

logger = get_logger("cloud_api")

REQUIRED_ROLES = (Role.PILOT, Role.SAFETY_SUPERVISOR, Role.ADMIN)


class JobCreateRequest(BaseModel):
    idempotency_key: str = Field(min_length=1, max_length=128)
    bundle_id: str = Field(min_length=1, max_length=128)
    preset_id: str = Field(min_length=1, max_length=64)
    platform_id: str = Field(min_length=1, max_length=32)


class PresignRequest(BaseModel):
    resource_kind: str = Field(min_length=1, max_length=32)
    object_name: str = Field(min_length=1, max_length=256)
    ttl_s: int = Field(default=900, ge=1, le=3600)


class PolicyValidateRequest(BaseModel):
    policy_name: str = Field(min_length=1, max_length=128)
    document: str = Field(min_length=1, max_length=1_000_000)


class MaintenanceReportRequest(BaseModel):
    prop_hours: float = Field(ge=0.0)
    lipo_cycles: int = Field(ge=0)
    lipo_soh_pct: float = Field(ge=0.0, le=100.0)
    bearing_hours: float = Field(ge=0.0)


def _bearer(authorization: str | None, settings: Settings) -> JwtClaims:
    """Verify the bearer token; tenant scope comes from the claim, never the request."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AuthError("Missing Bearer token")
    secret = settings.jwt_secret.encode("utf-8")
    claims = verify_jwt(authorization.split(" ", 1)[1].strip(), secret=secret)
    if claims.role not in REQUIRED_ROLES:
        raise AuthError("Role not permitted on the control plane")
    return claims


def create_cloud_api_app(
    *,
    settings: Settings | None = None,
    store: SqliteCloudStore | None = None,
    s3: TenantIsolatedS3Store | None = None,
    policies: PolicyStudioService | None = None,
    fleet: FleetSupportOpsService | None = None,
    db_path: Path | str = "reelme_cloud.db",
    policy_ceilings: dict[str, float] | None = None,
) -> FastAPI:
    """Build the control-plane app (dependencies injectable for tests)."""
    resolved = settings or get_settings()
    configure_logging(
        level=resolved.log_level, log_format=resolved.log_format, service=resolved.service_name
    )
    app = FastAPI(
        title="drone-reel-me cloud control plane",
        version="1.0.0",
        docs_url=None if resolved.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if resolved.is_production else "/openapi.json",
    )
    app.add_middleware(RequestContextMiddleware)
    otel = configure_otel(OtelConfig.from_env())
    instrument_fastapi(app, otel)

    db = store or SqliteCloudStore(Path(db_path))
    storage = s3 or TenantIsolatedS3Store(
        bucket=resolved.s3_bucket or "reelme-media",
        kms_key_id=resolved.s3_kms_key_id,
        endpoint_base=resolved.s3_endpoint_base,
        signing_secret=resolved.s3_signing_secret,
        presign_max_ttl_s=resolved.s3_presign_max_ttl_s,
    )
    # A KMS/HSM signer must be injected in production; the local default is an ephemeral
    # Ed25519 key so the endpoint is exercisable without a key service.
    policy_service = policies or PolicyStudioService(
        layer1_ceilings=policy_ceilings or {"max_speed_mps": 15.0, "max_alt_agl_m": 120.0},
        signing_key=Ed25519PrivateKey.generate(),
    )
    fleet_service = fleet or FleetSupportOpsService()

    app.state.otel = otel
    app.state.settings = resolved
    app.state.store = db
    app.state.storage = storage
    app.state.policies = policy_service
    app.state.fleet = fleet_service

    install_exception_handlers(app)

    @app.exception_handler(AuthError)
    async def _auth_error(_request: object, exc: AuthError) -> JSONResponse:
        """Map service auth failures onto the same RFC 9457 401 envelope the gateway uses."""
        problem = ProblemDetail(
            status=401, code="unauthorized", detail=str(exc), title="Unauthorized"
        )
        return JSONResponse(
            status_code=401,
            content=problem.to_payload(),
            media_type="application/problem+json",
            headers={"WWW-Authenticate": "Bearer"},
        )

    health = APIRouter(tags=["health"])

    @health.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "alive"}

    @health.get("/readyz")
    def readyz() -> JSONResponse:
        try:
            db.ping()
        except Exception:  # pragma: no cover - defensive readiness probe
            return JSONResponse(status_code=503, content={"status": "not_ready"})
        return JSONResponse(status_code=200, content={"status": "ready"})

    api = APIRouter(prefix="/v1", tags=["control-plane"])

    @api.post("/jobs", status_code=201)
    def submit_job(
        body: JobCreateRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        claims = _bearer(authorization, resolved)
        job, created = db.submit_job(
            idempotency_key=body.idempotency_key,
            tenant_id=claims.tenant_id,
            bundle_id=body.bundle_id,
            preset_id=body.preset_id,
            platform_id=body.platform_id,
        )
        logger.info(
            "job_submitted",
            extra={"event": "job_submitted", "status": 201 if created else 200},
        )
        return {
            "idempotency_key": job.idempotency_key,
            "state": job.state,
            "created": created,
        }

    @api.get("/jobs")
    def list_jobs(
        authorization: str | None = Header(default=None),
        limit: int = Query(default=20, ge=1, le=100),
        cursor: str | None = Query(default=None),
    ) -> dict[str, object]:
        claims = _bearer(authorization, resolved)
        offset = int(cursor) if cursor and cursor.isdigit() else 0
        jobs = db.list_jobs(tenant_id=claims.tenant_id, limit=limit, offset=offset)
        next_cursor = str(offset + len(jobs)) if len(jobs) == limit else None
        return {
            "items": [{"idempotency_key": job.idempotency_key, "state": job.state} for job in jobs],
            "next_cursor": next_cursor,
        }

    @api.get("/jobs/{idempotency_key}")
    def get_job(
        idempotency_key: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        claims = _bearer(authorization, resolved)
        try:
            job = db.get_job(tenant_id=claims.tenant_id, idempotency_key=idempotency_key)
        except PermissionError:
            # Cross-tenant access must look identical to "absent" so tenancy cannot be probed.
            job = None
        if job is None:
            raise NotFoundError("Job not found for this tenant")
        return {
            "idempotency_key": job.idempotency_key,
            "state": job.state,
            "attempts": job.attempts,
        }

    @api.post("/bundles/presign")
    def presign_bundle(
        body: PresignRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        claims = _bearer(authorization, resolved)
        try:
            key = storage.build_key(
                tenant_id=claims.tenant_id,
                resource_kind=body.resource_kind,
                object_name=body.object_name,
            )
        except ValueError as exc:
            raise ValidationFailedError(
                str(exc),
                errors=({"field": "object_name", "reason": "invalid_identifier"},),
            ) from exc
        presigned = storage.presign_object(
            caller_tenant_id=claims.tenant_id, object_key=key, expires_in_s=body.ttl_s
        )
        return {
            "object_key": key,
            "url": presigned.url,
            "expires_at_utc_s": presigned.expires_at_utc_s,
            "sse_algorithm": presigned.sse_algorithm,
        }

    @api.post("/policies/validate")
    def validate_policy(
        body: PolicyValidateRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _bearer(authorization, resolved)
        parsed, diff = policy_service.parse_and_diff(body.document)
        return {
            "policy_name": body.policy_name,
            "layers": sorted(parsed.keys()),
            "diff": [
                {
                    "field_path": entry.field_path,
                    "ceiling": entry.layer1_ceiling,
                    "requested": entry.requested_value,
                    "message": entry.message,
                }
                for entry in diff
            ],
            "blocked": any(entry.blocked for entry in diff),
        }

    @api.get("/fleet/drones/{drone_id}/maintenance")
    def maintenance_blockers(
        drone_id: str,
        authorization: str | None = Header(default=None),
        prop_hours: float = Query(default=0.0, ge=0.0),
        lipo_cycles: int = Query(default=0, ge=0),
        lipo_soh_pct: float = Query(default=100.0, ge=0.0, le=100.0),
        bearing_hours: float = Query(default=0.0, ge=0.0),
    ) -> dict[str, object]:
        _bearer(authorization, resolved)
        lifecycle = ComponentLifecycle(
            drone_id=drone_id,
            prop_hours=prop_hours,
            lipo_cycles=lipo_cycles,
            lipo_soh_pct=lipo_soh_pct,
            bearing_hours=bearing_hours,
        )
        return {
            "drone_id": drone_id,
            "preflight_blockers": sorted(lifecycle.preflight_maintenance_blockers()),
        }

    @api.post("/fleet/drones/{drone_id}/maintenance")
    def report_maintenance(
        drone_id: str,
        body: MaintenanceReportRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _bearer(authorization, resolved)
        lifecycle = ComponentLifecycle(
            drone_id=drone_id,
            prop_hours=body.prop_hours,
            lipo_cycles=body.lipo_cycles,
            lipo_soh_pct=body.lipo_soh_pct,
            bearing_hours=body.bearing_hours,
        )
        return {
            "drone_id": drone_id,
            "preflight_blockers": sorted(lifecycle.preflight_maintenance_blockers()),
            "fleet_service": type(fleet_service).__name__,
        }

    app.include_router(health)
    app.include_router(api)

    @app.on_event("shutdown")
    def _close() -> None:  # pragma: no cover - exercised by lifespan tests
        db.close()

    return app


app = create_cloud_api_app()
