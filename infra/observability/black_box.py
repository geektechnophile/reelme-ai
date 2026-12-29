"""Tamper-evident hash-chained Flight Black-Box Ledger & <5 min incident reconstruction (S14-T3).

The ledger is append-only and hash-chained, so it previously grew without bound: a
companion process that runs for weeks accumulates one entry per pilot action, prompt,
guardrail decision and export until the heap is exhausted.

It now keeps a **retention window** (``max_entries``). Truncation preserves the security
property: the retained window verifies against the ``prev_hash`` of its oldest entry (the
``baseline``), and the ledger records how many head entries were dropped, so a truncated
ledger is distinguishable from a rewritten one instead of silently "fixing" the chain.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import deque
from dataclasses import dataclass
from typing import Any

GENESIS_HASH = "sha256:" + "0" * 64
DEFAULT_MAX_ENTRIES = 100_000


@dataclass(slots=True)
class BlackBoxEntry:
    seq_id: int
    mission_id: str
    correlation_id: str
    stage: str
    actor_id: str
    payload: dict[str, Any]
    prev_hash: str
    record_hash: str


def compute_entry_hash(
    *,
    seq_id: int,
    mission_id: str,
    correlation_id: str,
    stage: str,
    actor_id: str,
    payload: dict[str, Any],
    prev_hash: str,
) -> str:
    """Canonical chained hash for one ledger entry (shared by every ledger backend)."""
    canonical = json.dumps(
        {
            "seq_id": seq_id,
            "mission_id": mission_id,
            "correlation_id": correlation_id,
            "stage": stage,
            "actor_id": actor_id,
            "payload": payload,
            "prev_hash": prev_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


# Backwards-compatible private alias (older call sites/tests imported it).
_compute_hash = compute_entry_hash


class FlightBlackBoxLedger:
    """Links pilot -> preflight -> prompt -> LLM -> policy -> guardrail -> FC -> telemetry -> export."""

    def __init__(self, *, max_entries: int = DEFAULT_MAX_ENTRIES) -> None:
        if max_entries <= 0:
            raise ValueError("max_entries must be positive")
        self._max_entries = max_entries
        self._entries: deque[BlackBoxEntry] = deque(maxlen=max_entries)
        self._seq = 0
        self._head_hash = GENESIS_HASH
        self._baseline_hash = GENESIS_HASH
        self._dropped = 0
        self._lock = threading.Lock()

    def append(
        self,
        *,
        mission_id: str,
        correlation_id: str,
        stage: str,
        actor_id: str,
        payload: dict[str, Any],
    ) -> BlackBoxEntry:
        with self._lock:
            self._seq += 1
            seq = self._seq
            prev = self._head_hash
            rec_hash = compute_entry_hash(
                seq_id=seq,
                mission_id=mission_id,
                correlation_id=correlation_id,
                stage=stage,
                actor_id=actor_id,
                payload=payload,
                prev_hash=prev,
            )
            entry = BlackBoxEntry(
                seq_id=seq,
                mission_id=mission_id,
                correlation_id=correlation_id,
                stage=stage,
                actor_id=actor_id,
                payload=dict(payload),
                prev_hash=prev,
                record_hash=rec_hash,
            )
            evicted = len(self._entries) == self._max_entries
            self._entries.append(entry)
            self._head_hash = rec_hash
            if evicted and self._entries:
                self._baseline_hash = self._entries[0].prev_hash
                self._dropped += 1
            return entry

    def verify_integrity(self) -> tuple[bool, int | None]:
        """Return (True, None) if intact, or (False, tampered_seq_id) on any row modification."""
        with self._lock:
            snapshot = list(self._entries)
            expected_prev = self._baseline_hash
        for entry in snapshot:
            if entry.prev_hash != expected_prev:
                return (False, entry.seq_id)
            actual = compute_entry_hash(
                seq_id=entry.seq_id,
                mission_id=entry.mission_id,
                correlation_id=entry.correlation_id,
                stage=entry.stage,
                actor_id=entry.actor_id,
                payload=entry.payload,
                prev_hash=entry.prev_hash,
            )
            if actual != entry.record_hash:
                return (False, entry.seq_id)
            expected_prev = entry.record_hash
        return (True, None)

    def reconstruct_mission(self, mission_id: str) -> list[BlackBoxEntry]:
        with self._lock:
            return [e for e in self._entries if e.mission_id == mission_id]

    @property
    def entries(self) -> list[BlackBoxEntry]:
        with self._lock:
            return list(self._entries)

    @property
    def max_entries(self) -> int:
        return self._max_entries

    @property
    def dropped_entries(self) -> int:
        with self._lock:
            return self._dropped

    @property
    def head_hash(self) -> str:
        with self._lock:
            return self._head_hash
