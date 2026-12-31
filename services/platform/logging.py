"""Compatibility shim — implementation lives in :mod:`reliability_kit.logging`."""

from reliability_kit.logging import (
    AccessLogFilter,
    JsonLogFormatter,
    RequestContext,
    TextLogFormatter,
    bind_request_context,
    clear_request_context,
    configure_logging,
    current_request_context,
    get_logger,
    is_configured,
    redact_fields,
    redact_url,
    request_context,
)

__all__ = [
    "AccessLogFilter",
    "JsonLogFormatter",
    "RequestContext",
    "TextLogFormatter",
    "bind_request_context",
    "clear_request_context",
    "configure_logging",
    "current_request_context",
    "get_logger",
    "is_configured",
    "redact_fields",
    "redact_url",
    "request_context",
]
