"""Atomic, lock-free DynamicConfigLoader with anti-rollback, TTL grace & read-only LLM view."""

import threading
import time
from collections.abc import Callable

import yaml
from pydantic import ValidationError

from drone_contracts.telemetry import SafetyProfile
from dynamic_config_loader.merge import merge_layers
from dynamic_config_loader.models import (
    ConfigBundle,
    EffectivePolicySnapshot,
    SignedConfigEnvelope,
)
from dynamic_config_loader.signing import PublicKeyProvider, verify_payload_signature


class ConfigLoadError(RuntimeError):
    """Raised on invalid, tampered, downgraded, or expired policy bundles."""


class ReadOnlyPolicyView:
    """Strictly read-only view handed to agentic-flight-director (Layer 6 — zero write APIs)."""

    def __init__(self, loader: "DynamicConfigLoader") -> None:
        self._get_snapshot = loader.get_snapshot

    @property
    def effective_policy_hash(self) -> str:
        return self._get_snapshot().effective_policy_hash

    @property
    def config_version(self) -> int:
        return self._get_snapshot().config_version

    def get_effective_profile(self) -> SafetyProfile:
        return self._get_snapshot().effective_profile.model_copy(deep=True)


class DynamicConfigLoader:
    """Verifies, merges, and atomically swaps signed layered policy bundles (BR-18)."""

    def __init__(
        self,
        key_provider: PublicKeyProvider,
        *,
        prod_mode: bool = True,
        clock_fn: Callable[[], float] = time.time,
    ) -> None:
        self._key_provider = key_provider
        self._prod_mode = prod_mode
        self._clock_fn = clock_fn
        self._write_lock = threading.Lock()
        # Atomic single-reference swap for lock-free concurrent readers.
        self._snapshot: EffectivePolicySnapshot | None = None

    def load_envelope(self, envelope: SignedConfigEnvelope) -> EffectivePolicySnapshot:
        """Verify, parse, anti-rollback check, merge, and atomically swap active snapshot."""
        payload_bytes = envelope.payload_yaml.encode("utf-8")
        verified = verify_payload_signature(
            payload_bytes,
            envelope.signature_b64,
            envelope.key_id,
            self._key_provider,
            allow_unsigned=not self._prod_mode,
        )

        try:
            raw_obj = yaml.safe_load(envelope.payload_yaml)
            bundle = ConfigBundle.model_validate(raw_obj)
        except (yaml.YAMLError, ValidationError) as exc:
            raise ConfigLoadError(f"Invalid policy bundle payload: {exc}") from exc

        now_s = int(self._clock_fn())
        if bundle.expires_utc_s <= bundle.issued_utc_s:
            raise ConfigLoadError("Bundle expires_utc_s must exceed issued_utc_s")
        if now_s > bundle.expires_utc_s + bundle.grace_ttl_s:
            raise ConfigLoadError(
                f"Policy bundle {bundle.bundle_id!r} expired beyond grace TTL "
                f"(now={now_s}, limit={bundle.expires_utc_s + bundle.grace_ttl_s})"
            )

        effective_profile, policy_hash = merge_layers(bundle)
        candidate = EffectivePolicySnapshot(
            bundle_id=bundle.bundle_id,
            config_version=bundle.config_version,
            effective_policy_hash=policy_hash,
            effective_profile=effective_profile,
            expires_utc_s=bundle.expires_utc_s,
            grace_ttl_s=bundle.grace_ttl_s,
            verified_signature=verified,
            key_id=envelope.key_id,
        )

        with self._write_lock:
            if self._snapshot is not None and candidate.config_version < self._snapshot.config_version:
                raise ConfigLoadError(
                    f"Config version rollback rejected: "
                    f"{candidate.config_version} < current {self._snapshot.config_version}"
                )
            # Atomic Python reference assignment for lock-free readers
            self._snapshot = candidate
        return candidate

    def get_snapshot(self) -> EffectivePolicySnapshot:
        """Lock-free read failing closed when no snapshot exists or grace TTL has elapsed."""
        snap = self._snapshot
        if snap is None:
            raise ConfigLoadError("No verified policy snapshot loaded (fail closed)")
        now_s = int(self._clock_fn())
        if now_s > snap.expires_utc_s + snap.grace_ttl_s:
            raise ConfigLoadError(
                f"Active policy snapshot {snap.bundle_id!r} expired past grace TTL (fail closed)"
            )
        return snap

    def read_only_view(self) -> ReadOnlyPolicyView:
        """Return immutable proxy safe for untrusted Layer 6 LLM consumers."""
        return ReadOnlyPolicyView(self)
