"""Purpose-limited consent ledger (component C47 → kit `privacy.consent`).

The ledger is a state machine over consent records (grant, scope, minor/guardian gate). The
jurisdiction wording comes from the caller's notice; the enforcement of "no minor without
verified guardian consent" is a safety invariant, so it lives with the mechanism.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field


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
