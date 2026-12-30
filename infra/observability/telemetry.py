"""Compatibility shim — implementation lives in :mod:`reliability_kit.telemetry`."""

from reliability_kit.telemetry import (
    TraceContext,
    format_structured_log,
    scrub_pii_value,
)

__all__ = [
    "TraceContext",
    "format_structured_log",
    "scrub_pii_value",
]
