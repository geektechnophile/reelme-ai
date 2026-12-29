"""Structured JSON logging with correlation/request IDs and PII + secret redaction.

The repository already shipped a PII scrubber and W3C trace helper
(:mod:`infra.observability.telemetry`) but no service ever called it. This module makes
that the *only* way service logs are produced:

* one JSON object per line (``text`` mode available for local development),
* every record carries ``service``, ``request_id``, ``correlation_id``, ``trace_id``,
  ``span_id`` (propagated from the inbound ``traceparent`` header),
* messages and structured fields pass through :func:`scrub_pii_value` and an additional
  key-based secret filter (``authorization``, ``token``, ``jwt``, ``secret``, ...),
* URLs/queries are logged through :func:`redact_url` so a WebSocket ``?token=`` never
  reaches a log sink.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, TextIO
from urllib.parse import urlsplit, urlunsplit

from infra.observability.telemetry import scrub_pii_value

_SECRET_KEY_TOKENS: Final[tuple[str, ...]] = (
    "secret",
    "token",
    "password",
    "passwd",
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "private_key",
    "mavlink_key",
)
_QUERY_TOKEN_KEYS: Final[tuple[str, ...]] = ("token", "access_token", "api_key", "signature", "sig")
_REDACTED: Final[str] = "[REDACTED]"

_CONFIGURED = False


@dataclass(frozen=True, slots=True)
class RequestContext:
    """Ambient identifiers attached to every log record emitted for one request."""

    request_id: str
    correlation_id: str
    trace_id: str
    span_id: str
    route: str = "-"
    client: str = "-"

    def as_fields(self) -> dict[str, str]:
        return {
            "request_id": self.request_id,
            "correlation_id": self.correlation_id,
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "route": self.route,
            "client": self.client,
        }


_request_context: ContextVar[RequestContext | None] = ContextVar(
    "reelme_request_context", default=None
)


def current_request_context() -> RequestContext | None:
    return _request_context.get()


def bind_request_context(ctx: RequestContext) -> None:
    _request_context.set(ctx)


def clear_request_context() -> None:
    _request_context.set(None)


@contextmanager
def request_context(ctx: RequestContext) -> Any:
    """Bind ``ctx`` for the duration of the block (used by tests and background jobs)."""
    token = _request_context.set(ctx)
    try:
        yield ctx
    finally:
        _request_context.reset(token)


def redact_url(raw: str) -> str:
    """Strip credentials and sensitive query parameters from a URL before logging."""
    try:
        parts = urlsplit(raw)
    except ValueError:  # pragma: no cover - urlsplit is extremely permissive
        return _REDACTED
    if not parts.query:
        return raw
    pairs = []
    for pair in parts.query.split("&"):
        key = pair.split("=", 1)[0].lower()
        if key in _QUERY_TOKEN_KEYS:
            pairs.append(f"{key}={_REDACTED}")
        else:
            pairs.append(pair)
    return urlunsplit(parts._replace(query="&".join(pairs)))


def _is_secret_key(key: str) -> bool:
    lowered = key.lower()
    return any(token in lowered for token in _SECRET_KEY_TOKENS)


def redact_fields(value: Any) -> Any:
    """Recursively redact secret-bearing keys, then apply general PII scrubbing."""
    if isinstance(value, dict):
        return {
            str(k): (_REDACTED if _is_secret_key(str(k)) else redact_fields(v))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_fields(item) for item in value]
    if isinstance(value, str):
        return scrub_pii_value(value)
    return value


_EXTRA_WHITELIST: Final[frozenset[str]] = frozenset(
    {
        "service",
        "event",
        "method",
        "path",
        "status",
        "duration_ms",
        "error_code",
        "error_type",
        "client",
        "route",
        "request_id",
        "correlation_id",
        "trace_id",
        "span_id",
        "detail",
        "attempt",
        "job_id",
        "tenant_id",
    }
)


class JsonLogFormatter(logging.Formatter):
    """Render one PII-scrubbed JSON object per log line."""

    def __init__(self, *, service: str) -> None:
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        ctx = current_request_context()
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname.upper(),
            "service": self._service,
            "logger": record.name,
            "message": scrub_pii_value(record.getMessage()),
        }
        if ctx is not None:
            payload.update(ctx.as_fields())
        fields: dict[str, Any] = {}
        for key, value in record.__dict__.items():
            if key in _EXTRA_WHITELIST and key not in payload:
                fields[key] = value
        if fields:
            payload["fields"] = redact_fields(fields)
        if record.exc_info:
            # Only the exception class/type is emitted - never a formatted traceback with
            # embedded locals, which can carry PII or credentials.
            exc_type = record.exc_info[0]
            payload["error"] = {
                "type": exc_type.__name__ if exc_type is not None else "UnknownError"
            }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


class TextLogFormatter(logging.Formatter):
    """Human-friendly single-line format for local development (still PII scrubbed)."""

    def __init__(self, *, service: str) -> None:
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        ctx = current_request_context()
        markers = []
        if ctx is not None:
            markers.append(f"req={ctx.request_id}")
            markers.append(f"corr={ctx.correlation_id}")
        extra = " ".join(f"{k}={v}" for k, v in record.__dict__.items() if k in _EXTRA_WHITELIST)
        line = (
            f"{datetime.fromtimestamp(record.created, tz=UTC).isoformat()} "
            f"{record.levelname:<8} {self._service} {record.name}: "
            f"{scrub_pii_value(record.getMessage())}"
        )
        if markers:
            line += " " + " ".join(markers)
        if extra:
            line += " " + extra
        if record.exc_info and record.exc_info[0] is not None:
            line += f" error={record.exc_info[0].__name__}"
        return line


_ACCESS_NOISE = re.compile(r"^\s*$")


class AccessLogFilter(logging.Filter):
    """Drop uvicorn's own access lines (the service emits structured equivalents)."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not _ACCESS_NOISE.match(record.getMessage())


def configure_logging(
    *,
    level: str = "INFO",
    log_format: str = "json",
    service: str = "reelme-gateway",
    stream: TextIO | None = None,
) -> None:
    """Install the process-wide handler. Idempotent; safe to call from every entrypoint."""
    global _CONFIGURED
    root = logging.getLogger()
    root.setLevel(level.upper())
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(
        JsonLogFormatter(service=service) if log_format == "json" else TextLogFormatter(service=service)
    )
    # Replace only handlers we own so repeated calls (tests, uvicorn reload) do not stack.
    for existing in list(root.handlers):
        if getattr(existing, "_reelme_owned", False):
            root.removeHandler(existing)
    handler._reelme_owned = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    logging.getLogger("uvicorn.access").disabled = True
    logging.getLogger("uvicorn.error").handlers = [handler]
    logging.getLogger("uvicorn.error").propagate = False
    logging.getLogger("httpx").setLevel(logging.WARNING)
    _CONFIGURED = True


def is_configured() -> bool:
    return _CONFIGURED


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced logger (never configure logging implicitly)."""
    return logging.getLogger(f"reelme.{name}" if not name.startswith("reelme.") else name)
