# PIC Responsibility Matrix, Aviation Insurance Scope & Liability Waiver (`DRAFT`)

> **LEGAL NOTICE:** This document is an **engineering draft (`DRAFT v0.1`)** prepared for Sprint 0 / Gate 0 alignment. It is **NOT legal advice** and **MUST be reviewed, redlined, and approved by qualified Indian aviation & privacy legal counsel** before any physical flight trial (`Gate 5B`) or customer onboarding (`Gate 6`).

**Story:** `S0-T4` (`docs/compliance/pic_insurance_waiver_draft.md`)  
**Status:** `In Review` (Pending legal counsel redline)  
**Date:** December 22, 2026 | **Requirements:** `BR-12`, `BR-20`, `BR-21`, `BR-24`

---

## 1. Pilot-in-Command (PIC) Responsibility Matrix

| Duty / Authority | Mode A (`SOLO_REC_HANDS_FREE`, Non-Comm Nano/Micro) | Mode B (`SUPERVISED_COMMERCIAL`, Micro/Small DaaS) |
|---|---|---|
| Legal PIC Designation | Human recreational user holding beacon & phone app emergency controls | **Licensed Remote Pilot (RPL)** holding physical RF TX override |
| AI Role | Strictly advisory planner subordinate to guardrails & human override | Strictly advisory planner subordinate to guardrails & PIC override |
| Airspace & Local Police Check | System-enforced Green Zone check + user visual sky/crowd check | System check + DigitalSky/NPNT filing + PIC prior-permission verification |
| Visual Line of Sight (VLOS) | User maintains continuous awareness; software enforces VLOS cone | PIC + dedicated spotter maintain continuous VLOS |
| Bystander & Crowd Safety | User avoids crowds; software enforces `CROWD_DENSE` block + `≥98%` blur | PIC enforces clear-zone perimeter + DPDP notice board at venue |
| Emergency Action Authority | 1-tap `HOLD/LAND/RTH`, wrist beacon SOS, guarded 2-step `ESTOP` | Physical RF TX (`<50 ms`) supersedes all software immediately |
| Incident Reporting (24 h) | User reports via app incident workflow → platform black-box export | PIC + Operations Lead file statutory DGCA report within 24 h |

## 2. Aviation Insurance Requirements (Pre-Flight Gate Enforcement)
- **Mode B / Commercial Operations (Mandatory prior to `arm()`):**
  - Third-party aviation liability insurance policy (public bodily injury + property damage) valid for declared `UIN` & flight category.
  - Hull / payload coverage recommended for Small-class Profile B2 rigs.
  - Policy number, insurer name, coverage limit, and `expiry_utc` verified inside `PreflightAttestation` (`S8-T4`).
- **Mode A / Recreational Operations:**
  - Recommend personal/micro-UAS third-party liability add-on; mandatory where mandated by venue/park/state rules.

## 3. Customer / Operator Versioned Liability Waiver (`DRAFT` Key Clauses)
*(Stored as versioned document hash inside `consent_ledger`; user acceptance logged with timestamp prior to `arm()`.)*
1. **Nature of Autonomous Features:** Operator/customer acknowledges autonomous following, obstacle avoidance, and AI choreography are **assistive technologies** subject to physics, wind, lighting, thin-wire, bird, and sensor limitations — **not** guaranteed crash-proof.
2. **Human Supremacy & Duty of Care:** PIC remains solely responsible for maintaining VLOS, flying only in lawful airspace, respecting police/VIP/heritage bans, and executing emergency stop/override when unsafe.
3. **Prohibited Use:** No flight over dense uninvolved crowds, near airports/Tirumala/security installations without written statutory authorization, during heavy rain/storms exceeding `IP54+`, or while impaired.
4. **Media, Audio & Privacy Consent:** Operator/subject consents to 360° capture for reel generation, confirms authority/parental-guardian consent if any **minor** is a designated subject, and acknowledges bystanders are automatically anonymized (`≥98%` blur target) and ambient audio stripped by default.
5. **Data Retention & Erasure:** Clarifies raw 360° TTL retention window and one-tap DPDP right-to-erasure procedure.
6. **Limitation of Liability & Statutory Carve-Out:** Draft clause to be tailored by Indian counsel under the Consumer Protection Act / Indian Contract Act (no illegal exclusion of statutory liability or gross negligence).

## 4. Incident & Breach Response SLA (24 h Aviation / 72 h Data Breach)
1. **Preserve Black Box:** Freeze mission `AuditRecord` hash-chain, `manifest.json`, and telemetry logs immediately (`S14-T3`).
2. **Safety & Medical First:** Render aid; notify local emergency services if injury occurs.
3. **Aviation Authority Notification:** Report serious incidents/accidents per India Drone Rules 2021 (DigitalSky / DGCA timeline, internal SLA ≤24 h).
4. **Personal Data Breach Assessment:** Trigger DPDP Act/Rules notification workflow if unblurred personal data, biometrics, or account PII are exposed.
