"""Compatibility shim — implementation lives in :mod:`reliability_kit.http`."""

from reliability_kit.http import (
    BreakerState,
    CircuitBreaker,
    HttpClientConfig,
    UpstreamClient,
)

__all__ = [
    "BreakerState",
    "CircuitBreaker",
    "HttpClientConfig",
    "UpstreamClient",
]
