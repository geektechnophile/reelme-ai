# Gate 0 Sign-Off Dossier — Baseline Freeze (`E1` / Sprint 0)

**Epic:** `E1` (Phase 0: Baseline Freeze, Dual Mode & Feasibility)  
**Gate:** **Gate 0**  
**Dossier Status:** **`IN REVIEW — PENDING HUMAN SIGN-OFF`**  
**Prepared Date:** December 22, 2026

> **Governance Rule (`BRD §6` / `LLD §6.2`):** No P0 Safety, Security, Airspace, or Privacy gate may be waived informally. Automated agents **cannot** sign human approval lines.

---

## 1. Deliverables Checklist

| Story | Deliverable File(s) | Automated / Engineering Verification | Sign-Off State |
|---|---|---|---|
| **`S0-T1`** | `docs/architecture/traceability_matrix.md`<br>`docs/architecture/adr-001-safety-kernel-isolation.md`<br>`docs/architecture/adr-002-dual-hardware-profiles.md`<br>`docs/architecture/adr-003-ipc-mavlink2-ros2.md`<br>`docs/architecture/adr-004-dual-operating-modes.md` | 32/32 `BR-*` mapped; 0 TBDs; 11 states & 6 presets synced; Orin Nano NVENC excluded | **Draft Complete — Pending Review** |
| **`S0-T2`** | `docs/hardware_handoff/feasibility.md` | Mass/power/thermal budgets (`[EST]`), `IP54+`, camera SDK matrix, beacon spec & Go/No-Go published | **Conditionally Complete — Bench Test Pending Hardware** |
| **`S0-T3`** | `docs/safety_case/stpa_fmea_hazard_register.md`<br>`docs/safety_case/safety_case_skeleton.md` | 8 UCAs, 12 hazards (`H-01`–`H-12`), dual SW+HW mitigations, ISO 21384-3/SORA skeleton | **Draft Complete — Pending Safety Officer Review** |
| **`S0-T4`** | `docs/compliance/business_model_and_unit_economics.md`<br>`docs/compliance/pic_insurance_waiver_draft.md`<br>`docs/compliance/dpdp_dpia_and_regulatory_matrix.md`<br>`docs/compliance/gate0_signoff_dossier.md` | Unit economics (`[EST]`), PIC/insurance/waiver DRAFT, DPDP DPIA, DGCA + Tirupati/Tirumala protocol | **Draft Complete — Pending Legal/Product Sign-Off** |

---

## 2. Formal Human Approver Sign-Off Table

| Role | Required Focus | Approver Name | Decision | Date |
|---|---|---|---|---|
| **Tech Lead** | ADRs 001–004, traceability, Sprint 1 readiness | *(Pending)* | `PENDING` | — |
| **Safety Officer** | STPA/FMEA (`H-01`–`H-12`), safety skeleton, parachute decision | *(Pending)* | `PENDING` | — |
| **Product Lead** | Mode A/B launch SKU lock, unit economics, pricing tiers | *(Pending)* | `PENDING` | — |
| **Legal / Compliance** | Waiver redline, DPDP DPIA, DGCA weight class, local police ban protocol | *(Pending)* | `PENDING` | — |

## 3. Transition Note to Sprint 1
Per `BR-09` (virtual-first validation), **Sprint 1 (`E2` software/CI/contracts/config-loader scaffolding)** involves **zero physical flight or hardware procurement** and may proceed immediately upon Tech Lead review, while formal **Gate 0 close-out** remains open until all four human signatures above are recorded.
