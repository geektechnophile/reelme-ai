"""Pooled outbound HTTP client with retries, jittered backoff and a circuit breaker.

Previously every call site did ``async with httpx.AsyncClient(timeout=...)``: a fresh
connection pool and TLS handshake per request, one undifferentiated timeout, no retry on
transient failures, and raw ``httpx`` exceptions surfacing as 500s with internal detail.

This module provides one shared client (created lazily so importing a service never opens
sockets), split connect/read timeouts, bounded retries only for idempotent transient
failures, and a per-upstream circuit breaker. Failures are mapped to the HTTP contract in
:mod:`services.platform.errors` so nothing internal escapes to a client.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Final

import httpx

from services.platform.errors import (
    CircuitOpenError,
    UpstreamTimeoutError,
    UpstreamUnavailableError,
)
from services.platform.logging import get_logger
from services.platform.settings import Settings

_log = get_logger("http")

_RETRYABLE_STATUS: Final[frozenset[int]] = frozenset({408, 425, 429, 500, 502, 503, 504})
_MAX_BACKOFF_S: Final[float] = 5.0


class BreakerState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass(slots=True)
class CircuitBreaker:
    """Consecutive-failure circuit breaker (closed → open → half-open → closed)."""

    name: str
    failure_threshold: int = 5
    reset_timeout_s: float = 15.0
    clock: Any = time.monotonic
    _failures: int = 0
    _opened_at: float | None = None
    _state: BreakerState = BreakerState.CLOSED
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def state(self) -> BreakerState:
        self._refresh()
        return self._state

    def _refresh(self) -> None:
        if (
            self._state is BreakerState.OPEN
            and self._opened_at is not None
            and self.clock() - self._opened_at >= self.reset_timeout_s
        ):
            self._state = BreakerState.HALF_OPEN

    def before_call(self) -> None:
        self._refresh()
        if self._state is BreakerState.OPEN:
            retry_after = max(1, int(self.reset_timeout_s))
            raise CircuitOpenError(self.name, retry_after_s=retry_after)

    def record_success(self) -> None:
        self._failures = 0
        self._state = BreakerState.CLOSED
        self._opened_at = None

    def record_failure(self) -> None:
        self._failures += 1
        if self._state is BreakerState.HALF_OPEN or self._failures >= self.failure_threshold:
            self._state = BreakerState.OPEN
            self._opened_at = self.clock()


class UpstreamClient:
    """Shared async HTTP client for a service process."""

    def __init__(
        self,
        settings: Settings,
        *,
        breakers: Mapping[str, CircuitBreaker] | None = None,
    ) -> None:
        self._settings = settings
        self._client: httpx.AsyncClient | None = None
        self._lock = asyncio.Lock()
        self._breakers: dict[str, CircuitBreaker] = dict(breakers or {})
        self._closed = False

    # --- lifecycle -------------------------------------------------------------
    async def _get_client(self) -> httpx.AsyncClient:
        if self._closed:
            raise UpstreamUnavailableError("HTTP client is shutting down")
        if self._client is None:
            async with self._lock:
                if self._client is None:
                    timeout = httpx.Timeout(
                        connect=self._settings.http_connect_timeout_s,
                        read=self._settings.http_read_timeout_s,
                        write=self._settings.http_read_timeout_s,
                        pool=self._settings.http_connect_timeout_s,
                    )
                    self._client = httpx.AsyncClient(
                        timeout=timeout,
                        limits=httpx.Limits(
                            max_connections=self._settings.http_max_connections,
                            max_keepalive_connections=self._settings.http_max_keepalive,
                        ),
                        follow_redirects=False,
                        trust_env=False,
                    )
        return self._client

    async def aclose(self) -> None:
        self._closed = True
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # --- breakers --------------------------------------------------------------
    def breaker(self, upstream: str) -> CircuitBreaker:
        existing = self._breakers.get(upstream)
        if existing is None:
            existing = CircuitBreaker(
                name=upstream,
                failure_threshold=self._settings.circuit_failure_threshold,
                reset_timeout_s=self._settings.circuit_reset_s,
            )
            self._breakers[upstream] = existing
        return existing

    def breaker_states(self) -> dict[str, str]:
        return {name: breaker.state.value for name, breaker in self._breakers.items()}

    # --- request ---------------------------------------------------------------
    async def post_json(
        self,
        url: str,
        *,
        upstream: str,
        payload: Mapping[str, Any],
        headers: Mapping[str, str] | None = None,
        timeout_s: float | None = None,
        max_retries: int | None = None,
    ) -> dict[str, Any]:
        """POST JSON and return the decoded object, applying retries and the breaker."""
        breaker = self.breaker(upstream)
        attempts = (
            self._settings.upstream_max_retries if max_retries is None else max(0, max_retries)
        )
        client = await self._get_client()
        request_timeout = timeout_s if timeout_s is not None else self._settings.http_read_timeout_s
        last_error: Exception | None = None

        for attempt in range(attempts + 1):
            breaker.before_call()
            try:
                response = await client.post(
                    url,
                    json=dict(payload),
                    headers=dict(headers or {}),
                    timeout=request_timeout,
                )
            except httpx.TimeoutException as exc:
                breaker.record_failure()
                last_error = exc
                _log.warning(
                    "upstream_timeout",
                    extra={"event": "upstream_timeout", "attempt": attempt + 1, "error_code": "upstream_timeout"},
                )
                if attempt >= attempts:
                    raise UpstreamTimeoutError(f"Upstream '{upstream}' timed out") from exc
            except httpx.HTTPError as exc:
                breaker.record_failure()
                last_error = exc
                _log.warning(
                    "upstream_transport_error",
                    extra={"event": "upstream_transport_error", "attempt": attempt + 1},
                )
                if attempt >= attempts:
                    raise UpstreamUnavailableError(f"Upstream '{upstream}' is unreachable") from exc
            else:
                if response.status_code in _RETRYABLE_STATUS and attempt < attempts:
                    breaker.record_failure()
                    _log.warning(
                        "upstream_retryable_status",
                        extra={"event": "upstream_retryable_status", "attempt": attempt + 1},
                    )
                elif response.status_code >= 400:
                    breaker.record_failure()
                    raise UpstreamUnavailableError(
                        f"Upstream '{upstream}' rejected the request (status {response.status_code})"
                    )
                else:
                    breaker.record_success()
                    try:
                        decoded = response.json()
                    except ValueError as exc:
                        raise UpstreamUnavailableError(
                            f"Upstream '{upstream}' returned a malformed JSON response"
                        ) from exc
                    if not isinstance(decoded, dict):
                        raise UpstreamUnavailableError(
                            f"Upstream '{upstream}' returned an unexpected JSON document"
                        )
                    return decoded

            # Jittered exponential backoff before the next attempt.
            backoff = min(
                _MAX_BACKOFF_S,
                self._settings.upstream_retry_backoff_s * (2**attempt),
            )
            await asyncio.sleep(backoff * (0.5 + random.random() / 2))

        # Defensive: the loop above always returns or raises.
        raise UpstreamUnavailableError(  # pragma: no cover
            f"Upstream '{upstream}' failed after {attempts + 1} attempt(s)"
        ) from last_error
