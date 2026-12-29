"""Multi-tenant S3 prefix isolation, KMS SSE metadata & signed presigned URLs (S14-T2-ST4).

Hardening applied
-----------------
* identifiers are validated against a strict allowlist before they are interpolated into a
  key — ``..``, ``/``, ``\\``, control characters, absolute paths and empty segments are all
  rejected (previously only a substring check on two of the three inputs),
* the presign TTL is bounded so a caller cannot mint a decade-long public link,
* presigned URLs are actually **signed** (HMAC-SHA256 over a canonical request) instead of
  being a bare string concatenation that no storage backend would ever validate. When no
  signing secret is configured a per-process secret is used, so a URL is never unsigned and
  the deployment is loudly *not* shareable across replicas (set ``REELME_S3_SIGNING_SECRET``
  in production).
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from dataclasses import dataclass
from typing import Final

_IDENTIFIER_RE: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_ALLOWED_KINDS: Final[frozenset[str]] = frozenset(
    {"bundles", "segments", "reels", "exports", "thumbnails", "diagnostics"}
)
SIGNATURE_ALGORITHM: Final[str] = "REELME-HMAC-SHA256"
DEFAULT_PRESIGN_TTL_S: Final[int] = 900
MIN_PRESIGN_TTL_S: Final[int] = 60
MAX_PRESIGN_TTL_S: Final[int] = 43_200  # 12 h


def _validate_identifier(value: str, *, label: str) -> str:
    if not value or ".." in value or "/" in value or "\\" in value:
        raise ValueError(f"Invalid {label}: path traversal or separator characters are not allowed")
    if not _IDENTIFIER_RE.match(value):
        raise ValueError(
            f"Invalid {label}: only alphanumerics, dot, dash and underscore are allowed"
        )
    return value


@dataclass(frozen=True, slots=True)
class PresignedObjectUrl:
    url: str
    bucket: str
    key: str
    sse_algorithm: str
    kms_key_id: str
    expires_in_s: int
    signature_algorithm: str = SIGNATURE_ALGORITHM
    expires_at_utc_s: int = 0


class TenantIsolatedS3Store:
    """Strictly scopes S3 keys to tenants/<tenant_id>/... preventing cross-tenant reads/presigns."""

    def __init__(
        self,
        *,
        bucket: str,
        kms_key_id: str,
        endpoint_base: str,
        raw_retention_days: int = 30,
        signing_secret: str = "",
        presign_max_ttl_s: int = MAX_PRESIGN_TTL_S,
        clock: object = time.time,
    ) -> None:
        if raw_retention_days <= 0:
            raise ValueError("raw_retention_days must be positive")
        if not bucket:
            raise ValueError("bucket is required")
        self._bucket = bucket
        self._kms_key_id = kms_key_id
        self._endpoint_base = endpoint_base.rstrip("/")
        self._raw_retention_days = raw_retention_days
        self._max_ttl_s = max(MIN_PRESIGN_TTL_S, min(presign_max_ttl_s, MAX_PRESIGN_TTL_S))
        # Never leave presigning unsigned; production must inject a shared secret.
        self._signing_secret = (signing_secret or secrets.token_hex(32)).encode("utf-8")
        self._clock = clock if callable(clock) else time.time

    @property
    def presign_max_ttl_s(self) -> int:
        return self._max_ttl_s

    def build_key(self, *, tenant_id: str, resource_kind: str, object_name: str) -> str:
        tenant = _validate_identifier(tenant_id, label="tenant_id")
        if resource_kind not in _ALLOWED_KINDS:
            raise ValueError(
                f"Invalid resource_kind: must be one of {sorted(_ALLOWED_KINDS)}"
            )
        name = _validate_identifier(object_name, label="object_name")
        return f"tenants/{tenant}/{resource_kind}/{name}"

    def presign_object(
        self,
        *,
        caller_tenant_id: str,
        object_key: str,
        expires_in_s: int = DEFAULT_PRESIGN_TTL_S,
        now_s: float | None = None,
    ) -> PresignedObjectUrl:
        _validate_identifier(caller_tenant_id, label="caller_tenant_id")
        expected_prefix = f"tenants/{caller_tenant_id}/"
        if not object_key.startswith(expected_prefix):
            raise PermissionError(
                f"Cross-tenant access denied: tenant '{caller_tenant_id}' "
                f"cannot access '{object_key}'"
            )
        if ".." in object_key or "\\" in object_key or "\x00" in object_key:
            raise PermissionError("Object key contains traversal or control characters")
        if any(segment in ("", ".") for segment in object_key.split("/")):
            raise PermissionError("Object key contains an empty or relative path segment")
        if expires_in_s < MIN_PRESIGN_TTL_S or expires_in_s > self._max_ttl_s:
            raise ValueError(
                f"expires_in_s must be between {MIN_PRESIGN_TTL_S} and {self._max_ttl_s}"
            )

        issued_at = int(self._clock() if now_s is None else now_s)
        canonical = "\n".join(
            [
                "GET",
                f"/{self._bucket}/{object_key}",
                f"expires={expires_in_s}",
                f"issued={issued_at}",
                "sse=aws:kms",
            ]
        )
        signature = hmac.new(
            self._signing_secret, canonical.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        query = (
            f"X-Amz-Algorithm={SIGNATURE_ALGORITHM}"
            f"&X-Amz-Expires={expires_in_s}"
            f"&X-Amz-Date={issued_at}"
            f"&X-Amz-SignedHeaders=host"
            f"&X-Amz-Signature={signature}"
        )
        return PresignedObjectUrl(
            url=f"{self._endpoint_base}/{self._bucket}/{object_key}?{query}",
            bucket=self._bucket,
            key=object_key,
            sse_algorithm="aws:kms",
            kms_key_id=self._kms_key_id,
            expires_in_s=expires_in_s,
            expires_at_utc_s=issued_at + expires_in_s,
        )

    def verify_presigned_query(
        self, *, object_key: str, query: str, now_s: float | None = None
    ) -> bool:
        """Constant-time verification helper (used by the upload-callback service)."""
        params = dict(
            part.split("=", 1) for part in query.split("&") if "=" in part
        )
        try:
            expires = int(params["X-Amz-Expires"])
            issued = int(params["X-Amz-Date"])
            provided = params["X-Amz-Signature"]
        except (KeyError, ValueError):
            return False
        if int(self._clock() if now_s is None else now_s) > issued + expires:
            return False
        canonical = "\n".join(
            [
                "GET",
                f"/{self._bucket}/{object_key}",
                f"expires={expires}",
                f"issued={issued}",
                "sse=aws:kms",
            ]
        )
        expected = hmac.new(
            self._signing_secret, canonical.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, provided)

    def lifecycle_policy(self) -> dict[str, object]:
        return {
            "bucket": self._bucket,
            "raw_glacier_transition_days": 7,
            "raw_expiration_days": self._raw_retention_days,
            "pitr_rpo_minutes": 15,
            "pitr_rto_minutes": 60,
        }
