"""Tamper-evident hash-chained Flight Black-Box Ledger & <5 min incident reconstruction (S14-T3)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

GENESIS_HASH = "sha256:" + "0" * 64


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


def _compute_hash(
    *,
    seq_id: int,
    mission_id: str,
    correlation_id: str,
    stage: str,
    actor_id: str,
    payload: dict[str, Any],
    prev_hash: str,
) -> str:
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


class FlightBlackBoxLedger:
    """Links pilot -> preflight -> prompt -> LLM -> policy -> guardrail -> FC -> telemetry -> export."""

    def __init__(self) -> None:
        self._entries: list[BlackBoxEntry] = []

    def append(
        self,
        *,
        mission_id: str,
        correlation_id: str,
        stage: str,
        actor_id: str,
        payload: dict[str, Any],
    ) -> BlackBoxEntry:
        prev = self._entries[-1].record_hash if self._entries else GENESIS_HASH
        seq = len(self._entries) + 1
        rec_hash = _compute_hash(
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
        self._entries.append(entry)
        return entry

    def verify_integrity(self) -> tuple[bool, int | None]:
        """Return (True, None) if intact, or (False, tampered_seq_id) on any row modification."""
        expected_prev = GENESIS_HASH
        for entry in self._entries:
            if entry.prev_hash != expected_prev:
                return (False, entry.seq_id)
            actual = _compute_hash(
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
        return [e for e in self._entries if e.mission_id == mission_id]

    @property
    def entries(self) -> list[BlackBoxEntry]:
        return self._entries
