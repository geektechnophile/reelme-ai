"""Async GPU render worker queue: idempotency, retry backoff, DLQ & auto-refund (S14-T2-ST5).

Hardening applied
-----------------
* **No internals in billing artefacts.** The refund reason used to embed ``str(exc)`` (a
  customer-visible record containing raw exception text). It now carries a stable error
  *code* (a sanitised class name or an explicit ``PermanentRenderError.code``).
* **Backoff actually exists.** The docstring promised retry backoff that was never
  implemented; retries were immediate and unbounded in frequency. Each retry now records a
  jittered exponential ``next_retry_at_monotonic_s`` and a per-attempt deadline.
* **Transient vs permanent.** A permanent failure (corrupt input, unsupported preset) goes
  straight to the DLQ instead of burning three GPU attempts.
* **Bounded memory.** Tracked jobs, billed keys, the DLQ and the refund table are capped, so
  a long-lived worker cannot grow its heap with completed work.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Final, Literal

from services.platform.bounded import BoundedDict, BoundedList, BoundedSet

JobState = Literal["QUEUED", "SUCCEEDED", "RETRYING", "DEAD_LETTER"]

DEFAULT_MAX_ATTEMPTS: Final[int] = 3
DEFAULT_BACKOFF_BASE_S: Final[float] = 2.0
MAX_BACKOFF_S: Final[float] = 300.0
_MAX_TRACKED_ERROR_CHARS: Final[int] = 200


class RenderError(RuntimeError):
    """Base class for renderer failures."""

    code: str = "render_error"


class PermanentRenderError(RenderError):
    """Non-retryable failure (bad bundle, unsupported preset, policy rejection)."""

    code = "permanent_failure"


class RenderAttemptTimeout(RenderError):
    """The renderer exceeded its per-attempt deadline."""

    code = "attempt_timeout"


def _classify(exc: BaseException) -> str:
    if isinstance(exc, PermanentRenderError):
        return exc.code or "permanent_failure"
    if isinstance(exc, RenderAttemptTimeout):
        return "attempt_timeout"
    return type(exc).__name__ or "render_error"


@dataclass(slots=True)
class RenderJobRecord:
    idempotency_key: str
    tenant_id: str
    bundle_id: str
    preset_id: str
    platform_id: str
    cost_usd: float
    attempts: int = 0
    state: JobState = "QUEUED"
    gpu_seconds: float = 0.0
    last_error: str | None = None
    last_error_code: str | None = None
    next_retry_at_monotonic_s: float | None = None
    output_key: str | None = None


@dataclass(frozen=True, slots=True)
class RefundCredit:
    tenant_id: str
    job_idempotency_key: str
    amount_usd: float
    reason: str


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Jittered exponential backoff (full jitter, capped)."""

    base_s: float = DEFAULT_BACKOFF_BASE_S
    max_s: float = MAX_BACKOFF_S
    jitter: Callable[[], float] = field(default=random.random)

    def delay_for(self, attempt: int) -> float:
        exponential = min(self.max_s, self.base_s * (2 ** max(0, attempt - 1)))
        return exponential * (0.5 + self.jitter() / 2)


class AsyncRenderQueue:
    """In-memory SQS/Redis-semantics queue guaranteeing single-billing idempotency & DLQ refunds."""

    def __init__(
        self,
        *,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        attempt_timeout_s: float = 900.0,
        max_tracked_jobs: int = 10_000,
        dlq_max_entries: int = 1_000,
        retry_policy: RetryPolicy | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_attempts <= 0:
            raise ValueError("max_attempts must be positive")
        if attempt_timeout_s <= 0:
            raise ValueError("attempt_timeout_s must be positive")
        self._max_attempts = max_attempts
        self._attempt_timeout_s = attempt_timeout_s
        self._clock = clock
        self._retry_policy = retry_policy or RetryPolicy()
        self._jobs: BoundedDict[str, RenderJobRecord] = BoundedDict(max_entries=max_tracked_jobs)
        self.dlq: BoundedList[RenderJobRecord] = BoundedList(max_entries=dlq_max_entries)
        self.refunds: BoundedDict[str, RefundCredit] = BoundedDict(max_entries=max_tracked_jobs)
        self.billed_keys: BoundedSet[str] = BoundedSet(max_entries=max_tracked_jobs)

    # --- introspection (metrics/health) ---------------------------------------
    @property
    def dlq_size(self) -> int:
        return len(self.dlq)

    @property
    def tracked_jobs(self) -> int:
        return len(self._jobs)

    @property
    def refund_credits_total(self) -> int:
        return len(self.refunds)

    # --- queue operations ------------------------------------------------------
    def submit(
        self,
        *,
        idempotency_key: str,
        tenant_id: str,
        bundle_id: str,
        preset_id: str,
        platform_id: str,
        cost_usd: float = 0.25,
    ) -> tuple[RenderJobRecord, bool]:
        """Submit render job; duplicate idempotency_key returns existing record (is_new=False)."""
        if not idempotency_key or not tenant_id:
            raise ValueError("idempotency_key and tenant_id are required")
        if cost_usd < 0:
            raise ValueError("cost_usd must be non-negative")
        existing = self._jobs.get(idempotency_key)
        if existing is not None:
            return existing, False
        job = RenderJobRecord(
            idempotency_key=idempotency_key,
            tenant_id=tenant_id,
            bundle_id=bundle_id,
            preset_id=preset_id,
            platform_id=platform_id,
            cost_usd=cost_usd,
        )
        self._jobs[idempotency_key] = job
        return job, True

    def get_job(self, idempotency_key: str) -> RenderJobRecord | None:
        return self._jobs.get(idempotency_key)

    def process_job(
        self,
        idempotency_key: str,
        renderer: Callable[[RenderJobRecord], tuple[str, float]],
    ) -> RenderJobRecord:
        """Run one attempt synchronously (queue worker loop back-pressure friendly)."""
        job = self._jobs.get(idempotency_key)
        if job is None:
            raise ValueError(f"Unknown render job: {idempotency_key!r}")
        return self._run_attempt(job, renderer)

    async def process_job_async(
        self,
        idempotency_key: str,
        renderer: Callable[[RenderJobRecord], tuple[str, float]],
        *,
        executor: asyncio.AbstractEventLoop | None = None,
    ) -> RenderJobRecord:
        """Run one attempt in a thread with a hard per-attempt deadline."""
        job = self._jobs.get(idempotency_key)
        if job is None:
            raise ValueError(f"Unknown render job: {idempotency_key!r}")
        loop = executor or asyncio.get_running_loop()

        def _invoke() -> tuple[str, float]:
            return renderer(job)

        try:
            outcome = await asyncio.wait_for(
                loop.run_in_executor(None, _invoke), timeout=self._attempt_timeout_s
            )
        except TimeoutError:
            return self._record_failure(job, RenderAttemptTimeout("render attempt timed out"))
        except Exception as exc:
            return self._record_failure(job, exc)
        return self._record_success(job, outcome)

    # --- internals -------------------------------------------------------------
    def _run_attempt(
        self,
        job: RenderJobRecord,
        renderer: Callable[[RenderJobRecord], tuple[str, float]],
    ) -> RenderJobRecord:
        if job.state in ("SUCCEEDED", "DEAD_LETTER"):
            return job
        job.attempts += 1
        started = self._clock()
        try:
            outcome = renderer(job)
        except Exception as exc:
            elapsed = self._clock() - started
            if elapsed > self._attempt_timeout_s:
                return self._record_failure(job, RenderAttemptTimeout("render attempt timed out"))
            return self._record_failure(job, exc)
        if self._clock() - started > self._attempt_timeout_s:
            return self._record_failure(job, RenderAttemptTimeout("render attempt timed out"))
        return self._record_success(job, outcome)

    def _record_success(
        self, job: RenderJobRecord, outcome: tuple[str, float]
    ) -> RenderJobRecord:
        out_key, gpu_seconds = outcome
        if not out_key or gpu_seconds < 0:
            return self._record_failure(job, PermanentRenderError("renderer returned invalid output"))
        job.state = "SUCCEEDED"
        job.output_key = out_key
        job.gpu_seconds = gpu_seconds
        job.last_error = None
        job.last_error_code = None
        job.next_retry_at_monotonic_s = None
        # Charge strictly once per idempotency key even across worker retries.
        self.billed_keys.add(job.idempotency_key)
        return job

    def _record_failure(self, job: RenderJobRecord, exc: BaseException) -> RenderJobRecord:
        code = _classify(exc)
        job.last_error_code = code
        message = str(exc)[:_MAX_TRACKED_ERROR_CHARS]
        job.last_error = f"{type(exc).__name__}: {message}" if message else type(exc).__name__
        permanent = isinstance(exc, PermanentRenderError)
        if permanent or job.attempts >= self._max_attempts:
            job.state = "DEAD_LETTER"
            job.next_retry_at_monotonic_s = None
            self.dlq.append(job)
            if job.idempotency_key not in self.refunds:
                self.refunds[job.idempotency_key] = RefundCredit(
                    tenant_id=job.tenant_id,
                    job_idempotency_key=job.idempotency_key,
                    amount_usd=job.cost_usd,
                    # Stable, redacted reason: never the raw exception text.
                    reason=f"TERMINAL_WORKER_FAILURE:{code}",
                )
            return job
        job.state = "RETRYING"
        job.next_retry_at_monotonic_s = self._clock() + self._retry_policy.delay_for(job.attempts)
        return job

    def due_jobs(self) -> list[RenderJobRecord]:
        """Jobs whose backoff window has elapsed (polled by the worker loop)."""
        now = self._clock()
        return [
            job
            for job in self._jobs.values()
            if job.state in ("QUEUED", "RETRYING")
            and (job.next_retry_at_monotonic_s is None or job.next_retry_at_monotonic_s <= now)
        ]
