"""Ephemeral session-scoped re-identification with occlusion recovery (component C31).

Biometric minimisation, implemented rather than promised:

* the reference embedding lives **only** in memory, XOR-masked with a per-session random key,
  and ``purge()`` zeroes both — nothing is written to disk and nothing survives the session;
* re-identification is gated on kinematics first (a candidate more than ``kinematic_gate_deg``
  away from the last known heading is rejected before any similarity work), which is both
  cheaper and safer than appearance matching alone;
* when two candidates score within ``ambiguity_margin`` the manager refuses to guess and
  returns ``AMBIGUOUS_PROMPT_PILOT`` — a wrong lock on a stranger is worse than a question.
"""

from __future__ import annotations

import hashlib
import math
import os
import struct
from dataclasses import dataclass

from reliability_kit.tracking.tracker360 import angular_diff_deg


def _cosine_sim(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na < 1e-8 or nb < 1e-8:
        return 0.0
    return dot / (na * nb)


def _xor_crypt(data: bytes, key: bytes) -> bytes:
    stream = hashlib.sha256(key).digest()
    return bytes(b ^ stream[i % len(stream)] for i, b in enumerate(data))


@dataclass(frozen=True, slots=True)
class ReIdCandidate:
    track_id: int
    yaw_deg: float
    embedding: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class ReIdDecision:
    status: str  # "LOCKED" | "HOLD_SEARCH" | "RELOCKED" | "AMBIGUOUS_PROMPT_PILOT" | "PURGED"
    selected_track_id: int | None
    candidate_ids: tuple[int, ...]
    elapsed_occlusion_s: float


class EphemeralReIdManager:
    """In-memory masked appearance store; purging is immediate and irreversible."""

    def __init__(
        self,
        session_id: str,
        *,
        relock_sim_thresh: float = 0.78,
        ambiguity_margin: float = 0.08,
        kinematic_gate_deg: float = 35.0,
    ) -> None:
        self.session_id = session_id
        self._key = os.urandom(32)
        self._encrypted_ref: bytes | None = None
        self._ref_dim = 0
        self._last_yaw_deg: float | None = None
        self._occlusion_start_s: float | None = None
        self._relock_sim_thresh = relock_sim_thresh
        self._ambiguity_margin = ambiguity_margin
        self._kinematic_gate_deg = kinematic_gate_deg
        self._purged = False

    def enroll(self, embedding: tuple[float, ...], yaw_deg: float) -> None:
        if self._purged:
            raise RuntimeError("Re-ID session store has been purged")
        raw = struct.pack(f"{len(embedding)}f", *embedding)
        self._encrypted_ref = _xor_crypt(raw, self._key)
        self._ref_dim = len(embedding)
        self._last_yaw_deg = yaw_deg
        self._occlusion_start_s = None

    def _decrypt_ref(self) -> tuple[float, ...] | None:
        if self._encrypted_ref is None or self._purged:
            return None
        raw = _xor_crypt(self._encrypted_ref, self._key)
        return tuple(struct.unpack(f"{self._ref_dim}f", raw))

    @property
    def has_stored_embedding(self) -> bool:
        return self._encrypted_ref is not None and not self._purged

    def resolve(
        self,
        candidates: list[ReIdCandidate],
        *,
        now_s: float,
    ) -> ReIdDecision:
        ref = self._decrypt_ref()
        if ref is None:
            return ReIdDecision("PURGED", None, (), 0.0)

        scored: list[tuple[float, ReIdCandidate]] = []
        for cand in candidates:
            if self._last_yaw_deg is not None and abs(angular_diff_deg(cand.yaw_deg, self._last_yaw_deg)) > self._kinematic_gate_deg:
                continue
            sim = _cosine_sim(ref, cand.embedding)
            if sim >= self._relock_sim_thresh:
                scored.append((sim, cand))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        if not scored:
            if self._occlusion_start_s is None:
                self._occlusion_start_s = now_s
            return ReIdDecision("HOLD_SEARCH", None, (), now_s - self._occlusion_start_s)

        # Crowd crossing ambiguity check -> pause chase & ask pilot instead of wrong lock!
        if len(scored) >= 2 and (scored[0][0] - scored[1][0]) <= self._ambiguity_margin:
            return ReIdDecision(
                "AMBIGUOUS_PROMPT_PILOT",
                None,
                tuple(c.track_id for _, c in scored),
                0.0 if self._occlusion_start_s is None else now_s - self._occlusion_start_s,
            )

        best = scored[0][1]
        elapsed = 0.0 if self._occlusion_start_s is None else now_s - self._occlusion_start_s
        status = "RELOCKED" if self._occlusion_start_s is not None else "LOCKED"
        self._occlusion_start_s = None
        self._last_yaw_deg = best.yaw_deg
        return ReIdDecision(status, best.track_id, (best.track_id,), elapsed)

    def purge(self) -> None:
        """Immediately erase session-scoped appearance embeddings on session close / withdrawal."""
        self._encrypted_ref = None
        self._ref_dim = 0
        self._key = b"\x00" * 32
        self._last_yaw_deg = None
        self._purged = True
