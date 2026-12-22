"""Hardened FastAPI /v1/ Real-Time Gateway wired to CompanionRuntime & pluggable AI/STT (S8/P0-P3)."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from drone_contracts import SubjectSelection
from services.companion.runtime import CompanionRuntime
from services.gateway.auth import (
    AuthError,
    ControlLeaseManager,
    RateLimiter,
    ReplayGuard,
    Role,
    verify_jwt,
)
from services.gateway.clients import SttClient, create_stt_client_from_env
from services.gateway.preflight import PreflightGate, PreflightSubmission
from services.gateway.webrtc.signaling import WebRtcSignalingHub

MAX_PAYLOAD_BYTES = 65_536


class PromptRequest(BaseModel):
    prompt: str


class SttRequest(BaseModel):
    audio_b64: str
    language: str = "en-IN"


class LeaseRequest(BaseModel):
    force_takeover: bool = False


class PlanControlRequest(BaseModel):
    action: str  # "pause" | "resume" | "skip_step" | "retry_shot" | "stop_recording" | "abort_salvage"


@dataclass
class GatewayRuntime:
    jwt_secret: bytes
    leases: ControlLeaseManager
    replay: ReplayGuard
    rate_limit: RateLimiter
    preflight: PreflightGate
    signaling: WebRtcSignalingHub
    companion: CompanionRuntime
    stt_client: SttClient
    last_heartbeat_ns: int = 0
    armed: bool = False
    selected_subject: SubjectSelection | None = None
    last_plan_action: str | None = None
    requests_total: int = 0


def create_gateway_app(
    *,
    jwt_secret: bytes | None = None,
    allowed_origins: tuple[str, ...] = ("https://cockpit.reelme.local",),
    rate_limit_per_s: int = 40,
    companion: CompanionRuntime | None = None,
    stt_client: SttClient | None = None,
) -> tuple[FastAPI, GatewayRuntime]:
    secret = jwt_secret or os.getenv("REELME_JWT_SECRET", "").encode("utf-8")
    if len(secret) < 16:
        raise ValueError("Gateway jwt_secret must be >= 16 bytes (set REELME_JWT_SECRET)")

    wired_companion = companion or CompanionRuntime()
    wired_stt = stt_client or create_stt_client_from_env()

    runtime = GatewayRuntime(
        jwt_secret=secret,
        leases=ControlLeaseManager(),
        replay=ReplayGuard(),
        rate_limit=RateLimiter(max_requests=rate_limit_per_s, window_s=1.0),
        preflight=PreflightGate(),
        signaling=WebRtcSignalingHub(),
        companion=wired_companion,
        stt_client=wired_stt,
    )

    app = FastAPI(title="drone-reel-me Real-Time Gateway", version="1.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(allowed_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def _cap_payload_size(request: Request, call_next: Any) -> Any:
        runtime.requests_total += 1
        content_len = request.headers.get("content-length")
        if content_len and int(content_len) > MAX_PAYLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Payload exceeds max allowed size")
        return await call_next(request)

    def _auth(authorization: str | None) -> Any:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing Bearer token")
        try:
            claims = verify_jwt(authorization[7:], runtime.jwt_secret)
        except AuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        if not runtime.rate_limit.allow(claims.sub):
            raise HTTPException(status_code=429, detail="Rate limit exceeded")
        return claims

    @app.get("/v1/healthz")
    async def healthz() -> dict[str, object]:
        ok, tampered_seq = runtime.companion.ledger.verify_integrity()
        return {
            "status": "ok" if ok else "degraded",
            "black_box_integrity_ok": ok,
            "tampered_seq_id": tampered_seq,
            "armed": runtime.armed,
            "prompts_processed": runtime.companion.prompts_processed,
        }

    @app.get("/v1/metrics", response_class=PlainTextResponse)
    async def metrics() -> str:
        ok, _ = runtime.companion.ledger.verify_integrity()
        return "\n".join(
            [
                "# HELP reelme_gateway_requests_total Total HTTP requests served.",
                "# TYPE reelme_gateway_requests_total counter",
                f"reelme_gateway_requests_total {runtime.requests_total}",
                "# HELP reelme_black_box_integrity_ok 1 when hash-chained ledger verifies cleanly.",
                "# TYPE reelme_black_box_integrity_ok gauge",
                f"reelme_black_box_integrity_ok {1 if ok else 0}",
                "# HELP reelme_prompts_processed_total Total AI prompts routed through guardrails.",
                "# TYPE reelme_prompts_processed_total counter",
                f"reelme_prompts_processed_total {runtime.companion.prompts_processed}",
                "# HELP reelme_prompts_blocked_total Prompts blocked by injection or guardrail rejection.",
                "# TYPE reelme_prompts_blocked_total counter",
                f"reelme_prompts_blocked_total {runtime.companion.prompts_blocked}",
                "",
            ]
        )

    @app.post("/v1/auth/lease")
    async def acquire_lease(body: LeaseRequest, authorization: str | None = Header(default=None)) -> dict[str, object]:
        claims = _auth(authorization)
        try:
            lease = runtime.leases.acquire(claims, force_takeover=body.force_takeover)
        except AuthError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {
            "pilot_lease_id": lease.pilot_lease_id,
            "epoch": lease.epoch,
            "holder_user_id": lease.holder_user_id,
        }

    @app.post("/v1/preflight/submit")
    async def submit_preflight(
        body: PreflightSubmission, authorization: str | None = Header(default=None)
    ) -> dict[str, object]:
        claims = _auth(authorization)
        att = runtime.preflight.evaluate(body, now_utc_ns=time.time_ns())
        runtime.companion.ledger.append(
            mission_id=runtime.companion.context.mission_id,
            correlation_id=runtime.companion.context.correlation_id,
            stage="PREFLIGHT_SUBMIT",
            actor_id=claims.sub,
            payload={"passed": att.passed, "status": att.summary_card_status, "digest": att.digest_sha256},
        )
        return {
            "attestation_id": att.attestation_id,
            "passed": att.passed,
            "summary_card_status": att.summary_card_status,
            "summary_message": att.summary_message,
            "blocking_items": list(att.blocking_items),
            "digest_sha256": att.digest_sha256,
        }

    @app.post("/v1/arm")
    async def arm_aircraft(authorization: str | None = Header(default=None)) -> dict[str, object]:
        claims = _auth(authorization)
        if claims.role not in (Role.PILOT, Role.SAFETY_SUPERVISOR, Role.ADMIN):
            raise HTTPException(status_code=403, detail="Insufficient role to arm")
        try:
            att = runtime.preflight.require_cleared_for_arm()
        except PermissionError as exc:
            raise HTTPException(status_code=412, detail=str(exc)) from exc
        runtime.armed = True
        runtime.companion.armed = True
        runtime.companion.ledger.append(
            mission_id=runtime.companion.context.mission_id,
            correlation_id=runtime.companion.context.correlation_id,
            stage="AIRCRAFT_ARMED",
            actor_id=claims.sub,
            payload={"attestation_id": att.attestation_id},
        )
        return {"armed": True, "attestation_id": att.attestation_id}

    @app.post("/v1/subject/select")
    async def select_subject(
        body: SubjectSelection, authorization: str | None = Header(default=None)
    ) -> dict[str, object]:
        _auth(authorization)
        runtime.selected_subject = body
        return {"accepted": True, "track_id": body.track_id}

    @app.post("/v1/agent/prompt")
    async def agent_prompt(
        body: PromptRequest, authorization: str | None = Header(default=None)
    ) -> dict[str, object]:
        claims = _auth(authorization)
        res = await runtime.companion.submit_prompt(
            prompt=body.prompt,
            actor_id=claims.sub,
            tenant_id=claims.tenant_id,
        )
        return {
            "accepted": not res.injection_blocked,
            "plan_id": res.plan_id,
            "decision_status": res.decision_status,
            "operator_message": res.operator_message,
            "injection_blocked": res.injection_blocked,
            "provider_name": res.provider_name,
            "sanitized_length": len(body.prompt),
            "policy_hash": res.policy_hash,
            "black_box_seq_id": res.black_box_seq_id,
            "audit_integrity_ok": res.audit_integrity_ok,
            "status": "REJECTED_BY_GUARDRAILS" if res.injection_blocked else "GUARDRAIL_NEGOTIATED",
        }

    @app.post("/v1/stt/transcribe")
    async def stt_transcribe(
        body: SttRequest, authorization: str | None = Header(default=None)
    ) -> dict[str, object]:
        _auth(authorization)
        stt = await runtime.stt_client.transcribe(audio_b64=body.audio_b64, language=body.language)
        return {
            "engine": stt.engine,
            "language": stt.language,
            "transcript": stt.transcript,
            "available": stt.available,
            "bytes_received": stt.bytes_received,
        }

    @app.post("/v1/plan/control")
    async def plan_control(
        body: PlanControlRequest, authorization: str | None = Header(default=None)
    ) -> dict[str, object]:
        claims = _auth(authorization)
        allowed = {"pause", "resume", "skip_step", "retry_shot", "stop_recording", "abort_salvage"}
        if body.action not in allowed:
            raise HTTPException(status_code=400, detail=f"Unsupported plan control action: {body.action}")
        active_mode = await runtime.companion.apply_plan_control(body.action, claims.sub)
        runtime.last_plan_action = body.action
        return {"action": body.action, "status": "APPLIED", "active_mode": active_mode.value}

    @app.websocket("/v1/ws/control")
    async def ws_control(ws: WebSocket) -> None:
        token = ws.query_params.get("token", "")
        try:
            claims = verify_jwt(token, runtime.jwt_secret)
        except AuthError:
            await ws.close(code=1008)
            return
        await ws.accept()
        try:
            while True:
                msg = await ws.receive_json()
                runtime.leases.validate_holder(
                    claims.sub, str(msg.get("pilot_lease_id", "")), int(msg.get("epoch", -1))
                )
                runtime.replay.check(
                    claims.sub, int(msg.get("seq_num", -1)), str(msg.get("nonce", ""))
                )
                runtime.last_heartbeat_ns = time.monotonic_ns()
                await ws.send_json({"ack_seq": int(msg["seq_num"]), "recv_ns": runtime.last_heartbeat_ns})
        except AuthError as exc:
            await ws.send_json({"error": str(exc)})
            await ws.close(code=1008)
        except WebSocketDisconnect:
            return

    @app.websocket("/v1/ws/telemetry")
    async def ws_telemetry(ws: WebSocket) -> None:
        token = ws.query_params.get("token", "")
        try:
            verify_jwt(token, runtime.jwt_secret)
        except AuthError:
            await ws.close(code=1008)
            return
        await ws.accept()
        frame = await runtime.companion.current_telemetry()
        await ws.send_json(frame.model_dump(mode="json"))
        await ws.close(code=1000)

    @app.websocket("/v1/ws/signaling")
    async def ws_signaling(ws: WebSocket) -> None:
        token = ws.query_params.get("token", "")
        try:
            claims = verify_jwt(token, runtime.jwt_secret)
        except AuthError:
            await ws.close(code=1008)
            return
        await ws.accept()
        msg = await ws.receive_json()
        try:
            reply = runtime.signaling.handle_signal(claims.sub, msg)
        except ValueError as exc:
            await ws.send_json({"error": str(exc)})
            await ws.close(code=1003)
            return
        await ws.send_json(reply)
        await ws.close(code=1000)

    return app, runtime
