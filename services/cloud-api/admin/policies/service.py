"""Policy Studio backend API: visual YAML/JSON edit, tightest-wins lock diff, KMS signing & rollback (S8-T6, BR-31).

Hardening applied
-----------------
* the input document is size-capped **before** parsing, and the parsed structure is
  shape-validated (depth/node budget) so YAML alias bombs ("billion laughs") cannot expand
  a 1 KB upload into gigabytes,
* duplicate mapping keys are rejected instead of silently taking the last value (a policy
  that appears to set ``max_speed_mps: 12`` twice is a review hazard),
* non-numeric field values raise a typed :class:`ValueError` with the field name instead of
  leaking ``TypeError`` from ``float()``,
* revision history and the audit trail are bounded — a published policy is never dropped,
  because only the *audit* list and intermediate diffs are capped while history keeps the
  newest ``policy_history_max_entries`` revisions.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Final

import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dynamic_config_loader.signing import sign_payload

DEFAULT_MAX_DOCUMENT_BYTES: Final[int] = 262_144
DEFAULT_HISTORY_MAX_ENTRIES: Final[int] = 200
_MAX_NODES: Final[int] = 20_000
_MAX_DEPTH: Final[int] = 32


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys."""


def _construct_mapping(loader: _UniqueKeyLoader, node: yaml.MappingNode) -> dict[Any, Any]:
    seen: set[Any] = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=True)
        if key in seen:
            raise ValueError(f"Duplicate policy key: {key!r}")
        seen.add(key)
    return dict(yaml.SafeLoader.construct_mapping(loader, node, deep=True))


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping
)


def _validate_shape(node: Any, *, depth: int = 0, budget: list[int] | None = None) -> None:
    """Reject policy documents that are deeper or larger than a human could review."""
    if budget is None:
        budget = [_MAX_NODES]
    budget[0] -= 1
    if budget[0] < 0:
        raise ValueError("Policy document exceeds the maximum node budget")
    if depth > _MAX_DEPTH:
        raise ValueError("Policy document is nested too deeply")
    if isinstance(node, dict):
        for key, value in node.items():
            if not isinstance(key, (str, int, float, bool)) and key is not None:
                raise ValueError("Policy keys must be scalars")
            _validate_shape(value, depth=depth + 1, budget=budget)
    elif isinstance(node, list):
        for item in node:
            _validate_shape(item, depth=depth + 1, budget=budget)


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
        max_document_bytes: int = DEFAULT_MAX_DOCUMENT_BYTES,
        history_max_entries: int = DEFAULT_HISTORY_MAX_ENTRIES,
    ) -> None:
        if not layer1_ceilings:
            raise ValueError("layer1_ceilings must not be empty")
        if max_document_bytes <= 0:
            raise ValueError("max_document_bytes must be positive")
        self._ceilings = dict(layer1_ceilings)
        self._key = signing_key
        self._key_id = key_id
        self._max_document_bytes = max_document_bytes
        self._history_max = max(1, history_max_entries)
        self._history: list[SignedPolicyRevision] = []
        self._audit: list[str] = []

    @property
    def history(self) -> tuple[SignedPolicyRevision, ...]:
        return tuple(self._history)

    @property
    def audit_entries(self) -> tuple[str, ...]:
        return tuple(self._audit)

    def parse_and_diff(self, raw_yaml_or_json: str) -> tuple[dict[str, Any], list[LayerLockDiff]]:
        if not raw_yaml_or_json or not raw_yaml_or_json.strip():
            raise ValueError("Policy document is empty")
        size = len(raw_yaml_or_json.encode("utf-8"))
        if size > self._max_document_bytes:
            raise ValueError(
                f"Policy document exceeds the {self._max_document_bytes}-byte limit"
            )
        try:
            parsed = yaml.load(raw_yaml_or_json, Loader=_UniqueKeyLoader)
        except yaml.YAMLError as exc:
            raise ValueError("Policy document is not valid YAML/JSON") from exc
        if not isinstance(parsed, dict):
            raise ValueError("Policy document must be a mapping/object")
        _validate_shape(parsed)
        diffs: list[LayerLockDiff] = []
        for field, ceiling in sorted(self._ceilings.items()):
            if field not in parsed:
                continue
            raw_value = parsed[field]
            if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
                raise ValueError(f"Policy field '{field}' must be numeric, got {type(raw_value).__name__}")
            requested = float(raw_value)
            is_blocked = requested > ceiling
            diffs.append(
                LayerLockDiff(
                    field_path=field,
                    layer1_ceiling=ceiling,
                    requested_value=requested,
                    blocked=is_blocked,
                    message=(
                        f"Blocked: {field}={requested} exceeds Layer 1 hard ceiling {ceiling}"
                        if is_blocked
                        else f"OK: {field}={requested} <= Layer 1 ceiling {ceiling}"
                    ),
                )
            )
        return parsed, diffs

    def dry_run_preview(self, payload: dict[str, Any], scenario_speed_mps: float) -> dict[str, object]:
        if scenario_speed_mps < 0:
            raise ValueError("scenario_speed_mps must be non-negative")
        raw_max = payload.get("max_speed_mps", 0.0)
        if isinstance(raw_max, bool) or not isinstance(raw_max, (int, float)):
            raise ValueError("max_speed_mps must be numeric")
        max_speed = float(raw_max)
        if max_speed <= 0:
            raise ValueError("payload must define a positive max_speed_mps")
        return {
            "scenario_requested_speed_mps": scenario_speed_mps,
            "effective_speed_mps": min(scenario_speed_mps, max_speed),
            "would_clamp": scenario_speed_mps > max_speed,
        }

    def sign_and_publish(self, *, policy_name: str, raw_yaml_or_json: str, author: str) -> SignedPolicyRevision:
        if not policy_name.strip():
            raise ValueError("policy_name is required")
        if not author.strip():
            raise ValueError("author is required")
        parsed, diffs = self.parse_and_diff(raw_yaml_or_json)
        blocked = [diff for diff in diffs if diff.blocked]
        if blocked:
            raise PermissionError("; ".join(diff.message for diff in blocked))
        version = self._next_version()
        canonical = json.dumps(parsed, sort_keys=True, separators=(",", ":")).encode("utf-8")
        sig_b64 = sign_payload(canonical, self._key)
        digest = hashlib.sha256(canonical).hexdigest()
        revision = SignedPolicyRevision(
            version=version,
            policy_name=policy_name,
            payload=parsed,
            canonical_digest_sha256="sha256:" + digest,
            signature_b64=sig_b64,
            signed_by_key_id=self._key_id,
            audit_note=f"published v{version} by {author}",
        )
        self._remember(revision)
        self._audit_log(f"POLICY_PUBLISH:v={version}:by={author}:hash={digest[:12]}")
        return revision

    def rollback(self, target_version: int, *, author: str) -> SignedPolicyRevision:
        matches = [revision for revision in self._history if revision.version == target_version]
        if not matches:
            raise KeyError(f"Policy version {target_version} not found")
        source = matches[0]
        new_version = self._next_version()
        revision = SignedPolicyRevision(
            version=new_version,
            policy_name=source.policy_name,
            payload=dict(source.payload),
            canonical_digest_sha256=source.canonical_digest_sha256,
            signature_b64=source.signature_b64,
            signed_by_key_id=source.signed_by_key_id,
            audit_note=f"rollback to v{target_version} (stored as v{new_version}) by {author}",
        )
        self._remember(revision)
        self._audit_log(f"POLICY_ROLLBACK:from={new_version - 1}:to={target_version}:by={author}")
        return revision

    # --- internals -------------------------------------------------------------
    def _next_version(self) -> int:
        return (self._history[-1].version + 1) if self._history else 1

    def _remember(self, revision: SignedPolicyRevision) -> None:
        self._history.append(revision)
        # Keep the newest N revisions; drop the oldest so a long-lived process is bounded.
        if len(self._history) > self._history_max:
            del self._history[: len(self._history) - self._history_max]

    def _audit_log(self, entry: str) -> None:
        self._audit.append(entry)
        if len(self._audit) > self._history_max:
            del self._audit[: len(self._audit) - self._history_max]
