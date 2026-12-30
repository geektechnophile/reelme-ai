"""Regulated-robotics reliability kit: zero-domain-import primitives.

Extracted from drone-reel-me (components C08, C50-C57). Everything here must import
only the standard library, third-party primitives (httpx, fastapi/starlette, pydantic)
and other kit modules — enforced by ``infra/ci/check_kit_boundaries.py``.
"""

from reliability_kit import bounded, errors, http, logging, metrics, middleware, telemetry

__all__ = ["bounded", "errors", "http", "logging", "metrics", "middleware", "telemetry"]
__version__ = "0.1.0"
