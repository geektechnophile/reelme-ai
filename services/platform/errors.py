"""RFC 9457 (Problem Details for HTTP APIs) error contract with zero internal leakage.

Before this module, error surfaces were inconsistent: ``HTTPException(detail=str(...))``
in route handlers, FastAPI's default ``{"detail": [...]}`` for validation failures, plain
``{"error": ...}`` on WebSockets, and Starlette's plain-text 500 for anything unhandled.
Two routes could return a 403 with unrelated body shapes, and an unexpected exception
leaked its message straight to the client.

Every HTTP error now renders as ``application/problem+json``::

    {
      "type": "urn:reelme:error:unauthorized",
      "title": "Unauthorized",
      "status": 401,
      "detail": "Missing Bearer token",
      "instance": "/v1/arm",
      "code": "unauthorized",
      "correlation_id": "…",
      "trace_id": "…",
      "errors": [{"loc": ["body", "prompt"], "msg": "Field required", "type": "missing"}]
    }

``detail`` is retained (and mirrors the previous bodies) for backward compatibility with
existing cockpit clients. A 5xx never contains an exception message, traceback, file path
or any other internal detail: only the correlation ID the operator can quote to support.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from services.platform.logging import current_request_context, get_logger

PROBLEM_CONTENT_TYPE: Final[str] = "application/problem+json"
GENERIC_INTERNAL_DETAIL: Final[str] = (
    "An unexpected internal error occurred. Quote the correlation_id to support."
)
_MAX_VALIDATION_ERRORS: Final[int] = 20

_DEFAULT_TITLES: Final[Mapping[int, str]] = {
    400: "Bad Request",
    401: "Unauthorized",
    402: "Payment Required",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    406: "Not Acceptable",
    408: "Request Timeout",
    409: "Conflict",
    410: "Gone",
    412: "Precondition Failed",
    413: "Content Too Large",
    415: "Unsupported Media Type",
    422: "Unprocessable Content",
    429: "Too Many Requests",
    500: "Internal Server Error",
    501: "Not Implemented",
    502: "Bad Gateway",
    503: "Service Unavailable",
    504: "Gateway Timeout",
}

_DEFAULT_CODES: Final[Mapping[int, str]] = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    408: "request_timeout",
    409: "conflict",
    412: "precondition_failed",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "validation_error",
    429: "rate_limited",
    500: "internal_error",
    501: "not_implemented",
    502: "upstream_error",
    503: "service_unavailable",
    504: "upstream_timeout",
}

_log = get_logger("errors")


def _type_uri(code: str) -> str:
    return f"urn:reelme:error:{code}"


@dataclass(frozen=True, slots=True)
class ProblemDetail:
    """Typed representation of an RFC 9457 problem document."""

    status: int
    code: str
    detail: str
    title: str | None = None
    errors: tuple[Mapping[str, Any], ...] = ()
    headers: Mapping[str, str] = field(default_factory=dict)

    @property
    def resolved_title(self) -> str:
        return self.title or _DEFAULT_TITLES.get(self.status, "Error")

    def to_payload(self, *, instance: str | None = None) -> dict[str, Any]:
        ctx = current_request_context()
        payload: dict[str, Any] = {
            "type": _type_uri(self.code),
            "title": self.resolved_title,
            "status": self.status,
            "detail": self.detail,
            "code": self.code,
        }
        if instance is not None:
            payload["instance"] = instance
        if ctx is not None:
            payload["correlation_id"] = ctx.correlation_id
            payload["trace_id"] = ctx.trace_id
        if self.errors:
            payload["errors"] = list(self.errors)
        return {key: value for key, value in payload.items() if value is not None}

    def to_response(self, *, instance: str | None = None) -> JSONResponse:
        headers = {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            **{str(k): str(v) for k, v in self.headers.items()},
        }
        ctx = current_request_context()
        if ctx is not None:
            headers.setdefault("X-Request-ID", ctx.request_id)
            headers.setdefault("X-Correlation-ID", ctx.correlation_id)
        return JSONResponse(
            status_code=self.status,
            content=self.to_payload(instance=instance),
            media_type=PROBLEM_CONTENT_TYPE,
            headers=headers,
        )


class AppError(Exception):
    """Base class for expected, client-visible failures."""

    status: int = 500
    code: str = "internal_error"
    title: str | None = None

    def __init__(
        self,
        detail: str,
        *,
        errors: tuple[Mapping[str, Any], ...] = (),
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.errors = errors
        self.headers: Mapping[str, str] = dict(headers or {})

    def to_problem(self) -> ProblemDetail:
        return ProblemDetail(
            status=self.status,
            code=self.code,
            detail=self.detail,
            title=self.title,
            errors=self.errors,
            headers=self.headers,
        )


class BadRequestError(AppError):
    status = 400
    code = "bad_request"


class UnauthorizedError(AppError):
    status = 401
    code = "unauthorized"


class ForbiddenError(AppError):
    status = 403
    code = "forbidden"


class NotFoundError(AppError):
    status = 404
    code = "not_found"


class ConflictError(AppError):
    status = 409
    code = "conflict"


class PreconditionFailedError(AppError):
    status = 412
    code = "precondition_failed"


class PayloadTooLargeError(AppError):
    status = 413
    code = "payload_too_large"


class ValidationFailedError(AppError):
    status = 422
    code = "validation_error"


class RateLimitedError(AppError):
    status = 429
    code = "rate_limited"

    def __init__(self, detail: str, *, retry_after_s: int = 1) -> None:
        super().__init__(detail, headers={"Retry-After": str(max(1, retry_after_s))})


class UpstreamUnavailableError(AppError):
    status = 502
    code = "upstream_error"


class UpstreamTimeoutError(AppError):
    status = 504
    code = "upstream_timeout"


class ServiceUnavailableError(AppError):
    status = 503
    code = "service_unavailable"


class CircuitOpenError(ServiceUnavailableError):
    def __init__(self, upstream: str, *, retry_after_s: int = 5) -> None:
        super().__init__(
            f"Upstream '{upstream}' temporarily unavailable (circuit open)",
            headers={"Retry-After": str(max(1, retry_after_s))},
        )


def _is_server_error(status: int) -> bool:
    return status >= 500


def _sanitize_validation_errors(
    exc: RequestValidationError,
) -> tuple[Mapping[str, Any], ...]:
    sanitized: list[Mapping[str, Any]] = []
    for error in exc.errors()[:_MAX_VALIDATION_ERRORS]:
        sanitized.append(
            {
                "loc": [str(part) for part in error.get("loc", ())],
                "msg": str(error.get("msg", "invalid value")),
                "type": str(error.get("type", "value_error")),
            }
        )
    return tuple(sanitized)


def _instance_of(request: Request) -> str:
    return request.url.path


def install_exception_handlers(app: FastAPI) -> None:
    """Register the problem-details handlers on ``app``.

    Order matters: ``RequestValidationError`` and ``StarletteHTTPException`` are more
    specific than ``Exception``; FastAPI dispatches by exact class lookup up the MRO, so
    all three are required.
    """

    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        problem = exc.to_problem()
        log = _log.error if _is_server_error(problem.status) else _log.warning
        log(
            "request_failed",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": problem.status,
                "error_code": problem.code,
            },
        )
        return problem.to_response(instance=_instance_of(request))

    @app.exception_handler(RequestValidationError)
    async def _handle_validation(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = _sanitize_validation_errors(exc)
        problem = ProblemDetail(
            status=422,
            code="validation_error",
            detail=f"Request validation failed ({len(errors)} issue(s))",
            errors=errors,
        )
        _log.warning(
            "request_validation_failed",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": 422,
                "error_code": "validation_error",
            },
        )
        return problem.to_response(instance=_instance_of(request))

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        status = exc.status_code
        code = _DEFAULT_CODES.get(status, f"http_{status}")
        raw_detail = exc.detail if isinstance(exc.detail, str) else None
        # A 5xx raised via HTTPException must not echo internal text either.
        detail = (
            raw_detail
            if raw_detail is not None and not _is_server_error(status)
            else GENERIC_INTERNAL_DETAIL
        )
        headers = dict(exc.headers or {})
        problem = ProblemDetail(status=status, code=code, detail=detail, headers=headers)
        if _is_server_error(status):
            _log.error(
                "http_exception",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": status,
                    "error_code": code,
                },
            )
        return problem.to_response(instance=_instance_of(request))

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        ctx = current_request_context()
        _log.error(
            "unhandled_exception",
            exc_info=exc,
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": 500,
                "error_code": "internal_error",
                "error_type": type(exc).__name__,
                "request_id": ctx.request_id if ctx else None,
            },
        )
        problem = ProblemDetail(
            status=500,
            code="internal_error",
            detail=GENERIC_INTERNAL_DETAIL,
        )
        return problem.to_response(instance=_instance_of(request))


def http_error(status: int, detail: str) -> HTTPException:
    """Build an ``HTTPException`` whose body the installer renders as a problem document."""
    return HTTPException(status_code=status, detail=detail)
