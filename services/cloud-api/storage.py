"""Multi-tenant S3 prefix isolation, KMS SSE encryption & lifecycle metadata (S14-T2-ST4)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PresignedObjectUrl:
    url: str
    bucket: str
    key: str
    sse_algorithm: str
    kms_key_id: str
    expires_in_s: int


class TenantIsolatedS3Store:
    """Strictly scopes S3 keys to tenants/<tenant_id>/... preventing cross-tenant reads/presigns."""

    def __init__(
        self,
        *,
        bucket: str,
        kms_key_id: str,
        endpoint_base: str,
        raw_retention_days: int = 30,
    ) -> None:
        self._bucket = bucket
        self._kms_key_id = kms_key_id
        self._endpoint_base = endpoint_base.rstrip("/")
        self._raw_retention_days = raw_retention_days

    def build_key(self, *, tenant_id: str, resource_kind: str, object_name: str) -> str:
        if not tenant_id or "/" in tenant_id or ".." in object_name:
            raise ValueError("Invalid tenant_id or object_name path traversal attempt")
        return f"tenants/{tenant_id}/{resource_kind}/{object_name}"

    def presign_object(
        self,
        *,
        caller_tenant_id: str,
        object_key: str,
        expires_in_s: int = 900,
    ) -> PresignedObjectUrl:
        expected_prefix = f"tenants/{caller_tenant_id}/"
        if not object_key.startswith(expected_prefix) or ".." in object_key:
            raise PermissionError(
                f"Cross-tenant access denied: tenant '{caller_tenant_id}' cannot access '{object_key}'"
            )
        return PresignedObjectUrl(
            url=f"{self._endpoint_base}/{self._bucket}/{object_key}?X-Amz-Expires={expires_in_s}",
            bucket=self._bucket,
            key=object_key,
            sse_algorithm="aws:kms",
            kms_key_id=self._kms_key_id,
            expires_in_s=expires_in_s,
        )

    def lifecycle_policy(self) -> dict[str, object]:
        return {
            "bucket": self._bucket,
            "raw_glacier_transition_days": 7,
            "raw_expiration_days": self._raw_retention_days,
            "pitr_rpo_minutes": 15,
            "pitr_rto_minutes": 60,
        }
