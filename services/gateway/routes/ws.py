"""WebSocket endpoints: control (leased/replay-guarded), telemetry and WebRTC signaling.

Hardening beyond the previous implementation:

* credentials accepted from ``Authorization``, ``Sec-WebSocket-Protocol: bearer.<jwt>`` or
  the legacy ``?token=`` query parameter (access logs redact query values),
* per-message size cap (1009), idle timeout (1001) and JSON validation (1003),
* failures are emitted as problem-shaped JSON (``error`` retains the legacy string),
* the connection gauge is always decremented, including on abnormal disconnects.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Final

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from services.gateway.auth import AuthError
from services.gateway.deps import claims_from_token, get_ws_runtime, websocket_token
from services.gateway.state import GatewayRuntime
from services.platform.errors import AppError, ValidationFailedError
from services.platform.logging import get_logger

router = APIRouter(tags=["websocket"])
_log = get_logger("gateway.ws")

_CLOSE_POLICY_VIOLATION: Final[int] = 1008
_CLOSE_UNSUPPORTED_DATA: Final[int] = 1003
_CLOSE_TOO_LARGE: Final[int] = 1009
_CLOSE_GOING_AWAY: Final[int] = 1001
_CLOSE_INTERNAL: Final[int] = 1011
_CLOSE_NORMAL: Final[int] = 1000


async def _authenticate(ws: WebSocket, runtime: GatewayRuntime) -> Any:
    token = websocket_token(ws)
    if not token:
        raise AuthError("Missing WebSocket credential")
    return claims_from_token(runtime, token)


async def _send_problem(ws: WebSocket, *, code: str, detail: str) -> None:
    await ws.send_json({"type": "problem", "code": code, "error": detail, "detail": detail})


@router.websocket("/v1/ws/control")
async def ws_control(ws: WebSocket) -> None:
    """Leased, replay-guarded manual control channel (seq_num + nonce fencing)."""
    runtime = get_ws_runtime(ws)
    try:
        claims = await _authenticate(ws, runtime)
    except AppError:
        await ws.close(code=_CLOSE_POLICY_VIOLATION)
        return
    await ws.accept()
    runtime.metrics.ws_connections.inc()
    idle_timeout = runtime.settings.ws_idle_timeout_s
    max_message = runtime.settings.ws_max_message_bytes
    try:
        while True:
            try:
                raw = await asyncio.wait_for(ws.receive_text(), timeout=idle_timeout)
            except TimeoutError:
                _log.info("ws_idle_timeout", extra={"event": "ws_idle_timeout"})
                await ws.close(code=_CLOSE_GOING_AWAY)
                return
            if len(raw.encode("utf-8")) > max_message:
                await ws.close(code=_CLOSE_TOO_LARGE)
                return
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                await _send_problem(ws, code="validation_error", detail="Malformed JSON frame")
                await ws.close(code=_CLOSE_UNSUPPORTED_DATA)
                return
            if not isinstance(message, dict):
                await _send_problem(ws, code="validation_error", detail="Frame must be an object")
                await ws.close(code=_CLOSE_UNSUPPORTED_DATA)
                return
            try:
                pilot_lease_id = str(message["pilot_lease_id"])
                epoch = int(message["epoch"])
                seq_num = int(message["seq_num"])
                nonce = str(message["nonce"])
            except (KeyError, TypeError, ValueError):
                await _send_problem(
                    ws,
                    code="validation_error",
                    detail="pilot_lease_id, epoch, seq_num and nonce are required",
                )
                await ws.close(code=_CLOSE_UNSUPPORTED_DATA)
                return

            received_ns = time.monotonic_ns()
            try:
                runtime.leases.validate_holder(claims.sub, pilot_lease_id, epoch)
                runtime.replay.check(claims.sub, seq_num, nonce)
            except AuthError as exc:
                await _send_problem(ws, code="unauthorized", detail=str(exc))
                await ws.close(code=_CLOSE_POLICY_VIOLATION)
                return
            runtime.last_heartbeat_ns = received_ns
            sent_ns = time.monotonic_ns()
            runtime.metrics.control_rtt_ms.observe((sent_ns - received_ns) / 1_000_000.0)
            await ws.send_json({"ack_seq": seq_num, "recv_ns": received_ns})
    except WebSocketDisconnect:
        return
    finally:
        runtime.metrics.ws_connections.dec()


@router.websocket("/v1/ws/telemetry")
async def ws_telemetry(ws: WebSocket) -> None:
    """Single-shot telemetry snapshot stream."""
    runtime = get_ws_runtime(ws)
    try:
        await _authenticate(ws, runtime)
    except AppError:
        await ws.close(code=_CLOSE_POLICY_VIOLATION)
        return
    await ws.accept()
    runtime.metrics.ws_connections.inc()
    try:
        frame = await runtime.companion.current_telemetry()
        await ws.send_json(frame.model_dump(mode="json"))
        await ws.close(code=_CLOSE_NORMAL)
    except (AppError, ValidationFailedError) as exc:
        await _send_problem(ws, code="telemetry_unavailable", detail=str(exc))
        await ws.close(code=_CLOSE_INTERNAL)
    except WebSocketDisconnect:
        return
    except Exception as exc:
        _log.error(
            "telemetry_stream_failed",
            exc_info=exc,
            extra={"event": "telemetry_stream_failed", "error_type": type(exc).__name__},
        )
        await ws.close(code=_CLOSE_INTERNAL)
    finally:
        runtime.metrics.ws_connections.dec()


@router.websocket("/v1/ws/signaling")
async def ws_signaling(ws: WebSocket) -> None:
    """WebRTC SDP/ICE offer-answer exchange (authenticated)."""
    runtime = get_ws_runtime(ws)
    try:
        claims = await _authenticate(ws, runtime)
    except AppError:
        await ws.close(code=_CLOSE_POLICY_VIOLATION)
        return
    await ws.accept()
    runtime.metrics.ws_connections.inc()
    try:
        raw = await asyncio.wait_for(
            ws.receive_text(), timeout=runtime.settings.ws_idle_timeout_s
        )
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            await _send_problem(ws, code="validation_error", detail="Malformed JSON frame")
            await ws.close(code=_CLOSE_UNSUPPORTED_DATA)
            return
        if not isinstance(message, dict):
            await _send_problem(ws, code="validation_error", detail="Frame must be an object")
            await ws.close(code=_CLOSE_UNSUPPORTED_DATA)
            return
        reply = runtime.signaling.handle_signal(claims.sub, message)
        await ws.send_json(reply)
        await ws.close(code=_CLOSE_NORMAL)
    except (ValidationFailedError, ValueError) as exc:
        await _send_problem(ws, code="validation_error", detail=str(exc))
        await ws.close(code=_CLOSE_UNSUPPORTED_DATA)
    except TimeoutError:
        await ws.close(code=_CLOSE_GOING_AWAY)
    except WebSocketDisconnect:
        return
    finally:
        runtime.metrics.ws_connections.dec()
