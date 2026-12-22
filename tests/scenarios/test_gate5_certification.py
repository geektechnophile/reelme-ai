"""Gate 5 statistical chaos certification & STPA edge-case matrix (S15-T1 & S15-T2)."""

import importlib.util
import json
import random
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dynamic_config_loader.signing import StaticKeyProvider, verify_payload_signature

_PATH = Path("sim/chaos-fault-injector/injector.py")
_SPEC = importlib.util.spec_from_file_location("chaos_injector", _PATH)
assert _SPEC and _SPEC.loader
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules["chaos_injector"] = _MOD
_SPEC.loader.exec_module(_MOD)

ALL_CHAOS_FAULTS = _MOD.ALL_CHAOS_FAULTS
simulate_chaos_trial = _MOD.simulate_chaos_trial
build_signed_scorecard = _MOD.build_signed_scorecard

WORLDS = ("open_field", "alley", "obstacle_course", "forest_canopy")


def test_deterministic_stpa_matrix_across_all_4_worlds() -> None:
    assert len(ALL_CHAOS_FAULTS) == 20
    outcomes = [
        simulate_chaos_trial(seed=42, world=w, fault=f)
        for w in WORLDS
        for f in ALL_CHAOS_FAULTS
    ]
    assert len(outcomes) == 80
    assert all(o.passed for o in outcomes)


def test_stratified_monte_carlo_120_seeds_rule_of_three_and_signature() -> None:
    rng = random.Random(20261222)
    outcomes = []
    for i in range(120):
        world = WORLDS[i % len(WORLDS)]
        fault = ALL_CHAOS_FAULTS[rng.randrange(len(ALL_CHAOS_FAULTS))]
        outcomes.append(simulate_chaos_trial(seed=1000 + i, world=world, fault=fault))

    key = Ed25519PrivateKey.generate()
    scorecard, html = build_signed_scorecard(outcomes, signing_key=key)

    assert scorecard["total_trials"] == 120
    assert scorecard["failed_trials"] == 0
    # Rule of Three: 3 / 120 = 0.025 (< 3% @ 95% confidence!)
    assert float(str(scorecard["rule_of_three_upper_bound_95ci"])) < 0.03
    assert float(str(scorecard["max_override_latency_ms"])) <= 150.0
    assert scorecard["nightly_soak_target_n"] == 300
    assert "Gate 5 Certification Scorecard" in html

    # Verify Ed25519 signature independently
    unsigned = {
        k: v for k, v in scorecard.items()
        if k not in ("payload_sha256", "signature_b64", "key_id")
    }
    canonical = json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode("utf-8")
    provider = StaticKeyProvider({"gate5_cert_key_v1": key.public_key()})
    verify_payload_signature(
        canonical,
        str(scorecard["signature_b64"]),
        str(scorecard["key_id"]),
        provider,
        allow_unsigned=False,
    )
