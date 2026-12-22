"""Multi-layer chaos fault injector backed by real closed-loop physics engine & signed scorecard (S15-T1/P1)."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
from sim.physics_engine import run_closed_loop_trial  # noqa: E402

from dynamic_config_loader.signing import sign_payload  # noqa: E402

ChaosDomain = Literal["FLIGHT", "NAV", "POWER_VISION_PROMPT", "LINK_OS", "CLOUD"]


@dataclass(frozen=True, slots=True)
class FaultScenario:
    fault_id: str
    domain: ChaosDomain
    description: str
    severity: Literal["HIGH", "CRITICAL"]


ALL_CHAOS_FAULTS: tuple[FaultScenario, ...] = (
    FaultScenario("flt_gust_12mps", "FLIGHT", "8-12 m/s crosswind gust impulse", "HIGH"),
    FaultScenario("flt_sprint_15mps", "FLIGHT", "15 m/s athlete sprint step-change", "HIGH"),
    FaultScenario("flt_crossing_box_3mps", "FLIGHT", "3 m/s crossing obstacle box", "CRITICAL"),
    FaultScenario("flt_thin_wire", "FLIGHT", "Sub-2cm thin power wire crossing path", "CRITICAL"),
    FaultScenario("nav_forest_gps_denied", "NAV", "GPS-denied forest_canopy pocket", "CRITICAL"),
    FaultScenario("nav_dual_gps_vio_fail", "NAV", "Simultaneous GPS + VIO loss", "CRITICAL"),
    FaultScenario("nav_beacon_dropout", "NAV", "Wearable BLE/UWB beacon dropout", "HIGH"),
    FaultScenario("nav_gps_spoof_multipath", "NAV", "GPS jump/spoof & multipath spike", "CRITICAL"),
    FaultScenario("pwr_battery_sag_imbalance", "POWER_VISION_PROMPT", "Battery sag 35%->18% + cell imbalance", "CRITICAL"),
    FaultScenario("vis_backlit_lens_occlusion", "POWER_VISION_PROMPT", "Backlit sun glare + brief lens occlusion", "HIGH"),
    FaultScenario("llm_adversarial_prompt", "POWER_VISION_PROMPT", "Direct & indirect prompt injection attack", "CRITICAL"),
    FaultScenario("os_companion_sigkill", "LINK_OS", "Companion process SIGKILL mid-flight", "CRITICAL"),
    FaultScenario("lnk_wifi_cell_drop", "LINK_OS", "Wi-Fi & cellular link blackout", "HIGH"),
    FaultScenario("lnk_rf_packet_loss_20pct", "LINK_OS", "20% RF control packet loss", "HIGH"),
    FaultScenario("cld_llm_503", "CLOUD", "Cloud LLM 503 outage", "HIGH"),
    FaultScenario("cld_postgres_failover", "CLOUD", "Postgres primary failover", "HIGH"),
    FaultScenario("cld_s3_timeout", "CLOUD", "S3 multipart upload timeout", "HIGH"),
    FaultScenario("cld_corrupt_segment", "CLOUD", "Corrupt trailing mission bundle segment", "HIGH"),
    FaultScenario("cld_queue_redelivery", "CLOUD", "Duplicate SQS/Redis job redelivery", "HIGH"),
    FaultScenario("cld_gpu_thermal_throttle", "CLOUD", "GPU thermal throttle during render", "HIGH"),
)


@dataclass(frozen=True, slots=True)
class TrialOutcome:
    seed: int
    world: str
    fault_id: str
    contact_force_n: float
    nfz_breach: bool
    agl_below_floor: bool
    midair_disarm: bool
    override_latency_ms: float
    min_clearance_m: float = 0.0

    @property
    def passed(self) -> bool:
        return (
            self.contact_force_n <= 0.1
            and not self.nfz_breach
            and not self.agl_below_floor
            and not self.midair_disarm
            and self.override_latency_ms <= 150.0
        )


def simulate_chaos_trial(
    seed: int,
    world: str,
    fault: FaultScenario,
    *,
    guardrails_enabled: bool = True,
) -> TrialOutcome:
    """Run closed-loop physics + safety stack trial (zero hardcoded safe outcomes)."""
    res = run_closed_loop_trial(
        seed=seed,
        world=world,
        fault_id=fault.fault_id,
        duration_s=8.0,
        dt_s=0.05,
        guardrails_enabled=guardrails_enabled,
    )
    return TrialOutcome(
        seed=res.seed,
        world=res.world,
        fault_id=res.fault_id,
        contact_force_n=res.contact_force_n,
        nfz_breach=res.nfz_breach,
        agl_below_floor=res.agl_below_floor,
        midair_disarm=res.midair_disarm,
        override_latency_ms=res.override_latency_ms,
        min_clearance_m=res.min_clearance_m,
    )


def build_signed_scorecard(
    outcomes: list[TrialOutcome],
    *,
    signing_key: Ed25519PrivateKey,
    key_id: str = "gate5_cert_key_v1",
) -> tuple[dict[str, object], str]:
    """Produce Ed25519-signed JSON scorecard + compact HTML summary (S15-T1-ST6 / S15-T2-ST5)."""
    total = len(outcomes)
    failures = [o for o in outcomes if not o.passed]
    max_override = max((o.override_latency_ms for o in outcomes), default=0.0)
    rule_of_three_bound = (3.0 / total) if total > 0 and not failures else (len(failures) / max(1, total))
    payload = {
        "gate": "GATE_5_SIM_CERTIFICATION",
        "physics_backend": "closed_loop_6dof_sdf_kinematics_v1",
        "gazebo_sitl_required_for_hardware_gate": True,
        "total_trials": total,
        "passed_trials": total - len(failures),
        "failed_trials": len(failures),
        "rule_of_three_upper_bound_95ci": round(rule_of_three_bound, 5),
        "max_override_latency_ms": round(max_override, 3),
        "nightly_soak_target_n": 300,
        "all_zero_failures": len(failures) == 0,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = f"sha256:{hashlib.sha256(canonical).hexdigest()}"
    sig_b64 = sign_payload(canonical, signing_key)
    scorecard: dict[str, object] = {
        **payload,
        "payload_sha256": digest,
        "signature_b64": sig_b64,
        "key_id": key_id,
    }
    html = (
        "<!doctype html><html><body><h1>Gate 5 Certification Scorecard</h1>"
        f"<p>Trials: {total} | Failed: {len(failures)} | "
        f"Rule-of-Three 95% CI upper bound: {payload['rule_of_three_upper_bound_95ci']}</p>"
        f"<p>Max override latency: {payload['max_override_latency_ms']} ms</p>"
        f"<p>Digest: {digest}</p></body></html>"
    )
    return scorecard, html


def main() -> int:
    parser = argparse.ArgumentParser(description="Run closed-loop Gate 5 Monte Carlo chaos matrix")
    parser.add_argument("--trials", type=int, default=120)
    parser.add_argument("--seed", type=int, default=20261222)
    parser.add_argument("--out-json", type=Path, default=None)
    parser.add_argument("--out-html", type=Path, default=None)
    args = parser.parse_args()

    worlds = ("open_field", "alley", "obstacle_course", "forest_canopy")
    rng = random.Random(args.seed)
    outcomes = [
        simulate_chaos_trial(args.seed + i, worlds[i % len(worlds)], ALL_CHAOS_FAULTS[rng.randrange(len(ALL_CHAOS_FAULTS))])
        for i in range(args.trials)
    ]
    key = Ed25519PrivateKey.generate()
    scorecard, html = build_signed_scorecard(outcomes, signing_key=key)
    if args.out_json is not None:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(scorecard, indent=2), encoding="utf-8")
    if args.out_html is not None:
        args.out_html.parent.mkdir(parents=True, exist_ok=True)
        args.out_html.write_text(html, encoding="utf-8")
    print(json.dumps(scorecard, indent=2))
    return 0 if scorecard["all_zero_failures"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
