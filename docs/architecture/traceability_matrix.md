# BR-01..BR-32 End-to-End Traceability Matrix (Gate 0 Baseline)

**Story:** `S0-T1` (`docs/architecture/`)  
**Status:** `In Review` (Drafted & audited against BRD/HLD/LLD v2.1; awaiting Architecture Review sign-off)  
**Date:** December 22, 2026  
**Source Documents:**
- `docs/drone_reel_me_brd.md` (v2.1)
- `docs/drone_reel_me_hld.md` (v2.1)
- `docs/drone_reel_me_15_sprints_lld_plan.md` (v2.1)

## Audit Summary
- **Total Business Requirements:** 32 (`BR-01`–`BR-32`)
- **Unresolved `"TBD"` References Found:** **0**
- **Orphan Requirements (no HLD component or LLD sprint):** **0**
- **Cross-Document Drift Checks:**
  - `ArbiterMode` state count: **11 states** (incl. `VIO_LOCAL_NAV`) across BRD, HLD §4, and LLD `S1-T2` / `S4-T1`.
  - Reel presets count: **6 presets** (incl. `horizon_flip`) across BRD, HLD §3.6, and LLD `S14-T1`.
  - Hardware encoder constraint: Orin Nano / RPi 5 **explicitly excluded** for onboard NVENC across HLD intro/§8 and LLD §3.2 / `S0-T2` / `S10-T2` / `S15-T5`.
  - `mission_042` schema: `schema_version: "1.1.0"` anchored at `HLD v2.1 §3.3` and validated in `LLD S1-T3`.

## Full Traceability Register

| BR ID | Requirement (Summary) | Priority | HLD v2.1 Anchor | LLD v2.1 Tasks | Gate | Verification / Test Artifact | Status |
|---|---|---|---|---|---|---|---|
| `BR-01` | Subject config & autonomous follow (live vision + beacon) | Must | §3.1, §3.4 | `S4-T2`, `S6-T2`, `S8-T3`, `S12-T1/T2/T3` | G1, G2, G5 | `test_gate1_follow.py`, `live_pose_provider` SITL test | Baselined |
| `BR-02` | Crash-safe raw 360° capture (fMP4/WAL + IMU) | Must | §3.5, §3.6 | `S10-T1`, `S10-T2`, `S11-T1` | G3 | `SIGKILL` recovery test (`≥97%` segments) | Baselined |
| `BR-03` | Automated multi-angle beat-synced reels | Must | §3.6 | `S12-T4`, `S13-T1`, `S13-T3`, `S14-T1` | G4 | `cut_plan.json` ±50 ms beat-sync & `ffprobe` | Baselined |
| `BR-04` | Raw 360° archive & resumable upload | Must | §3.6 | `S10-T2`, `S11-T2`, `S14-T2` | G3, G4 | Multipart disconnect/resume + SHA-256 test | Baselined |
| `BR-05` | Secure HTTPS/WSS PWA cockpit & WebRTC preview | Must | §3.1, §3.2 | `S8-T1`, `S8-T2`, `S8-T3`, `S8-T5` | G2 | Real-phone Chrome/Safari + `<200 ms` LAN WebRTC | Baselined |
| `BR-06` | Agentic AI autopilot & typed intent control | Must | §3.3 | `S6-T1`, `S7-T1`, `S7-T2`, `S8-T5` | G2 | `mission_042` schema test & offline fallback | Baselined |
| `BR-07` | Instant human/HW override & failsafes | Must | §1.3, §4 | `S3-T2`, `S4-T1`, `S8-T3`, `S15-T3` | G1, G2, G5B | `<20 ms` / `<150 ms` SW & `<50 ms` HW kill-switch | Baselined |
| `BR-08` | Multi-platform exports (`BT.709`, `-14 LUFS`, C2PA) | Must | §3.6 | `S13-T3`, `S14-T1`, `S14-T4` | G4 | `test_gate4_reels.py` (`≥95%` safe zone) | Baselined |
| `BR-09` | Virtual-first end-to-end validation | Must | §3.5 | `S0-T1`, `S1-T1`, `S2-T1..T4`, `S15-T2` | G0, G5 | `launch_sim.sh` & `test_gate5_certification.py` | Baselined |
| `BR-10` | Progressive real-world readiness gates | Must | §7 | `S2-T1`, `S15-T2`, `S15-T3`, `S15-T5` | G5, G5B, G6 | Signed Gate 5 → 5B (4-stage) → 6 dossiers | Baselined |
| `BR-11` | User & bystander 3D safety boundaries | Must | §3.3 | `S5-T1`, `S5-T2`, `S5-T3`, `S7-T2` | G2, G5 | `<0.05 m` ENU geodesic & `CROWD_DENSE` tests | Baselined |
| `BR-12` | Regulatory aviation compliance (Drone Rules 2021) | Must | §5 | `S0-T2`, `S0-T4`, `S15-T5` | G0, G6 | `dpdp_dpia_and_regulatory_matrix.md` & Gate 6 pack | Baselined |
| `BR-13` | Data ownership, retention TTL & deletion | Must | §3.6 | `S1-T4`, `S11-T1`, `S13-T2`, `S14-T2` | G3, G4, G6 | Cascading DB + S3 + CDN + embedding erasure test | Baselined |
| `BR-14` | Continuous 3D obstacle avoidance (thin-wire fusion) | Must | §3.4 | `S9-T1`, `S15-T1` | G3, G5 | `alley.sdf` & `obstacle_course.sdf` zero-collision | Baselined |
| `BR-15` | Anti-crash, dynamic Wh RTH & self-preservation | Must | §3.4 | `S3-T2`, `S3-T3`, `S5-T2`, `S9-T1` | G1, G5 | Shared `energy_model.py` + NED freefall tests | Baselined |
| `BR-16` | Deterministic signed policy safety backstop | Must | §1.2, §2 | `S1-T5`, `S5-T2`, `S7-T2`, `S9-T2` | G2, G5 | Ed25519 tamper/rollback + read-only LLM proxy | Baselined |
| `BR-17` | Objective virtual crash-stress certification | Must | §7 | `S15-T1`, `S15-T2` | G5 | STPA matrix + `N≥100` MC (`force>0.1 N` fail) | Baselined |
| `BR-18` | Zero hard-coding / signed dynamic config | Must | §2, §3.3 | `S1-T5`, `S3`–`S14`, DoD #6 | All | CI AST literal audit + Ed25519 tightest-wins tests | Baselined |
| `BR-19` | Zero-Trust AuthN, Pilot Mutex, MAVLink2, AI Sec | Must | §3.2, §3.4 | `S1-T5`, `S3-T2`, `S7-T3`, `S8-T1`, `S15-T4` | G2, G6 | 50+ red-team injection tests + JWT/replay suite | Baselined |
| `BR-20` | India DPDP Act 2023 / Rules 2025 compliance | Must | §3.3, §3.6 | `S0-T4`, `S7-T1`, `S12-T2`, `S13-T2`, `S15-T5` | G0, G4, G6 | `≥98%` blur audit + `PIIScrubber` spy + DPIA | Baselined |
| `BR-21` | Dynamic airspace, Pre-Flight Gate & police bans | Must | §3.1, §3.3 | `S0-T2`, `S5-T1`, `S8-T4`, `S15-T5` | G0, G2, G6 | Stale-cache `arm()` block + Tirupati/Tirumala NFZ | Baselined |
| `BR-22` | Multi-tenant cloud, Postgres/PostGIS, S3, billing | Must | §3.6 | `S1-T2`, `S11-T2`, `S14-T2` | G3, G4 | Cross-tenant isolation + DLQ/idempotency/refund test | Baselined |
| `BR-23` | OpenTelemetry, hash-chained black box & SLOs | Must | §2, §3.6 | `S1-T2`, `S7-T2`, `S14-T3` | G4, G6 | Ledger tamper verifier + `<5 min` incident drill | Baselined |
| `BR-24` | RT isolation, dual kill-switch, HIL & 4 stages | Must | §2, §3.4 | `S0-T3`, `S4-T1`, `S8-T3`, `S15-T3` | G0, G1, G5B | Isolated proc import gate + HIL/Stage 1–3 sign-off | Baselined |
| `BR-25` | Copyright-safe audio & platform export matrix | Must | §3.6 | `S13-T1`, `S14-T1` | G4 | `LICENSED_CATALOG`/`BYO_CUE_HANDOFF` + `ffprobe` | Baselined |
| `BR-26` | CI/CD supply chain, SBOM/Cosign, A/B OTA, ops | Must | §5, §6 | `S1-T1`, `S15-T4` | G6 | `Trivy`/SBOM/Cosign gate + bad-OTA rollback + lock | Baselined |
| `BR-27` | Hands-free solo mode, beacon, `IP54+`, `10–15 m/s` | Must | Intro, §3.1 | `S0-T2`, `S2-T2/T4`, `S4-T2`, `S8-T4/T5`, `S12-T3` | G0, G1, G2, G5 | `sprint_bike_15mps` + BT earbud + 10 s pre-flight | Baselined |
| `BR-28` | GPS-denied `VIO_LOCAL_NAV` & acoustic politeness | Must | §3.4, §4 | `S2-T2/T3`, `S4-T1`, `S9-T2/T3`, `S15-T1` | G1, G3, G5 | `forest_canopy` VIO backtrack + quiet zone test | Baselined |
| `BR-29` | Adaptive AI Director, `triggers`, `ActionEvent`, memory | Must | §3.3, §3.4 | `S1-T3`, `S7-T4`, `S12-T4` | G2, G4 | `backlit_golden_hour` replan + `SUMMIT_STOP` trigger | Baselined |
| `BR-30` | Trendy reel polish (6 presets) & direct publish | Must | §3.1, §3.6 | `S13-T4`, `S14-T1` | G4 | 6 presets (`horizon_flip`) + 5 polish stages + OAuth | Baselined |
| `BR-31` | Non-dev visual Policy Studio UI | Must | §3.1 | `S8-T6` | G2 | Diff block > Layer 1 + KMS mock sign + hot-reload | Baselined |
| `BR-32` | Multi-vendor FC conformance & 4D fleet contracts | Should | §3.4, §6 | `S1-T2`, `S3-T4`, `S6-T3`, `S14-T2` | G1, G4 | Shared `DroneAdapter` suite + 4D slot overlap tests | Baselined |

## Residual Open Decisions Tracked Outside Traceability (Non-TBD Blockers)
None are spec ambiguities — all three are scheduled **external gate inputs**:
1. Physical bench weighing/thermal test of final airframe + camera + beacon SKUs (`S0-T2` hardware procurement).
2. Legal counsel redline of draft liability waiver & Mode A/B commercial SKU launch selection (`S0-T4`).
3. Human Gate 0 sign-off (`docs/compliance/gate0_signoff_dossier.md`).
