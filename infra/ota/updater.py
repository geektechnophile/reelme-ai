"""Compatibility shim: the A/B OTA mechanics live in the reliability kit (component C86).

The kit owns the state machine; this module binds it to the repo's Ed25519 verifier so the
public class keeps its historical ``SignedAbOtaUpdater(key_provider)`` constructor.
"""

from __future__ import annotations

from reliability_kit.ota import (
    OtaBlockedAirborneError,
    OtaBundle,
    OtaDowngradeError,
    OtaSlotState,
    parse_semver,
    sha256_hex,
)
from reliability_kit.ota import SignedAbOtaUpdater as _KitOtaUpdater

from dynamic_config_loader.signing import PublicKeyProvider, verify_payload_signature


class SignedAbOtaUpdater(_KitOtaUpdater):
    """Kit updater bound to the repo key provider; signature checking is never optional."""

    def __init__(self, key_provider: PublicKeyProvider, state: OtaSlotState | None = None) -> None:
        self._keys = key_provider
        super().__init__(
            lambda payload, signature, key_id: verify_payload_signature(
                payload, signature, key_id, key_provider, allow_unsigned=False
            ),
            state,
        )


__all__ = [
    "OtaBlockedAirborneError",
    "OtaBundle",
    "OtaDowngradeError",
    "OtaSlotState",
    "SignedAbOtaUpdater",
    "parse_semver",
    "sha256_hex",
]
