"""Compatibility shim: the Ed25519 verifier now lives in the reliability kit."""

from reliability_kit.crypto.signing import (
    PublicKeyProvider,
    SignatureVerificationError,
    StaticKeyProvider,
    sign_payload,
    verify_payload_signature,
)

__all__ = [
    "PublicKeyProvider",
    "SignatureVerificationError",
    "StaticKeyProvider",
    "sign_payload",
    "verify_payload_signature",
]
