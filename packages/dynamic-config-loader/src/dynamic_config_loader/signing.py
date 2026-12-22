"""Ed25519 detached signature verification & pluggable public-key root (TPM/KMS/dev)."""

import base64
from typing import Protocol

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


class SignatureVerificationError(ValueError):
    """Raised when a signed policy bundle fails cryptographic verification."""


class PublicKeyProvider(Protocol):
    """Abstract root-of-trust (TPM/Secure Element on edge, KMS on cloud, dev CA locally)."""

    def get_public_key(self, key_id: str) -> Ed25519PublicKey: ...


class StaticKeyProvider:
    """In-memory pinned key map suitable for dev CA or pre-loaded KMS/TPM roots."""

    def __init__(self, keys: dict[str, Ed25519PublicKey]) -> None:
        self._keys = dict(keys)

    def get_public_key(self, key_id: str) -> Ed25519PublicKey:
        key = self._keys.get(key_id)
        if key is None:
            raise SignatureVerificationError(f"Unknown signing key_id: {key_id!r}")
        return key


def sign_payload(payload_bytes: bytes, private_key: Ed25519PrivateKey) -> str:
    """Create base64-encoded Ed25519 detached signature over raw payload bytes."""
    return base64.b64encode(private_key.sign(payload_bytes)).decode("ascii")


def verify_payload_signature(
    payload_bytes: bytes,
    signature_b64: str | None,
    key_id: str,
    key_provider: PublicKeyProvider,
    *,
    allow_unsigned: bool,
) -> bool:
    """Verify Ed25519 detached signature. Returns True if verified, False only if allowed unsigned."""
    if signature_b64 is None:
        if allow_unsigned:
            return False
        raise SignatureVerificationError("Unsigned policy bundle rejected (prod/strict mode)")

    try:
        signature = base64.b64decode(signature_b64, validate=True)
    except Exception as exc:
        raise SignatureVerificationError(f"Invalid base64 signature encoding: {exc}") from exc

    public_key = key_provider.get_public_key(key_id)
    try:
        public_key.verify(signature, payload_bytes)
    except InvalidSignature as exc:
        raise SignatureVerificationError(f"Ed25519 signature verification failed for key_id={key_id!r}") from exc
    return True
