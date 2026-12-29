"""Async GPU render worker queue: idempotency, retry backoff, DLQ & auto-refund (S14-T2-ST5)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

JobState = Literal["QUEUED", "SUCCEEDED", "RETRYING", "DEAD_LETTER"]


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
    output_key: str | None = None


@dataclass(frozen=True, slots=True)
class RefundCredit:
    tenant_id: str
    job_idempotency_key: str
    amount_usd: float
    reason: str


class AsyncRenderQueue:
    """In-memory SQS/Redis-semantics queue guaranteeing single-billing idempotency & DLQ refunds."""

    def __init__(self, *, max_attempts: int = 3) -> None:
        self._max_attempts = max_attempts
        self._jobs: dict[str, RenderJobRecord] = {}
        self.dlq: list[RenderJobRecord] = []
        self.refunds: dict[str, RefundCredit] = {}
        self.billed_keys: set[str] = set()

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

    def process_job(
        self,
        idempotency_key: str,
        renderer: Callable[[RenderJobRecord], tuple[str, float]],
    ) -> RenderJobRecord:
        job = self._jobs[idempotency_key]
        if job.state in ("SUCCEEDED", "DEAD_LETTER"):
            return job
        job.attempts += 1
        try:
            out_key, gpu_s = renderer(job)
        except Exception as exc:
            job.last_error = str(exc)
            if job.attempts >= self._max_attempts:
                job.state = "DEAD_LETTER"
                self.dlq.append(job)
                if job.idempotency_key not in self.refunds:
                    self.refunds[job.idempotency_key] = RefundCredit(
                        tenant_id=job.tenant_id,
                        job_idempotency_key=job.idempotency_key,
                        amount_usd=job.cost_usd,
                        reason=f"TERMINAL_WORKER_FAILURE:{exc}",
                    )
            else:
                job.state = "RETRYING"
            return job

        job.state = "SUCCEEDED"
        job.output_key = out_key
        job.gpu_seconds = gpu_s
        # Charge strictly once per idempotency key even across worker retries
        self.billed_keys.add(job.idempotency_key)
        return job
