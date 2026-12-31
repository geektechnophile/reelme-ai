"""Health, readiness and metrics endpoints.

Separation of concerns that previously did not exist:

* ``/healthz`` — **liveness**: cheap, dependency-free, never touches the ledger. A pod is
  restarted only when the event loop itself is wedged.
* ``/readyz`` — **readiness**: verifies the black-box ledger chain and reports whether the
  service is shutting down; a failure removes the pod from the load balancer without a
  restart.
* ``/v1/healthz`` — the pre-existing, deep, contract-stable endpoint (kept verbatim).
* ``/v1/metrics`` — Prometheus exposition; names are preserved for existing dashboards.
"""

from __future__ import annotations

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse, PlainTextResponse

from services.gateway.deps import Runtime
from services.platform.errors import NotFoundError

router = APIRouter(tags=["health"])


@router.get("/healthz", include_in_schema=True)
async def liveness(runtime: Runtime) -> dict[str, object]:
    """Liveness probe: no I/O, no locks, constant time."""
    return {
        "status": "alive",
        "service": runtime.settings.service_name,
        "environment": runtime.settings.environment,
        "uptime_s": round(runtime.uptime_s(), 3),
    }


@router.get("/readyz")
async def readiness(runtime: Runtime) -> JSONResponse:
    """Readiness probe: verifies ledger integrity and shutdown state."""
    ledger_ok, tampered_seq = runtime.companion.ledger.verify_integrity()
    checks: dict[str, object] = {
        "black_box_ledger": "ok" if ledger_ok else "tampered",
        "shutting_down": runtime.shutting_down,
        "fc_backend": runtime.settings.fc_backend,
    }
    if tampered_seq is not None:
        checks["tampered_seq_id"] = tampered_seq
    ready = ledger_ok and not runtime.shutting_down
    payload = {"status": "ready" if ready else "not_ready", "checks": checks}
    return JSONResponse(status_code=200 if ready else 503, content=payload)


@router.get("/v1/healthz")
async def healthz(runtime: Runtime) -> dict[str, object]:
    """Deep health (PoC/gateway contract): ledger integrity + arming state."""
    ok, tampered_seq = runtime.companion.ledger.verify_integrity()
    runtime.metrics.black_box_integrity_ok.set(1.0 if ok else 0.0)
    return {
        "status": "ok" if ok else "degraded",
        "black_box_integrity_ok": ok,
        "tampered_seq_id": tampered_seq,
        "armed": runtime.armed,
        "prompts_processed": runtime.companion.prompts_processed,
    }


@router.get("/v1/metrics", response_class=PlainTextResponse)
async def metrics(runtime: Runtime) -> Response:
    """Prometheus text exposition.

    Untrusted by design (documented in the audit): the payload contains aggregate counters
    and integrity booleans only — no tenant identifiers, no PII, no coordinates. Scrape it
    from inside the network only.
    """
    if not runtime.settings.metrics_enabled:
        raise NotFoundError("Metrics endpoint is disabled")
    ledger_ok, _ = runtime.companion.ledger.verify_integrity()
    runtime.metrics.black_box_integrity_ok.set(1.0 if ledger_ok else 0.0)
    # Mirror the runtime-owned tallies into the registry so every family is exported with
    # its # HELP/# TYPE header (promtool check metrics rejects untyped samples).
    runtime.metrics.prompts_processed_total.set_total(runtime.companion.prompts_processed)
    runtime.metrics.prompts_blocked_total.set_total(runtime.companion.prompts_blocked)
    runtime.metrics.uptime_seconds.set(runtime.uptime_s())
    body = runtime.metrics.registry.render()
    return PlainTextResponse(
        content=body,
        media_type="text/plain; version=0.0.4; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )
