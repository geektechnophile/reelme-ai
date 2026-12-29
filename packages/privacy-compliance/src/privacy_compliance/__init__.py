"""Public API for privacy-compliance (Sprint 13)."""

from privacy_compliance.dpdp import (
    ConsentLedger,
    ConsentRecord,
    ErasureAuditReceipt,
    ErasureTarget,
    PrivacyRegion,
    execute_cascading_erasure,
    redact_frame,
    strip_ambient_audio,
)

__all__ = [
    "ConsentLedger",
    "ConsentRecord",
    "ErasureAuditReceipt",
    "ErasureTarget",
    "PrivacyRegion",
    "execute_cascading_erasure",
    "redact_frame",
    "strip_ambient_audio",
]
