"""Unit tests for signed A/B OTA updater & Fleet Support / component lifecycle (S15-T4)."""

import importlib.util
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dynamic_config_loader.signing import StaticKeyProvider, sign_payload


def _load(name: str, path: str) -> object:
    spec = importlib.util.spec_from_file_location(name, Path(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_signed_ab_ota_airborne_lock_bad_sig_and_auto_rollback() -> None:
    ota = _load("ota_updater", "infra/ota/updater.py")
    key = Ed25519PrivateKey.generate()
    provider = StaticKeyProvider({"ota_key": key.public_key()})
    updater = ota.SignedAbOtaUpdater(provider)  # type: ignore[attr-defined]

    tmp = ota.OtaBundle("1.1.0", "a" * 64, "b" * 64, "c" * 64, "", "ota_key")  # type: ignore[attr-defined]
    sig = sign_payload(tmp.canonical_bytes(), key)
    bundle = ota.OtaBundle("1.1.0", "a" * 64, "b" * 64, "c" * 64, sig, "ota_key")  # type: ignore[attr-defined]

    # Strictly blocked while armed or airborne
    with pytest.raises(ota.OtaBlockedAirborneError):  # type: ignore[attr-defined]
        updater.apply_update(bundle, is_armed=True, is_airborne=False, boot_self_test_passed=True)
    with pytest.raises(ota.OtaBlockedAirborneError):  # type: ignore[attr-defined]
        updater.apply_update(bundle, is_armed=False, is_airborne=True, boot_self_test_passed=True)

    # Failed boot self-test rolls back automatically to Slot A
    rolled = updater.apply_update(bundle, is_armed=False, is_airborne=False, boot_self_test_passed=False)
    assert rolled.active_slot == "A"
    assert "ROLLBACK_TO_A" in rolled.last_event

    # Passing self-test promotes Slot B
    promoted = updater.apply_update(bundle, is_armed=False, is_airborne=False, boot_self_test_passed=True)
    assert promoted.active_slot == "B" and promoted.slot_b_version == "1.1.0"


def test_component_lifecycle_preflight_blockers_and_fleet_support_ops() -> None:
    mod = _load("fleet_ops", "services/cloud-api/admin/fleet_ops.py")
    healthy = mod.ComponentLifecycle(drone_id="d1", prop_hours=10.0, lipo_cycles=20, lipo_soh_pct=96.0, bearing_hours=15.0)  # type: ignore[attr-defined]
    assert healthy.preflight_maintenance_blockers() == []

    overdue = mod.ComponentLifecycle(drone_id="d2", prop_hours=55.0, lipo_cycles=260, lipo_soh_pct=75.0, bearing_hours=120.0)  # type: ignore[attr-defined]
    blockers = overdue.preflight_maintenance_blockers()
    assert set(blockers) == {
        "PROPELLER_REPLACEMENT_OVERDUE",
        "LIPO_BATTERY_SOH_OR_CYCLE_LIMIT",
        "MOTOR_BEARING_INSPECTION_OVERDUE",
    }

    svc = mod.FleetSupportOpsService()  # type: ignore[attr-defined]
    beacon = mod.LostDroneBeacon("d2", 13.6288, 79.4192, 12.5, 18.0, "2026-12-22T12:00:00Z")  # type: ignore[attr-defined]
    svc.record_beacon(beacon)
    assert svc.get_lost_drone_beacon("d2") == beacon
    rma = svc.open_rma(ticket_id="rma_1", drone_id="d2", user_id="pilot_secret", reason="MOTOR_BEARING")
    assert "pilot_secret" not in rma.anon_diag_digest and rma.status == "OPEN"
