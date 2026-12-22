"""Policy Studio backend API: visual YAML/JSON edit, tightest-wins lock diff, KMS signing & rollback (S8-T6, BR-31)."""

import hashlib
import json
from dataclasses import dataclass
from typing import Any

import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dynamic_config_loader.signing import sign_payload


@dataclass(frozen=True)
class LayerLockDiff:
    field_path: str
    layer1_ceiling: float
    requested_value: float
    blocked: bool
    message: str


@dataclass(frozen=True)
class SignedPolicyRevision:
    version: int
    policy_name: str
    payload: dict[str, Any]
    canonical_digest_sha256: str
    signature_b64: str
    signed_by_key_id: str
    audit_note: str


class PolicyStudioService:
    """Non-developer policy authoring backend enforcing Layer 1-4 tightest-wins locks."""

    def __init__(
        self,
        *,
        layer1_ceilings: dict[str, float],
        signing_key: Ed25519PrivateKey,
        key_id: str = "dev-kms-ed25519-01",
    ) -> None:
        self._ceilings = dict(layer1_ceilings)
        self._key = signing_key
        self._key_id = key_id
        self._history: list[SignedPolicyRevision] = []
        self._audit: list[str] = []

    @property
    def history(self) -> tuple[SignedPolicyRevision, ...]:
        return tuple(self._history)

    @property
    def audit_entries(self) -> tuple[str, ...]:
        return tuple(self._audit)

    def parse_and_diff(self, raw_yaml_or_json: str) -> tuple[dict[str, Any], list[LayerLockDiff]]:
        parsed = yaml.safe_load(raw_yaml_or_json)
        if not isinstance(parsed, dict):
            raise ValueError("Policy document must be a mapping/object")
        diffs: list[LayerLockDiff] = []
        for field, ceiling in sorted(self._ceilings.items()):
            if field in parsed:
                req = float(parsed[field])
                is_blocked = req > ceiling
                diffs.append(
                    LayerLockDiff(
                        field_path=field,
                        layer1_ceiling=ceiling,
                        requested_value=req,
                        blocked=is_blocked,
                        message=(
                            f"Blocked: {field}={req} exceeds Layer 1 hard ceiling {ceiling}"
                            if is_blocked
                            else f"OK: {field}={req} <= Layer 1 ceiling {ceiling}"
                        ),
                    )
                )
        return parsed, diffs

    def dry_run_preview(self, payload: dict[str, Any], scenario_speed_mps: float) -> dict[str, object]:
        max_spd = float(payload.get("max_speed_mps", 0.0))
        clamped = scenario_speed_mps > max_spd
        return {
            "scenario_requested_speed_mps": scenario_speed_mps,
            "effective_speed_mps": min(scenario_speed_mps, max_spd),
            "would_clamp": clamped,
        }

    def sign_and_publish(self, *, policy_name: str, raw_yaml_or_json: str, author: str) -> SignedPolicyRevision:
        parsed, diffs = self.parse_and_diff(raw_yaml_or_json)
        blocked = [d for d in diffs if d.blocked]
        if blocked:
            raise PermissionError("; ".join(d.message for d in blocked))
        version = len(self._history) + 1
        canonical = json.dumps(parsed, sort_keys=True, separators=(",", ":")).encode("utf-8")
        sig_b64 = sign_payload(canonical, self._key)
        digest = hashlib.sha256(canonical).hexdigest()
        rev = SignedPolicyRevision(
            version=version,
            policy_name=policy_name,
            payload=parsed,
            canonical_digest_sha256="sha256:" + digest,
            signature_b64=sig_b64,
            signed_by_key_id=self._key_id,
            audit_note=f"published v{version} by {author}",
        )
        self._history.append(rev)
        self._audit.append(f"POLICY_PUBLISH:v={version}:by={author}:hash={digest[:12]}")
        return rev

    def rollback(self, target_version: int, *, author: str) -> SignedPolicyRevision:
        matches = [r for r in self._history if r.version == target_version]
        if not matches:
            raise KeyError(f"Policy version {target_version} not found")
        src = matches[0]
        new_ver = len(self._history) + 1
        rev = SignedPolicyRevision(
            version=new_ver,
            policy_name=src.policy_name,
            payload=dict(src.payload),
            canonical_digest_sha256=src.canonical_digest_sha256,
            signature_b64=src.signature_b64,
            signed_by_key_id=src.signed_by_key_id,
            audit_note=f"rollback to v{target_version} (stored as v{new_ver}) by {author}",
        )
        self._history.append(rev)
        self._audit.append(f"POLICY_ROLLBACK:from={new_ver - 1}:to={target_version}:by={author}")
        return rev
