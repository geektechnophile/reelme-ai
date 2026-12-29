"""Tests for S1-T5 Ed25519 DynamicConfigLoader (100% branch coverage target)."""

import threading

import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dynamic_config_loader import (
    ConfigLoadError,
    DynamicConfigLoader,
    SignatureVerificationError,
    SignedConfigEnvelope,
    StaticKeyProvider,
    sign_payload,
)


def _base_bundle_dict(version: int = 1, issued: int = 1000, expires: int = 2000, grace: int = 100) -> dict[str, object]:
    return {
        "bundle_id": "bnd_policy_main",
        "config_version": version,
        "issued_utc_s": issued,
        "expires_utc_s": expires,
        "grace_ttl_s": grace,
        "hardware_root": {
            "profile_id": "hw_root",
            "activity_profile": "sport_action",
            "max_speed_mps": 15.0,
            "max_alt_agl_m": 120.0,
            "min_safe_alt_agl_m": 1.0,
            "max_tilt_deg": 40.0,
            "max_descent_rate_mps": 6.0,
            "max_wind_mps": 12.0,
            "min_clearance_m": 2.0,
            "hard_stop_clearance_m": 1.0,
            "min_cell_voltage_v": 3.3,
            "reserve_energy_wh": 8.0,
            "min_gps_fix": 3,
            "min_sats": 6,
            "max_hdop": 2.5,
            "manual_heartbeat_timeout_ms": 2000,
            "link_loss_hover_wait_s": 10.0,
            "command_ttl_ms": 300,
            "telemetry_stale_ms": 600,
            "min_free_storage_mb": 1024,
            "vlos_max_range_m": 500.0,
            "allow_crowd_overflight": True,
            "bystander_blur_mandatory": False,
            "acoustic_quiet_profile": {
                "enabled": False,
                "max_tip_speed_ratio": 1.0,
                "min_standoff_m": 3.0,
            },
            "retention_ttl_days": 90,
        },
        "statutory_airspace": {
            "max_alt_agl_m": 60.0,
            "min_safe_alt_agl_m": 1.5,
            "allow_crowd_overflight": False,
            "bystander_blur_mandatory": True,
        },
        "dynamic_scene": {
            "max_speed_mps": 8.0,
            "acoustic_quiet_profile": {
                "enabled": True,
                "max_tip_speed_ratio": 0.75,
                "min_standoff_m": 8.0,
            },
        },
        "org_drone_profile": {
            # Attempts to LOOSEN ceiling & floor — must be ignored!
            "max_speed_mps": 20.0,
            "min_safe_alt_agl_m": 0.5,
            "allow_crowd_overflight": True,
            "bystander_blur_mandatory": False,
            "retention_ttl_days": 30,
            "acoustic_quiet_profile": {
                "max_tip_speed_ratio": 0.95,
                "min_standoff_m": 2.0,
            },
        },
        "mission_user": {
            "max_speed_mps": 6.0,
        },
    }


def _sign_bundle(data: dict[str, object], key: Ed25519PrivateKey, key_id: str = "dev-ca-1") -> SignedConfigEnvelope:
    payload = yaml.safe_dump(data, sort_keys=True)
    sig = sign_payload(payload.encode("utf-8"), key)
    return SignedConfigEnvelope(payload_yaml=payload, signature_b64=sig, key_id=key_id)


def test_tightest_wins_merge_and_readonly_view() -> None:
    priv = Ed25519PrivateKey.generate()
    keys = StaticKeyProvider({"dev-ca-1": priv.public_key()})
    loader = DynamicConfigLoader(keys, prod_mode=True, clock_fn=lambda: 1500.0)

    snap = loader.load_envelope(_sign_bundle(_base_bundle_dict(), priv))
    prof = snap.effective_profile
    assert snap.verified_signature is True
    assert prof.max_speed_mps == 6.0  # min(15, 8, 20, 6)
    assert prof.max_alt_agl_m == 60.0  # min(120, 60)
    assert prof.min_safe_alt_agl_m == 1.5  # max(1.0, 1.5, 0.5)
    assert prof.allow_crowd_overflight is False  # tightened by Layer 2
    assert prof.bystander_blur_mandatory is True  # tightened by Layer 2
    assert prof.retention_ttl_days == 30
    assert prof.acoustic_quiet_profile.enabled is True
    assert prof.acoustic_quiet_profile.max_tip_speed_ratio == 0.75
    assert prof.acoustic_quiet_profile.min_standoff_m == 8.0
    assert snap.effective_policy_hash.startswith("sha256:")

    ro = loader.read_only_view()
    assert ro.config_version == 1
    assert ro.effective_policy_hash == snap.effective_policy_hash
    assert ro.get_effective_profile().max_speed_mps == 6.0
    assert not hasattr(ro, "load_envelope")


def test_signature_tamper_unknown_key_and_unsigned_rules() -> None:
    priv = Ed25519PrivateKey.generate()
    other_priv = Ed25519PrivateKey.generate()
    keys = StaticKeyProvider({"dev-ca-1": priv.public_key()})
    prod_loader = DynamicConfigLoader(keys, prod_mode=True, clock_fn=lambda: 1500.0)

    # No snapshot loaded fails closed
    with pytest.raises(ConfigLoadError, match="No verified policy snapshot"):
        prod_loader.get_snapshot()

    # Unsigned rejected in prod
    raw_yaml = yaml.safe_dump(_base_bundle_dict())
    with pytest.raises(SignatureVerificationError, match="Unsigned"):
        prod_loader.load_envelope(SignedConfigEnvelope(payload_yaml=raw_yaml, signature_b64=None, key_id="dev-ca-1"))

    # Unsigned allowed only in dev (prod_mode=False)
    dev_loader = DynamicConfigLoader(keys, prod_mode=False, clock_fn=lambda: 1500.0)
    dev_snap = dev_loader.load_envelope(SignedConfigEnvelope(payload_yaml=raw_yaml, signature_b64=None, key_id="dev-ca-1"))
    assert dev_snap.verified_signature is False

    # Bad base64
    with pytest.raises(SignatureVerificationError, match="base64"):
        prod_loader.load_envelope(SignedConfigEnvelope(payload_yaml=raw_yaml, signature_b64="!!!bad!!!", key_id="dev-ca-1"))

    # Unknown key_id
    with pytest.raises(SignatureVerificationError, match="Unknown signing key_id"):
        prod_loader.load_envelope(_sign_bundle(_base_bundle_dict(), priv, key_id="unknown"))

    # Wrong signing key
    with pytest.raises(SignatureVerificationError, match="verification failed"):
        prod_loader.load_envelope(_sign_bundle(_base_bundle_dict(), other_priv))

    # Tampered payload after signing
    env = _sign_bundle(_base_bundle_dict(), priv)
    tampered = SignedConfigEnvelope(
        payload_yaml=env.payload_yaml.replace("max_speed_mps: 6.0", "max_speed_mps: 99.0"),
        signature_b64=env.signature_b64,
        key_id=env.key_id,
    )
    with pytest.raises(SignatureVerificationError, match="verification failed"):
        prod_loader.load_envelope(tampered)


def test_invalid_yaml_expiry_grace_and_anti_rollback() -> None:
    priv = Ed25519PrivateKey.generate()
    keys = StaticKeyProvider({"dev-ca-1": priv.public_key()})
    now = [1500.0]
    loader = DynamicConfigLoader(keys, prod_mode=True, clock_fn=lambda: now[0])

    # Invalid YAML payload
    bad_yaml = ":::invalid: [yaml"
    with pytest.raises(ConfigLoadError, match="Invalid policy bundle"):
        loader.load_envelope(
            SignedConfigEnvelope(
                payload_yaml=bad_yaml,
                signature_b64=sign_payload(bad_yaml.encode("utf-8"), priv),
                key_id="dev-ca-1",
            )
        )

    # expires <= issued
    with pytest.raises(ConfigLoadError, match="expires_utc_s"):
        loader.load_envelope(_sign_bundle(_base_bundle_dict(issued=2000, expires=1000), priv))

    # Expired past grace TTL on load
    with pytest.raises(ConfigLoadError, match="expired beyond grace TTL"):
        loader.load_envelope(_sign_bundle(_base_bundle_dict(issued=100, expires=200, grace=10), priv))

    # Valid load v2
    snap_v2 = loader.load_envelope(_sign_bundle(_base_bundle_dict(version=2, issued=1000, expires=2000, grace=100), priv))
    assert snap_v2.config_version == 2

    # Rollback v1 rejected & v2 retained
    with pytest.raises(ConfigLoadError, match="rollback rejected"):
        loader.load_envelope(_sign_bundle(_base_bundle_dict(version=1, issued=1000, expires=2000, grace=100), priv))
    assert loader.get_snapshot().config_version == 2

    # Active snapshot expires past grace TTL -> fail closed
    now[0] = 2200.0
    with pytest.raises(ConfigLoadError, match="expired past grace TTL"):
        loader.get_snapshot()


def test_atomic_concurrent_reload() -> None:
    priv = Ed25519PrivateKey.generate()
    keys = StaticKeyProvider({"dev-ca-1": priv.public_key()})
    loader = DynamicConfigLoader(keys, prod_mode=True, clock_fn=lambda: 1500.0)
    loader.load_envelope(_sign_bundle(_base_bundle_dict(version=1), priv))

    seen_versions: list[int] = []
    errors: list[Exception] = []

    def reader() -> None:
        try:
            for _ in range(100):
                seen_versions.append(loader.get_snapshot().config_version)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    def writer() -> None:
        try:
            for v in range(2, 12):
                loader.load_envelope(_sign_bundle(_base_bundle_dict(version=v), priv))
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=reader), threading.Thread(target=writer)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert loader.get_snapshot().config_version == 11
    assert all(v >= 1 for v in seen_versions)
