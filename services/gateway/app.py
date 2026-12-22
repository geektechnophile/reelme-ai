"""Hardened FastAPI /v1/ Real-Time Gateway (S8-T1 / S8-T2 / S8-T4)."""

import hashlib
import os
import time
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from drone_contracts import (
    ActivityProfile,
    AltitudeDatum,
    ArbiterMode,
    ClockSource,
    CoordinateFrame,
    DualTimestamp,
    ExecutionContext,
    HealthStatus,
    RemoteIdStatus,
    SafetyProfile,
    SubjectSelection,
    TelemetryFrame,
)
from drone_contracts.telemetry import AcousticQuietProfile
from services.gateway.auth import (
    AuthError,
    ControlLeaseManager,
    RateLimiter,
    ReplayGuard,
    Role,
    verify_jwt,
)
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
    last_heartbeat_ns: int = 0
    armed: bool = False
    selected_subject: SubjectSelection | None = None
    last_plan_action: str | None = None


def _default_telemetry() -> TelemetryFrame:
    mono = time.monotonic_ns()
    return TelemetryFrame(
        timestamp=DualTimestamp(
            monotonic_ns=mono,
            utc_wall_ns=time.time_ns(),
            clock_source=ClockSource.FC_SYNC,
            clock_uncertainty_ms=1.0,
        ),
        context=ExecutionContext(
            tenant_id="tnt_gw",
            org_id="org_gw",
            user_id="usr_gw",
            drone_id="drn_gw",
            session_id="ses_gw",
            mission_id="msn_gw",
            command_id="cmd_gw",
            correlation_id="cor_gw",
        ),
        frame_id=CoordinateFrame.WORLD_NED,
        lat_deg=13.6288,
        lon_deg=79.4192,
        alt_m=170.0,
        alt_datum=AltitudeDatum.AMSL_WGS84,
        agl_m=10.0,
        vx_mps=0.0,
        vy_mps=0.0,
        vz_mps=0.0,
        roll_deg=0.0,
        pitch_deg=0.0,
        yaw_deg=0.0,
        armed=False,
        battery_pct=88.0,
        battery_voltage_v=15.9,
        battery_cell_voltages_v=[3.98, 3.98, 3.98, 3.97],
        battery_current_a=6.0,
        battery_temp_c=27.0,
        battery_soh_pct=98.0,
        energy_remaining_wh=58.0,
        gps_fix_type=3,
        satellites=14,
        hdop=0.8,
        ekf_variance=0.02,
        vio_confidence=0.92,
        imu_health=HealthStatus.HEALTHY,
        compass_health=HealthStatus.HEALTHY,
        rc_rssi_pct=92.0,
        beacon_rssi_dbm=-58.0,
        link_quality_pct=98.0,
        wind_est_vx_vy_mps=(1.0, 0.5),
        free_storage_mb=24000,
        remote_id_status=RemoteIdStatus.OK,
        sensor_health={"fc": HealthStatus.HEALTHY},
        active_mode=ArbiterMode.IDLE,
    )


def _default_policy() -> SafetyProfile:
    return SafetyProfile(
        profile_id="gateway_default",
        activity_profile=ActivityProfile.CASUAL,
        max_speed_mps=6.0,
        max_alt_agl_m=40.0,
        min_safe_alt_agl_m=1.5,
        max_tilt_deg=35.0,
        max_descent_rate_mps=6.0,
        max_wind_mps=10.0,
        min_clearance_m=2.0,
        hard_stop_clearance_m=1.0,
        min_cell_voltage_v=3.45,
        reserve_energy_wh=10.0,
        min_gps_fix=3,
        min_sats=8,
        max_hdop=2.0,
        manual_heartbeat_timeout_ms=1500,
        link_loss_hover_wait_s=5.0,
        command_ttl_ms=250,
        telemetry_stale_ms=500,
        min_free_storage_mb=2048,
        vlos_max_range_m=300.0,
        allow_crowd_overflight=False,
        bystander_blur_mandatory=True,
        acoustic_quiet_profile=AcousticQuietProfile(enabled=False, max_tip_speed_ratio=0.9, min_standoff_m=5.0),
        retention_ttl_days=30,
    )


def create_gateway_app(
    *,
    jwt_secret: bytes | None = None,
    allowed_origins: tuple[str, ...] = ("https://cockpit.reelme.local",),
    rate_limit_per_s: int = 40,
) -> tuple[FastAPI, GatewayRuntime]:
    secret = jwt_secret or os.getenv("REELME_JWT_SECRET", "").encode("utf-8")
    if len(secret) < 16:
        raise ValueError("Gateway jwt_secret must be >= 16 bytes (set REELME_JWT_SECRET)")

    runtime = GatewayRuntime(
        jwt_secret=secret,
        leases=ControlLeaseManager(),
        replay=ReplayGuard(),
        rate_limit=RateLimiter(max_requests=rate_limit_per_s, window_s=1.0),
        preflight=PreflightGate(),
        signaling=WebRtcSignalingHub(),
    )

    app = FastAPI(title="drone-reel-me Real-Time Gateway", version="1.0.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(allowed_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def _cap_payload_size(request: Request, call_next: Any) -> Any:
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
        _auth(authorization)
        att = runtime.preflight.evaluate(body, now_utc_ns=time.time_ns())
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
        _auth(authorization)
        policy_hash = "sha256:" + hashlib.sha256(_default_policy().model_dump_json().encode()).hexdigest()
        return {
            "accepted": True,
            "sanitized_length": len(body.prompt),
            "policy_hash": policy_hash,
            "status": "QUEUED_FOR_GUARDRAIL_NEGOTIATION",
        }

    @app.post("/v1/stt/transcribe")
    async def stt_transcribe(
        body: SttRequest, authorization: str | None = Header(default=None)
    ) -> dict[str, object]:
        _auth(authorization)
        return {
            "engine": "whisper_fallback_stub",
            "language": body.language,
            "transcript": "",
            "bytes_received": len(body.audio_b64),
        }

    @app.post("/v1/plan/control")
    async def plan_control(
        body: PlanControlRequest, authorization: str | None = Header(default=None)
    ) -> dict[str, object]:
        _auth(authorization)
        allowed = {"pause", "resume", "skip_step", "retry_shot", "stop_recording", "abort_salvage"}
        if body.action not in allowed:
            raise HTTPException(status_code=400, detail=f"Unsupported plan control action: {body.action}")
        runtime.last_plan_action = body.action
        return {"action": body.action, "status": "APPLIED"}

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
        frame = _default_telemetry().model_copy(update={"armed": runtime.armed})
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
