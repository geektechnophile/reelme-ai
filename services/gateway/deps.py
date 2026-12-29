"""FastAPI dependencies: runtime access and the authenticated-claims contract.

Authentication, rate limiting and the failure metrics live here (not in the route bodies)
so every endpoint gets identical enforcement and routers stay thin.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Header, Request, WebSocket

from services.gateway.auth import AuthError, JwtClaims, Role, verify_jwt
from services.gateway.state import GatewayRuntime
from services.platform.errors import ForbiddenError, RateLimitedError, UnauthorizedError

_BEARER_PREFIX = "Bearer "


def get_runtime(request: Request) -> GatewayRuntime:
    runtime: GatewayRuntime | None = getattr(request.app.state, "runtime", None)
    if runtime is None:  # pragma: no cover - wiring bug, never reachable via the factory
        raise RuntimeError("Gateway runtime is not attached to the application state")
    return runtime


def get_ws_runtime(ws: WebSocket) -> GatewayRuntime:
    runtime: GatewayRuntime | None = getattr(ws.app.state, "runtime", None)
    if runtime is None:  # pragma: no cover - wiring bug
        raise RuntimeError("Gateway runtime is not attached to the application state")
    return runtime


def bearer_token(authorization: str | None) -> str:
    """Extract a bearer token, or raise the canonical 401 problem."""
    if not authorization or not authorization.startswith(_BEARER_PREFIX):
        raise UnauthorizedError("Missing Bearer token")
    token = authorization[len(_BEARER_PREFIX) :].strip()
    if not token:
        raise UnauthorizedError("Missing Bearer token")
    return token


def claims_from_token(runtime: GatewayRuntime, token: str) -> JwtClaims:
    """Verify a token and apply the per-caller rate limit."""
    try:
        claims = verify_jwt(
            token,
            runtime.jwt_secret,
            leeway_s=runtime.settings.jwt_leeway_s,
            max_ttl_s=runtime.settings.jwt_max_ttl_s,
            max_token_bytes=runtime.settings.jwt_max_token_bytes,
        )
    except AuthError as exc:
        runtime.metrics.auth_failures_total.inc()
        raise UnauthorizedError(str(exc)) from exc
    if not runtime.rate_limit.allow(claims.sub):
        runtime.metrics.rate_limited_total.inc()
        raise RateLimitedError("Rate limit exceeded", retry_after_s=1)
    return claims


def authenticate(
    runtime: Annotated[GatewayRuntime, Depends(get_runtime)],
    authorization: Annotated[str | None, Header()] = None,
) -> JwtClaims:
    """Dependency: resolve the caller's claims or fail with 401/429."""
    return claims_from_token(runtime, bearer_token(authorization))


Claims = Annotated[JwtClaims, Depends(authenticate)]
Runtime = Annotated[GatewayRuntime, Depends(get_runtime)]


def require_roles(*roles: Role) -> Callable[[JwtClaims], JwtClaims]:
    """Build a dependency that additionally enforces RBAC."""

    def _dependency(claims: Claims) -> JwtClaims:
        if claims.role not in roles:
            raise ForbiddenError("Insufficient role for this operation")
        return claims

    return _dependency


def websocket_token(ws: WebSocket) -> str:
    """Resolve a WebSocket credential from the header, subprotocol or query string.

    The query-string form is retained for compatibility with the shipped cockpit client
    but is the weakest option (proxies tend to log URLs); the header form is preferred and
    access logging redacts query values regardless.
    """
    authorization = ws.headers.get("authorization")
    if authorization and authorization.startswith(_BEARER_PREFIX):
        return authorization[len(_BEARER_PREFIX) :].strip()
    protocol = ws.headers.get("sec-websocket-protocol", "")
    for part in (p.strip() for p in protocol.split(",")):
        if part.startswith("bearer."):
            return part[len("bearer.") :]
    return ws.query_params.get("token", "").strip()
