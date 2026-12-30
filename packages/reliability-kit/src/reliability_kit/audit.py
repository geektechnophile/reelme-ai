"""Append-only hash-chained audit ledger (component C49).

A tamper-evident log is a generic compliance primitive: every entry digests its payload, then
hashes ``previous_entry_hash | entry_id | payload_digest``. Changing any historical payload
breaks every later hash, which is what makes the log *black-box* evidence.

The ledger stores no domain vocabulary. Callers hand it a canonical payload mapping and get
back the identifiers/digests; wrapping them in a product's own audit record type is the
caller's job (e.g. ``drone_control_arbiter.audit``).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final

GENESIS_HASH: Final[str] = "sha256:" + ("0" * 64)


def canonical_bytes(payload: Mapping[str, object]) -> bytes:
    """Stable JSON encoding: sorted keys, no whitespace, UTF-8."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sha256_prefixed(data: bytes) -> str:
    """``sha256:<hex>`` digest used for payloads and chain links alike."""
    return "sha256:" + hashlib.sha256(data).hexdigest()


@dataclass(frozen=True, slots=True)
class ChainEntry:
    """The digests produced for one appended payload."""

    record_id: str
    payload_digest: str
    prev_hash: str
    entry_hash: str


class HashChainLedger:
    """Monotonic hash chain: O(1) append, verifiable prefix, no unbounded memory.

    The ledger keeps only the entry count and the previous hash, so it can run for the whole
    life of a flight without growing; consumers persist :class:`ChainEntry` objects
    themselves (in a ring buffer, a database, or both).
    """

    def __init__(self, *, id_prefix: str = "rec_", id_width: int = 8) -> None:
        self._prev_hash = GENESIS_HASH
        self._seq = 0
        self._id_prefix = id_prefix
        self._id_width = id_width

    @property
    def last_hash(self) -> str:
        return self._prev_hash

    @property
    def length(self) -> int:
        return self._seq

    @property
    def genesis_hash(self) -> str:
        return GENESIS_HASH

    def append(self, payload: Mapping[str, object]) -> ChainEntry:
        """Digest ``payload`` and link it to the previous entry."""
        self._seq += 1
        record_id = f"{self._id_prefix}{self._seq:0{self._id_width}d}"
        payload_digest = sha256_prefixed(canonical_bytes(payload))
        chain_input = f"{self._prev_hash}|{record_id}|{payload_digest}".encode()
        entry_hash = sha256_prefixed(chain_input)
        entry = ChainEntry(
            record_id=record_id,
            payload_digest=payload_digest,
            prev_hash=self._prev_hash,
            entry_hash=entry_hash,
        )
        self._prev_hash = entry_hash
        return entry

    @staticmethod
    def verify_chain(entries: Iterable[tuple[Mapping[str, object], ChainEntry]]) -> bool:
        """Re-derive every link; returns ``False`` at the first inconsistency.

        Use this when restoring a ledger from storage — it is the only way to know the
        persisted history was not rewritten while the process was down.
        """
        prev = GENESIS_HASH
        for payload, entry in entries:
            if entry.prev_hash != prev:
                return False
            if entry.payload_digest != sha256_prefixed(canonical_bytes(payload)):
                return False
            chain_input = f"{prev}|{entry.record_id}|{entry.payload_digest}".encode()
            if entry.entry_hash != sha256_prefixed(chain_input):
                return False
            prev = entry.entry_hash
        return True
