"""DPDP Act 2023 / Rules 2025 privacy redaction, consent ledger & cascading erasure (S13-T2)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field


@dataclass(frozen=True, slots=True)
class PrivacyRegion:
    x1: int
    y1: int
    x2: int
    y2: int
    kind: Literal["FACE", "LICENSE_PLATE", "NO_CAPTURE_ZONE"]
    is_consented_subject: bool = False


def redact_frame(
    frame: NDArray[np.uint8],
    regions: list[PrivacyRegion],
    *,
    blur_block_px: int = 8,
    pad_px: int = 4,
) -> tuple[NDArray[np.uint8], int]:
    """Blur all unconsented faces, license plates & mask no-capture polygons; preserve consented subject."""
    out = frame.copy()
    h, w = out.shape[:2]
    redacted_count = 0

    for reg in regions:
        if reg.is_consented_subject and reg.kind == "FACE":
            continue
        x1 = max(0, reg.x1 - pad_px)
        y1 = max(0, reg.y1 - pad_px)
        x2 = min(w, reg.x2 + pad_px)
        y2 = min(h, reg.y2 + pad_px)
        if x2 <= x1 or y2 <= y1:
            continue
        if reg.kind == "NO_CAPTURE_ZONE":
            out[y1:y2, x1:x2] = 0
        else:
            patch = out[y1:y2, x1:x2].astype(np.float32)
            # Strong block-average anonymization removing facial/plate detail
            ph, pw = patch.shape[:2]
            blk = max(2, min(blur_block_px, ph, pw))
            for by in range(0, ph, blk):
                for bx in range(0, pw, blk):
                    sub = patch[by : by + blk, bx : bx + blk]
                    patch[by : by + blk, bx : bx + blk] = sub.mean(axis=(0, 1))
            out[y1:y2, x1:x2] = np.clip(patch, 0.0, 255.0).astype(np.uint8)
        redacted_count += 1
    return out, redacted_count


def strip_ambient_audio(audio_bytes: bytes | None, *, audio_consent_opted_in: bool) -> bytes | None:
    """Default strips raw bystander speech unless explicit audio-consent flag is set."""
    if not audio_consent_opted_in:
        return None
    return audio_bytes


class ConsentRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    consent_id: str = Field(min_length=1)
    subject_ref_hash: str
    notice_version: str = Field(min_length=1)
    purpose: str = Field(min_length=1)
    audio_opted_in: bool = False
    is_minor: bool = False
    guardian_consent_verified: bool = False
    granted_at_utc: datetime


class ConsentLedger:
    """Purpose-limited DPDP consent store enforcing guardian verification for minors."""

    def __init__(self) -> None:
        self._records: dict[str, ConsentRecord] = {}

    def record(
        self,
        *,
        consent_id: str,
        subject_id: str,
        notice_version: str,
        purpose: str,
        audio_opted_in: bool = False,
        is_minor: bool = False,
        guardian_consent_verified: bool = False,
    ) -> ConsentRecord:
        if is_minor and not guardian_consent_verified:
            raise PermissionError("DPDP requires verifiable guardian consent for minors")
        ref_hash = f"sha256:{hashlib.sha256(subject_id.encode('utf-8')).hexdigest()}"
        rec = ConsentRecord(
            consent_id=consent_id,
            subject_ref_hash=ref_hash,
            notice_version=notice_version,
            purpose=purpose,
            audio_opted_in=audio_opted_in,
            is_minor=is_minor,
            guardian_consent_verified=guardian_consent_verified,
            granted_at_utc=datetime.now(tz=UTC),
        )
        self._records[consent_id] = rec
        return rec

    def get(self, consent_id: str) -> ConsentRecord | None:
        return self._records.get(consent_id)


class ErasureTarget(Protocol):
    def purge_by_subject_hash(self, subject_ref_hash: str) -> int: ...


@dataclass(frozen=True, slots=True)
class ErasureAuditReceipt:
    erasure_job_id: str
    subject_ref_hash: str
    purged_db_rows: int
    purged_s3_objects: int
    purged_cdn_paths: int
    purged_embeddings: int
    completed_at_utc: datetime


def execute_cascading_erasure(
    *,
    erasure_job_id: str,
    subject_id: str,
    db_store: ErasureTarget,
    s3_store: ErasureTarget,
    cdn_cache: ErasureTarget,
    embedding_store: ErasureTarget,
) -> ErasureAuditReceipt:
    """Purge raw segments, derived reels, thumbnails, CDN cache & OSNet embeddings without keeping PII."""
    subject_hash = f"sha256:{hashlib.sha256(subject_id.encode('utf-8')).hexdigest()}"
    return ErasureAuditReceipt(
        erasure_job_id=erasure_job_id,
        subject_ref_hash=subject_hash,
        purged_db_rows=db_store.purge_by_subject_hash(subject_hash),
        purged_s3_objects=s3_store.purge_by_subject_hash(subject_hash),
        purged_cdn_paths=cdn_cache.purge_by_subject_hash(subject_hash),
        purged_embeddings=embedding_store.purge_by_subject_hash(subject_hash),
        completed_at_utc=datetime.now(tz=UTC),
    )
