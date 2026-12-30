"""Zero-loss SHA-256 hash-chained transition audit ledger (S4-T1-ST6).

Chain mechanics live in ``reliability_kit.audit`` (component C49); this module supplies the
domain payload (mode transition detail) and wraps the resulting digests in ``AuditRecord``.
"""

from dataclasses import dataclass

from reliability_kit.audit import HashChainLedger

from drone_contracts.common import DualTimestamp, ExecutionContext
from drone_contracts.enums import ArbiterMode, CommandSource
from drone_contracts.telemetry import AuditRecord
from drone_control_arbiter.ipc import RingBuffer


@dataclass(frozen=True)
class TransitionDetail:
    from_mode: ArbiterMode
    to_mode: ArbiterMode
    trigger_reason: str
    source: CommandSource
    preemption_latency_ms: float
    policy_hash: str
    command_id: str


class TransitionAuditLedger:
    """Non-blocking, hash-chained mode-transition AuditRecord emitter."""

    def __init__(self, capacity: int) -> None:
        self._queue: RingBuffer[AuditRecord] = RingBuffer(capacity)
        self._details: RingBuffer[TransitionDetail] = RingBuffer(capacity)
        self._chain = HashChainLedger(id_prefix="tr_", id_width=8)

    @property
    def dropped_count(self) -> int:
        return self._queue.dropped_count

    @property
    def last_hash(self) -> str:
        return self._chain.last_hash

    def record(
        self,
        *,
        timestamp: DualTimestamp,
        context: ExecutionContext,
        detail: TransitionDetail,
    ) -> AuditRecord:
        payload = {
            "from_mode": detail.from_mode.value,
            "to_mode": detail.to_mode.value,
            "trigger_reason": detail.trigger_reason,
            "source": detail.source.value,
            "preemption_latency_ms": round(detail.preemption_latency_ms, 4),
            "policy_hash": detail.policy_hash,
            "command_id": detail.command_id,
        }
        entry = self._chain.append(payload)

        rec = AuditRecord(
            record_id=entry.record_id,
            timestamp=timestamp,
            context=context,
            event_category="MODE_TRANSITION",
            policy_hash=detail.policy_hash,
            payload_digest_sha256=entry.payload_digest,
            prev_hash=entry.prev_hash,
            entry_hash=entry.entry_hash,
            summary=(
                f"{detail.from_mode.value}->{detail.to_mode.value} "
                f"via {detail.source.value} ({detail.trigger_reason}) "
                f"in {detail.preemption_latency_ms:.3f} ms"
            ),
        )
        self._queue.push(rec)
        self._details.push(detail)
        return rec

    def drain_records(self) -> list[AuditRecord]:
        return self._queue.drain_all()

    def drain_details(self) -> list[TransitionDetail]:
        return self._details.drain_all()
