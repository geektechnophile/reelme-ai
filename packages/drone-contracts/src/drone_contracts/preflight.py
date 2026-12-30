"""Pre-flight Go/No-Go attestation contract (BR-21) shared by gateway, PWA and cloud API.

Promoted out of ``services/gateway/preflight.py`` so every consumer — browser cockpit, cloud
audit ledger and the arm() gate — validates the *same* frozen shape instead of a service-local
dataclass. Regenerated TypeScript/Zod artifacts live in ``apps/operator-pwa/src/contracts``.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field, field_validator

from drone_contracts.common import VersionedRootModel

_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")

SummaryCardStatus = Literal["GREEN", "FIX_1_ITEM", "NO_GO"]


class PreflightAttestation(VersionedRootModel):
    """Server-evaluated pre-flight attestation recorded in the black-box ledger.

    ``passed`` is the only field that may unlock ``POST /v1/arm``; ``blocking_items`` is ordered
    by the evaluating gate so the operator sees the single most important fix first.
    """

    attestation_id: str = Field(min_length=1, max_length=64)
    passed: bool
    blocking_items: tuple[str, ...] = ()
    summary_card_status: SummaryCardStatus
    summary_message: str = Field(min_length=1, max_length=2048)
    digest_sha256: str
    issued_utc_ns: int = Field(gt=0)

    @field_validator("digest_sha256")
    @classmethod
    def _validate_digest(cls, value: str) -> str:
        if not _DIGEST_RE.match(value):
            raise ValueError("digest_sha256 must be 'sha256:<64 lowercase hex>'")
        return value
