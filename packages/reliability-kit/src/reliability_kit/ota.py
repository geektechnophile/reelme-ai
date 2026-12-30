"""Signed A/B OTA updater with airborne lock and automatic rollback (component C86).

Two independent safety properties, in this order:

1. **Never flash in flight.** An armed or airborne aircraft refuses the update outright — a
   half-written rootfs on an airborne vehicle is not a recoverable state.
2. **Never silently downgrade.** A replay of an old *validly signed* bundle must not be able
   to roll the fleet back to a version with a known vulnerability.

Signature verification is injected (``verify_signature``) rather than imported, so the kit
stays independent of any particular key-management stack; ``infra/ota/updater.py`` binds it to
the repo's Ed25519 verifier.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Literal

_SHA256_HEX_RE: Final = re.compile(r"^[0-9a-f]{64}$")
_SEMVER_RE: Final = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:[-+][0-9A-Za-z.-]+)?$")


class OtaBlockedAirborneError(RuntimeError):
    """Raised if an OTA flash/switch is attempted while drone is armed or airborne."""


class OtaDowngradeError(ValueError):
    """Raised when a bundle would move the aircraft to an older version."""


def parse_semver(version: str) -> tuple[int, int, int]:
    """Parse ``MAJOR.MINOR.PATCH`` (prerelease/build metadata ignored for ordering)."""
    match = _SEMVER_RE.match(version.strip())
    if match is None:
        raise ValueError(f"Invalid semantic version: {version!r}")
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


@dataclass(frozen=True, slots=True)
class OtaBundle:
    version: str
    rootfs_sha256: str
    container_sha256: str
    model_weights_sha256: str
    signature_b64: str
    key_id: str

    def canonical_bytes(self) -> bytes:
        return json.dumps(
            {
                "version": self.version,
                "rootfs_sha256": self.rootfs_sha256,
                "container_sha256": self.container_sha256,
                "model_weights_sha256": self.model_weights_sha256,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")


@dataclass(slots=True)
class OtaSlotState:
    active_slot: Literal["A", "B"] = "A"
    slot_a_version: str = "1.0.0"
    slot_b_version: str | None = None
    last_event: str = "INIT"


SignatureVerifier = Callable[[bytes, str | None, str], bool]
"""``(payload_bytes, signature_b64, key_id) -> verified`` — raises on invalid signatures."""


class SignedAbOtaUpdater:
    """Enforces signature check, disarmed/grounded lock and BOOT self-test rollback."""

    def __init__(
        self,
        verify_signature: SignatureVerifier,
        state: OtaSlotState | None = None,
    ) -> None:
        if not callable(verify_signature):
            raise TypeError("verify_signature must be a callable (payload, signature, key_id)")
        self._verify = verify_signature
        self.state = state or OtaSlotState()

    def apply_update(
        self,
        bundle: OtaBundle,
        *,
        is_armed: bool,
        is_airborne: bool,
        boot_self_test_passed: bool,
    ) -> OtaSlotState:
        if is_armed or is_airborne:
            raise OtaBlockedAirborneError("OTA strictly forbidden while armed or airborne")

        self._verify(bundle.canonical_bytes(), bundle.signature_b64, bundle.key_id)

        # Verify SHA-256 format integrity (length *and* hex charset: a 64-char string of
        # non-hex characters previously passed and would fail only at flash time).
        for label, digest in (
            ("rootfs", bundle.rootfs_sha256),
            ("container", bundle.container_sha256),
            ("model_weights", bundle.model_weights_sha256),
        ):
            if not _SHA256_HEX_RE.match(digest):
                raise ValueError(f"Invalid {label} SHA-256 digest (expected 64 hex characters)")

        # Refuse silent downgrades: an attacker who can replay an old signed bundle must not
        # be able to roll the fleet back to a version with a known vulnerability.
        current_version = (
            self.state.slot_a_version
            if self.state.active_slot == "A"
            else (self.state.slot_b_version or self.state.slot_a_version)
        )
        if parse_semver(bundle.version) < parse_semver(current_version):
            raise OtaDowngradeError(
                f"Bundle {bundle.version} is older than active version {current_version}"
            )

        prev_slot = self.state.active_slot
        target_slot: Literal["A", "B"] = "B" if prev_slot == "A" else "A"
        if target_slot == "A":
            self.state.slot_a_version = bundle.version
        else:
            self.state.slot_b_version = bundle.version

        if not boot_self_test_passed:
            # Automatic rollback preserving previous known-good slot
            self.state.active_slot = prev_slot
            self.state.last_event = f"ROLLBACK_TO_{prev_slot}_AFTER_FAILED_BOOT_SELF_TEST"
            return self.state

        self.state.active_slot = target_slot
        self.state.last_event = f"PROMOTED_{target_slot}_{bundle.version}"
        return self.state


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
