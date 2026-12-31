"""Cascading subject-erasure fan-out (component C48 → kit `privacy.erasure`).

Erasure is a fan-out over pluggable targets with a returning receipt. Which stores exist is a
deployment concern (``ErasureTarget`` implementations), the cascade and its receipt are not.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol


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
