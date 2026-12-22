"""Public API for dynamic-config-loader (BR-18)."""

from dynamic_config_loader.loader import ConfigLoadError, DynamicConfigLoader, ReadOnlyPolicyView
from dynamic_config_loader.merge import merge_layers
from dynamic_config_loader.models import (
    AcousticOverride,
    ConfigBundle,
    EffectivePolicySnapshot,
    PolicyLayer,
    SafetyProfilePatch,
    SignedConfigEnvelope,
)
from dynamic_config_loader.signing import (
    PublicKeyProvider,
    SignatureVerificationError,
    StaticKeyProvider,
    sign_payload,
    verify_payload_signature,
)

__all__ = [
    "AcousticOverride",
    "ConfigBundle",
    "ConfigLoadError",
    "DynamicConfigLoader",
    "EffectivePolicySnapshot",
    "PolicyLayer",
    "PublicKeyProvider",
    "ReadOnlyPolicyView",
    "SafetyProfilePatch",
    "SignatureVerificationError",
    "SignedConfigEnvelope",
    "StaticKeyProvider",
    "merge_layers",
    "sign_payload",
    "verify_payload_signature",
]
