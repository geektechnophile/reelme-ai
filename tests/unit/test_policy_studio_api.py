"""Policy Studio backend API tests: Layer 1 lock diff, KMS signing & rollback (S8-T6)."""

import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from services.cloud_api.admin.policies.service import PolicyStudioService

from dynamic_config_loader.signing import StaticKeyProvider, verify_payload_signature


def test_policy_studio_layer1_lock_signing_dryrun_and_rollback() -> None:
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    svc = PolicyStudioService(
        layer1_ceilings={"max_speed_mps": 15.0, "max_alt_agl_m": 120.0},
        signing_key=priv,
    )

    # Exceeding Layer 1 ceiling is blocked with explicit diff
    with pytest.raises(PermissionError, match="exceeds Layer 1 hard ceiling"):
        svc.sign_and_publish(
            policy_name="sport_action.yaml",
            raw_yaml_or_json="max_speed_mps: 25.0\nmax_alt_agl_m: 60.0\n",
            author="ops_lead",
        )

    # Valid edit signs via Ed25519 & verifies cleanly with dynamic_config_loader Root-of-Trust
    v1 = svc.sign_and_publish(
        policy_name="sport_action.yaml",
        raw_yaml_or_json="max_speed_mps: 12.0\nmax_alt_agl_m: 60.0\n",
        author="ops_lead",
    )
    canonical = json.dumps(v1.payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    assert verify_payload_signature(
        canonical, v1.signature_b64, v1.signed_by_key_id, StaticKeyProvider({v1.signed_by_key_id: pub}), allow_unsigned=False
    )
    assert svc.dry_run_preview(v1.payload, 15.0)["effective_speed_mps"] == 12.0

    # Publish v2 and rollback cleanly to v1 (stored immutably as v3)
    svc.sign_and_publish(
        policy_name="sport_action.yaml",
        raw_yaml_or_json="max_speed_mps: 10.0\nmax_alt_agl_m: 45.0\n",
        author="ops_lead",
    )
    v3 = svc.rollback(1, author="ops_lead")
    assert v3.version == 3
    assert v3.payload["max_speed_mps"] == 12.0
    assert len(svc.history) == 3
    assert len(svc.audit_entries) == 3

    with pytest.raises(KeyError):
        svc.rollback(99, author="ops_lead")
