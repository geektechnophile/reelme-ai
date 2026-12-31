"""Privacy machinery re-exported from the kit (components C46, C47, C48).

The mechanics of redaction, consent records and cascading erasure were always domain-free, so
they now live in ``regulated-robotics-reliability-kit`` (``media.redact``, ``privacy.consent``,
``privacy.erasure``). This module keeps the historical import path working — in particular
``from privacy_compliance.dpdp import redact_frame, ConsentLedger`` — while call sites migrate.
Jurisdiction-specific rules (DPDP notice wording, retention policy, who is a data fiduciary)
stay in the service layer, which is the part that actually differs per market.
"""

from reliability_kit.media.redact import (
    PrivacyRegion,
    redact_frame,
    strip_ambient_audio,
)
from reliability_kit.privacy.consent import ConsentLedger, ConsentRecord
from reliability_kit.privacy.erasure import (
    ErasureAuditReceipt,
    ErasureTarget,
    execute_cascading_erasure,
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
