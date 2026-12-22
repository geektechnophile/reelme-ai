# Safety Case Skeleton & Standards Alignment (ISO 21384-3 / SORA)

**Story:** `S0-T3` (`docs/safety_case/safety_case_skeleton.md`)  
**Status:** `In Review` (Living dossier — populated incrementally through Gates 0–6)  
**Date:** December 22, 2026

## 1. Top-Level Safety Claim
> *"When operated inside its approved Operating Mode (`Mode A` recreational Green Zone or `Mode B` supervised commercial VLOS), approved weather/`IP54+` envelope, and validated configuration, **drone-reel-me** prevents single-point software/AI/network failures from causing unmitigated third-party harm or NFZ incursion, verified objectively across simulation (`Gate 5`), HIL (`Gate 5B`), and progressive physical flight trials."*

## 2. Standards & Risk-Class Alignment Targets
| Standard / Framework | Relevance | Alignment Strategy |
|---|---|---|
| **India Drone Rules, 2021 (DGCA)** | Primary statutory jurisdiction | Dual Mode A (Nano/non-comm Micro) vs Mode B (Type Cert/UIN/RPL/NPNT/Remote ID for Small/comm) |
| **ISO 21384-3** (UAS Operational Procedures) | Operational safety, maintenance, PIC SOPs | Pre-Flight Gate (`S8-T4`), prop/LiPo lifecycle locks (`S15-T4`), incident reporting (`S0-T4`), progressive trials (`S15-T3`) |
| **JARUS SORA** (Conceptually: Ground & Air Risk Class) | Conceptual risk structuring for VLOS over uninvolved people | Low-GRC mitigation via `CROWD_DENSE` hard block, VLOS cone, acoustic stand-off, tethered/net stage gates; ARC via DigitalSky G/Y/R & TFR feed |
| **ISO 26262 / DO-178C (Principles Adapted)** | Architectural separation & traceability | Isolated Safety Kernel (`ADR-001`), ≥90% branch coverage on safety modules, Ed25519 config integrity, hash-chained audit ledger |

*(Formal third-party certification claim requires accredited DGCA / ISO assessment; this repository targets rigorous engineering alignment ahead of formal audit.)*

## 3. Evidence Tree by Gate
| Gate | Required Safety Evidence Artifact | Target Location | Status |
|---|---|---|---|
| **Gate 0** | STPA/FMEA register + safety skeleton + Mode A/B scope | `docs/safety_case/` | Drafted (pending Safety Officer sign-off) |
| **Gate 1** | Isolated Arbiter jitter/override KPIs, `transforms.py` tests, PX4 `SIGKILL` | `tests/scenarios/test_gate1_follow.py` | Planned (`S3`–`S4`) |
| **Gate 2** | AuthN/RBAC/replay tests, red-team 50+ AI prompts, Pre-Flight Gate block, real-phone HTTPS | `tests/scenarios/test_adversarial_prompts.py` | Planned (`S5`–`S8`) |
| **Gate 3** | Zero-collision `alley`/`obstacle_course`/`forest_canopy` VIO + WAL `SIGKILL` recovery | `tests/scenarios/` | Planned (`S9`–`S11`) |
| **Gate 4** | DPDP blur `≥98%`, tamper-evident black-box drill, 24 h memory/VRAM soak | `tests/metrics/test_gate4_reels.py` | Planned (`S12`–`S14`) |
| **Gate 5** | 100% STPA matrix + `0` failures in `N ≥ 100` Monte Carlo (`force > 0.1 N`, NFZ, AGL, `>150 ms`) | `tests/scenarios/test_gate5_certification.py` | Planned (`S15-T1/T2`) |
| **Gate 5B** | HIL (`<50 ms` HW kill-switch) + Stage 1 Tether + Stage 2 Net + Stage 3 Open-Field VLOS sign-offs | `docs/safety_case/field_trials/` | Planned (`S15-T3`) |
| **Gate 6** | Verified `drone_reel_me.params`, A/B OTA rollback proof, DGCA/DPDP launch checklist | `docs/hardware_handoff/`, `docs/compliance/` | Planned (`S15-T4/T5`) |

## 4. Open Safety Officer Action Items (Before Gate 0 Exit)
- Confirm acceptability of `H-01`–`H-12` S×L scoring and assign named owners.
- Confirm whether parachute recovery hardware is mandatory for Profile B2 AUW >3 kg flights near public parks.
- Sign `docs/compliance/gate0_signoff_dossier.md`.
