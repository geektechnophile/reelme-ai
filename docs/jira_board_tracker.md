# Live Project Board Tracker (Synced with Jira & Linear CSVs)

> **Connector Note:** Arena does not currently offer a live Jira Cloud connector (`jira` = unsupported), so this file + the `Status` column in `docs/drone_reel_me_jira_backlog.csv` and `docs/drone_reel_me_linear_backlog.csv` serve as the **single source of truth in Git**, updated on every development commit and ready for CSV import/sync.

**Last Updated:** December 22, 2026  
**Active Branch:** `arena/6979dc52-reelme-ai`  
**Active Sprint:** **Sprint 0 (`E1` — Gate 0 Baseline Freeze, Dual Mode & Feasibility)**  
**Overall Progress:** 15 / 315 Sub-tasks `Done` · 2 `In Review` · 1 `Blocked - Sign-Off` · 297 `Backlog`

---

## Global Epic Rollup (`E1`–`E8` · 384 Issues)

| Epic | Phase / Gate | Sprints | Status | Stories | Sub-tasks | Progress (Done / Total Sub-tasks) |
|---|---|---|---|---:|---:|---:|
| **`E1`** | Phase 0 — Gate 0 | S0 | **`In Progress`** | 4 | 18 | **15 / 18** *(83% drafted; human sign-off pending)* |
| **`E2`** | Phase 1 — Gate 1 | S1–S4 | `Backlog` | 17 | 90 | 0 / 90 |
| **`E3`** | Phase 2 — Gate 2 | S5–S8 | `Backlog` | 16 | 84 | 0 / 84 |
| **`E4`** | Phase 3 — Gate 3 | S9–S11 | `Backlog` | 7 | 34 | 0 / 34 |
| **`E5`** | Phase 4 — Gate 4 | S12–S14 | `Backlog` | 12 | 61 | 0 / 61 |
| **`E6`** | Phase 5 — Gate 5 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **`E7`** | Phase 5B — Gate 5B | S15 | `Backlog` | 1 | 6 | 0 / 6 |
| **`E8`** | Phase 6 — Gate 6 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **Total** | **8 Gates** | **16 Sprints** | — | **61** | **315** | **15 / 315** |

---

## Sprint 0 Kanban Board (`E1` — Gate 0)

### Story Summary
| Key | Story | Status | Sub-tasks Done | Deliverable(s) |
|---|---|---|---:|---|
| **`S0-T1`** | BRD/HLD Reconciliation & Traceability Freeze | `In Review` | 3 / 4 | `docs/architecture/traceability_matrix.md`, `adr-001..004.md` |
| **`S0-T2`** | Dual-Tier Airframe, `IP54+`, Compute & Camera SDK Spike | `In Progress` | 4 / 5 | `docs/hardware_handoff/feasibility.md` *(bench test pending HW)* |
| **`S0-T3`** | Initial STPA / FMEA Hazard Analysis & Safety Case Skeleton | `In Review` | 4 / 4 | `docs/safety_case/stpa_fmea_hazard_register.md`, `safety_case_skeleton.md` |
| **`S0-T4`** | Business Model Lock, DPDP DPIA & Legal Boundary | `In Review` | 4 / 5 | `docs/compliance/business_model_and_unit_economics.md`, `pic_insurance_waiver_draft.md`, `dpdp_dpia_and_regulatory_matrix.md`, `gate0_signoff_dossier.md` |

### Sub-task Board (`S0-*`, 18 Sub-tasks)

| Key | Sub-task Summary | Status | Deliverable / Blocker |
|---|---|---|---|
| `S0-T1-ST1` | Audit BR-01..BR-32 traceability (zero TBDs) | `Done` | `docs/architecture/traceability_matrix.md` |
| `S0-T1-ST2` | Author ADR-001 & ADR-002 | `Done` | `adr-001`, `adr-002` |
| `S0-T1-ST3` | Author ADR-003 & ADR-004 | `Done` | `adr-003`, `adr-004` |
| `S0-T1-ST4` | Run Architecture Review & sign-off | `In Review` | Pending Tech Lead review |
| `S0-T2-ST1` | Profile B1/B2 mass, thrust, power & thermal budget (`[EST]`) | `Done` | `feasibility.md` §1 |
| `S0-T2-ST2` | `IP54+` sealing & thermal derating bounds | `Done` | `feasibility.md` §2 |
| `S0-T2-ST3` | Insta360 `MediaSDK` vs open dual-fisheye vs UVC/RTSP spike | `Done` | `feasibility.md` §3 |
| `S0-T2-ST4` | Wearable BLE/UWB/GPS beacon & wrist SOS button eval | `Done` | `feasibility.md` §4 |
| `S0-T2-ST5` | Written go/no-go feasibility dossier | `In Review` | Pending physical bench weighing (`[EST]`→measured) |
| `S0-T3-ST1` | STPA unsafe control action workshop (8 UCAs) | `Done` | `stpa_fmea_hazard_register.md` §2 |
| `S0-T3-ST2` | S×L FMEA register (`H-01`–`H-12`) dual SW+HW mitigations | `Done` | `stpa_fmea_hazard_register.md` §3 |
| `S0-T3-ST3` | ISO 21384-3 / SORA risk-class skeleton | `Done` | `safety_case_skeleton.md` |
| `S0-T3-ST4` | Link hazards to test IDs (`S3`–`S15`) | `Done` | `stpa_fmea_hazard_register.md` §3 |
| `S0-T4-ST1` | Mode A/B launch tier & unit-economics model (`[EST]`) | `Done` | `business_model_and_unit_economics.md` |
| `S0-T4-ST2` | PIC, insurance & versioned liability waiver `DRAFT` | `Done` | `pic_insurance_waiver_draft.md` *(counsel review needed)* |
| `S0-T4-ST3` | India DPDP Act 2023 / Rules 2025 DPIA | `Done` | `dpdp_dpia_and_regulatory_matrix.md` §1–2 |
| `S0-T4-ST4` | Drone Rules 2021, Tirupati/Tirumala bans & May 2027 timeline | `Done` | `dpdp_dpia_and_regulatory_matrix.md` §3–4 |
| `S0-T4-ST5` | Gate 0 cross-functional sign-off (Product, Eng, Safety, Legal) | `Blocked - Sign-Off` | `gate0_signoff_dossier.md` *(human approvals required)* |

---

## Up Next
- **Human Review:** Sign off `docs/compliance/gate0_signoff_dossier.md` (Tech Lead, Safety Officer, Product Lead, Legal/Compliance).
- **Ready to Start Immediately (Virtual-First, Zero Hardware Needed):** **Sprint 1 (`E2`)** — Monorepo workspace, `pyproject.toml`/`uv.lock`, CI skeleton, frozen frame-safe `drone-contracts`, Ed25519 `dynamic-config-loader`, and TS/Zod codegen (`S1-T1`–`S1-T6`).
