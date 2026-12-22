"""Zero-loss SHA-256 hash-chained transition audit ledger (S4-T1-ST6)."""

import hashlib
import json
from dataclasses import dataclass

from drone_contracts.common import DualTimestamp, ExecutionContext
from drone_contracts.enums import ArbiterMode, CommandSource
from drone_contracts.telemetry import AuditRecord
from drone_control_arbiter.ipc import RingBuffer

_GENESIS_HASH = "sha256:" + ("0" * 64)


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
        self._prev_hash = _GENESIS_HASH
        self._seq = 0

    @property
    def dropped_count(self) -> int:
        return self._queue.dropped_count

    @property
    def last_hash(self) -> str:
        return self._prev_hash

    def record(
        self,
        *,
        timestamp: DualTimestamp,
        context: ExecutionContext,
        detail: TransitionDetail,
    ) -> AuditRecord:
        self._seq += 1
        record_id = f"tr_{self._seq:08d}"
        payload = {
            "from_mode": detail.from_mode.value,
            "to_mode": detail.to_mode.value,
            "trigger_reason": detail.trigger_reason,
            "source": detail.source.value,
            "preemption_latency_ms": round(detail.preemption_latency_ms, 4),
            "policy_hash": detail.policy_hash,
            "command_id": detail.command_id,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        payload_digest = "sha256:" + hashlib.sha256(canonical).hexdigest()
        chain_input = f"{self._prev_hash}|{record_id}|{payload_digest}".encode()
        entry_hash = "sha256:" + hashlib.sha256(chain_input).hexdigest()

        rec = AuditRecord(
            record_id=record_id,
            timestamp=timestamp,
            context=context,
            event_category="MODE_TRANSITION",
            policy_hash=detail.policy_hash,
            payload_digest_sha256=payload_digest,
            prev_hash=self._prev_hash,
            entry_hash=entry_hash,
            summary=(
                f"{detail.from_mode.value}->{detail.to_mode.value} "
                f"via {detail.source.value} ({detail.trigger_reason}) "
                f"in {detail.preemption_latency_ms:.3f} ms"
            ),
        )
        self._prev_hash = entry_hash
        self._queue.push(rec)
        self._details.push(detail)
        return rec

    def drain_records(self) -> list[AuditRecord]:
        return self._queue.drain_all()

    def drain_details(self) -> list[TransitionDetail]:
        return self._details.drain_all()
