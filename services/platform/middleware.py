"""Pure-ASGI middleware: request context, structured access logs, body limits, timeouts.

These are deliberately *not* ``BaseHTTPMiddleware`` subclasses. Starlette's
``BaseHTTPMiddleware`` runs the downstream app in a separate task, which breaks context
propagation, and — crucially — an exception raised there is not handled by the app's
exception handlers (the original code raised ``HTTPException(413)`` from such a middleware
and produced an opaque 500 instead). Pure ASGI middleware has neither problem.

Middleware also guarantees that a client cannot make the server allocate unbounded memory:
the body is read with a hard cap and the connection is rejected with a 413 problem
document once the cap is exceeded.
"""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping, MutableMapping
from typing import Any, Final, Protocol

from infra.observability.telemetry import TraceContext

from services.platform.errors import PayloadTooLargeError, ProblemDetail
from services.platform.logging import (
    RequestContext,
    bind_request_context,
    clear_request_context,
    get_logger,
)

Message = MutableMapping[str, Any]
Scope = dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

_log = get_logger("http.access")

_REQUEST_ID_RE: Final = re.compile(r"^[A-Za-z0-9._:-]{8,64}$")
_REQUEST_ID_HEADER: Final[str] = "x-request-id"
_CORRELATION_HEADER: Final[str] = "x-correlation-id"

class RequestHooks(Protocol):
    """Observability hooks invoked around every HTTP request (metrics, tracing)."""

    def on_request_start(self) -> None: ...

    def on_request_end(
        self, *, method: str, route: str, status: int, duration_s: float
    ) -> None: ...


def _header(scope: Scope, name: str) -> str | None:
    raw_name = name.encode("latin-1")
    for key, value in scope.get("headers", []):
        if key.lower() == raw_name:
            return str(value.decode("latin-1"))
    return None


def _client_host(scope: Scope) -> str:
    client = scope.get("client")
    if not client:
        return "-"
    return str(client[0])


def _accepted_request_id(inbound: str | None) -> str:
    if inbound and _REQUEST_ID_RE.match(inbound):
        return inbound
    return uuid.uuid4().hex


def _trace_context(scope: Scope, *, correlation_id: str) -> TraceContext:
    traceparent = _header(scope, "traceparent")
    if traceparent:
        return TraceContext.from_traceparent(traceparent, correlation_id=correlation_id, mission_id="-")
    return TraceContext.new(correlation_id=correlation_id, mission_id="-")


class RequestContextMiddleware:
    """Attach request/correlation/trace identifiers, log access lines, record timing."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        hooks: RequestHooks | None = None,
        trusted_proxy_headers: bool = True,
    ) -> None:
        self.app = app
        self._hooks = hooks
        self._trusted_proxy_headers = trusted_proxy_headers

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        request_id = _accepted_request_id(
            _header(scope, _REQUEST_ID_HEADER) if self._trusted_proxy_headers else None
        )
        correlation_id = (
            _header(scope, _CORRELATION_HEADER) if self._trusted_proxy_headers else None
        ) or request_id
        trace = _trace_context(scope, correlation_id=correlation_id)
        ctx = RequestContext(
            request_id=request_id,
            correlation_id=correlation_id,
            trace_id=trace.trace_id,
            span_id=trace.span_id,
            route=scope.get("path", "-"),
            client=_client_host(scope),
        )
        bind_request_context(ctx)
        if self._hooks is not None:
            self._hooks.on_request_start()
        started = time.perf_counter()
        status_holder = {"status": 0}

        identity_headers = {
            b"x-request-id": request_id.encode("latin-1"),
            b"x-correlation-id": correlation_id.encode("latin-1"),
            b"traceparent": trace.to_traceparent().encode("latin-1"),
        }

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 0))
                status_holder["status"] = status_code
                # Single owner for identity headers: drop any that a handler already set
                # (error responses set them too) so they are never emitted twice.
                headers = [
                    (key, value)
                    for key, value in message.get("headers", [])
                    if key.lower() not in identity_headers
                ]
                headers.extend(identity_headers.items())
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration_s = time.perf_counter() - started
            route = scope.get("route")
            route_path = getattr(route, "path", None) or scope.get("path", "-")
            if self._hooks is not None and scope["type"] == "http":
                self._hooks.on_request_end(
                    method=str(scope.get("method", "GET")),
                    route=str(route_path),
                    status=status_holder["status"],
                    duration_s=duration_s,
                )
            _log.info(
                "request_completed",
                extra={
                    "event": "request_completed",
                    "method": scope.get("method", "WS"),
                    "path": str(route_path),
                    "status": status_holder["status"],
                    "duration_ms": round(duration_s * 1000.0, 3),
                    "client": ctx.client,
                    "route": str(route_path),
                },
            )
            clear_request_context()


class BodySizeLimitMiddleware:
    """Reject oversized request bodies early with an RFC 9457 413 problem document.

    Two independent guards are applied, because a hostile client controls both:

    * ``Content-Length`` (fast path, no body read), and
    * an actual byte counter while buffering the body (bounded by ``max_bytes`` + 1), which
      catches chunked requests that omit or lie about ``Content-Length``.
    """

    def __init__(self, app: ASGIApp, *, max_bytes: int, overrides: Mapping[str, int] | None = None) -> None:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        self.app = app
        self._max_bytes = max_bytes
        self._overrides = dict(overrides or {})

    def _limit_for(self, path: str) -> int:
        best = self._max_bytes
        for prefix, limit in self._overrides.items():
            if path.startswith(prefix):
                best = max(best, limit)
        return best

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = self._limit_for(scope.get("path", ""))
        declared = _header(scope, "content-length")
        if declared is not None:
            try:
                declared_len = int(declared)
            except ValueError:
                declared_len = None
            if declared_len is not None and declared_len > limit:
                await _reject_oversized(scope, receive, send, limit)
                return

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            body.extend(message.get("body", b""))
            if len(body) > limit:
                await _reject_oversized(scope, receive, send, limit)
                return
            if not message.get("more_body", False):
                break

        buffered = {"done": False}

        async def replay_receive() -> Message:
            if not buffered["done"]:
                buffered["done"] = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


async def _reject_oversized(scope: Scope, receive: Receive, send: Send, limit: int) -> None:
    problem = PayloadTooLargeError(
        f"Request body exceeds the {limit}-byte limit for this endpoint"
    ).to_problem()
    await problem.to_response(instance=scope.get("path"))(scope, receive, send)


class RequestTimeoutMiddleware:
    """Bound total handler time so one slow request cannot pin a worker forever."""

    def __init__(self, app: ASGIApp, *, timeout_s: float) -> None:
        if timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        self.app = app
        self._timeout_s = timeout_s

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started_response = {"value": False}

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                started_response["value"] = True
            await send(message)

        try:
            await asyncio.wait_for(
                self.app(scope, receive, send_wrapper), timeout=self._timeout_s
            )
        except TimeoutError:
            _log.warning(
                "request_timeout",
                extra={"event": "request_timeout", "error_code": "request_timeout"},
            )
            if not started_response["value"]:
                problem = ProblemDetail(
                    status=504,
                    code="request_timeout",
                    detail="The server did not finish handling this request in time",
                )
                await problem.to_response(instance=scope.get("path"))(scope, receive, send)
