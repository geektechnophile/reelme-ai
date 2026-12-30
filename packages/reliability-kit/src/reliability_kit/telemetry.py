"""PII-scrubbed structured JSON logging & W3C traceparent / correlation propagation (S14-T3-ST1/ST2)."""

from __future__ import annotations

import json
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?:\+?\d[\d\s\-]{7,}\d)")
_GPS_RE = re.compile(r"\b-?\d{1,3}\.\d{4,},\s*-?\d{1,3}\.\d{4,}\b")


def scrub_pii_value(value: Any) -> Any:
    if isinstance(value, str):
        s = _EMAIL_RE.sub("[REDACTED_EMAIL]", value)
        s = _GPS_RE.sub("[REDACTED_GPS]", s)
        return _PHONE_RE.sub("[REDACTED_PHONE]", s)
    if isinstance(value, dict):
        return {
            str(k): ("[REDACTED_SECRET]" if any(tok in str(k).lower() for tok in ("secret", "token", "password", "api_key")) else scrub_pii_value(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [scrub_pii_value(v) for v in value]
    return value


@dataclass(frozen=True, slots=True)
class TraceContext:
    trace_id: str
    span_id: str
    correlation_id: str
    mission_id: str

    @classmethod
    def new(cls, *, correlation_id: str, mission_id: str) -> TraceContext:
        return cls(
            trace_id=secrets.token_hex(16),
            span_id=secrets.token_hex(8),
            correlation_id=correlation_id,
            mission_id=mission_id,
        )

    def to_traceparent(self) -> str:
        return f"00-{self.trace_id}-{self.span_id}-01"

    @classmethod
    def from_traceparent(
        cls,
        header: str,
        *,
        correlation_id: str,
        mission_id: str,
    ) -> TraceContext:
        parts = header.strip().split("-")
        if len(parts) != 4 or len(parts[1]) != 32 or len(parts[2]) != 16:
            return cls.new(correlation_id=correlation_id, mission_id=mission_id)
        return cls(
            trace_id=parts[1],
            span_id=secrets.token_hex(8),
            correlation_id=correlation_id,
            mission_id=mission_id,
        )


def format_structured_log(
    *,
    service: str,
    level: str,
    message: str,
    ctx: TraceContext,
    fields: dict[str, Any] | None = None,
) -> str:
    """Emit single-line PII-scrubbed JSON log record carrying correlation_id & mission_id."""
    record = {
        "ts": datetime.now(tz=UTC).isoformat(),
        "level": level.upper(),
        "service": service,
        "trace_id": ctx.trace_id,
        "span_id": ctx.span_id,
        "correlation_id": ctx.correlation_id,
        "mission_id": ctx.mission_id,
        "message": scrub_pii_value(message),
        "fields": scrub_pii_value(fields or {}),
    }
    return json.dumps(record, sort_keys=True, separators=(",", ":"))
