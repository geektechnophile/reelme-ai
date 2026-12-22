# India DPDP Act 2023 / Rules 2025 DPIA & Drone Regulatory Compliance Matrix

**Story:** `S0-T4` (`docs/compliance/dpdp_dpia_and_regulatory_matrix.md`)  
**Status:** `In Review` (Technical controls baselined; **requires Legal/Privacy Counsel sign-off**)  
**Date:** December 22, 2026 | **Requirements:** `BR-12`, `BR-13`, `BR-20`, `BR-21`

> **Timeline Note:** Core notice, consent, data-fiduciary safeguard, erasure, and penalty provisions under **India's Digital Personal Data Protection (DPDP) Act, 2023 & Rules, 2025** commence **May 13, 2027** (statutory penalties up to ₹200–250 crore for severe safeguard/breach/child-data failures). All DPDP engineering controls are scheduled **ahead** of May 2027 in Sprints 1–15.

---

## 1. Data Protection Impact Assessment (DPIA) — Personal Data Inventory

| Data Element | Category / Risk | Lawful Basis / Notice | Technical Safeguard | Retention / Deletion |
|---|---|---|---|---|
| **Selected Subject Video & Face** | Identifiable video (potentially biometric) | Explicit subject consent + versioned notice | Encrypted S3 SSE (KMS), tenant-isolated | Per tier TTL (7–90 d) or immediate erasure API |
| **Uninvolved Bystander Faces & Vehicle Plates** | **High risk** (public capture ≠ exempt!) | Legitimate minimization / anonymization prior to publish | **Automated blur (`≥98%` target)** before export (`S13-T2`); raw access restricted | Raw purged at TTL; blurred exports only |
| **Minor / Child Footage** | **Critical risk** (DPDP verifiable consent) | **Verifiable parent/guardian consent flag** required before designating minor (`S13-T2`) | No tracking/behavioral profiling; strict `consent_ledger` lock | Immediate purge on guardian withdrawal |
| **Ambient Microphone Audio** | High risk (private bystander speech) | Opt-in explicit audio consent flag | **Stripped by default** (`S13-T2`); zero ambient speech stored unless opted in | Tied to bundle TTL |
| **Re-ID Appearance Embeddings (OSNet)** | High risk (ephemeral biometric-like vector) | Session-only technical necessity | Encrypted **in-memory ephemeral store scoped to `session_id`** (`S12-T2`) | **Purged immediately on session close** |
| **Voice Prompts & Exact GPS (`Agentic AI`)** | Medium-high (cross-border cloud LLM transfer!) | Explicit AI feature notice | **`PIIScrubber`** strips IDs/names/audio PII & converts exact GPS to relative `(dx, dy)` before outbound LLM call (`S7-T1`) | Zero raw prompt PII sent to third-party LLM |
| **`CreatorStyleProfile` Memory** | Low-medium (preference profiling) | User opt-in (Layer 5) | Stored per `user_id`; never loosens safety Layers 1–4 (`S7-T4`) | One-tap delete under DPDP erasure API |
| **Hash-Chained Flight Black-Box Ledger** | Safety / aviation audit | Statutory / legal obligation | Stores operational hashes, IDs & pseudonymous refs (**no raw erased PII**) | Retained per aviation insurance/audit rule |

## 2. DPDP Technical Control Verification Map
- **Cascading Right-to-Erasure (`S13-T2`, `S14-T2`):** Single API deletes raw S3 segments, derived reels, thumbnails, CDN cache invalidations, `creator_style_profiles`, and ephemeral embeddings, recording an anonymized tombstone hash in `audit_ledger`.
- **Sensitive No-Capture Polygons (`S13-T2`):** Configurable exclusion masks for schools, private residences, hospitals, and religious sanctums.
- **Cross-Border Transfer Safeguard:** Restrict third-party cloud LLM calls strictly to `PIIScrubber`-sanitized payloads; keep raw 360° video storage in India region (e.g., `ap-south-1` / Mumbai/Hyderabad) by default for Indian tenants.

---

## 3. India DGCA — Drone Rules, 2021 Compliance Matrix

| Weight Class / Op Type | AUW | Type Certificate | UIN | RPL (Pilot Licence) | DigitalSky / Airspace | Insurance |
|---|---|---|---|---|---|---|
| **Nano** (Rec / Non-comm) | `≤250 g` | Exempt | Exempt | Exempt | Green Zone ≤120 m AGL (60 m in 8–12 km airport belt) | Recommended |
| **Micro** (Non-commercial, **Mode A**) | `>250 g – 2 kg` | Exempt | **Required** | Exempt *(strictly non-commercial)* | Same Green Zone; Yellow/Red require permission | Recommended |
| **Micro** (Commercial, **Mode B**) | `>250 g – 2 kg` | Exempt *(unless notified)* | **Required** | **Required** | DigitalSky + NPNT/Remote ID when notified (6-mo lead) | **Mandatory** |
| **Small** (Commercial, **Mode B / B2**) | `>2 kg – 25 kg` | **Required** | **Required** | **Required** | DigitalSky + NPNT/Remote ID when notified + spotter | **Mandatory** |

## 4. Dynamic Local Restrictions — Tirupati / Tirumala Operational Protocol
- Static DigitalSky maps alone are insufficient: **district police enforce temporary/permanent prior-permission bans and VIP no-drone orders** around **Tirupati Airport, Tirumala temple/hills, and security corridors** under BNS & DGCA authority.
- **System Control (`S5-T1`, `S8-T4`):** `AirspaceProvider` ingests a signed secondary **Local Police / VIP Restriction Overlay** alongside DigitalSky G/Y/R and TFRs/NOTAMs. If the local overlay cache is stale beyond its offline grace TTL, the Pre-Flight Gate **fails closed** (blocks `arm()`).
- **Heritage / Crowd Acoustic Politeness (`S9-T2`):** `CROWD_NEAR` and heritage park buffers automatically engage reduced-RPM tip-speed limits and widened horizontal stand-off distance.

## 5. Gate 0 Counsel Review Questions
1. Confirm exact India data-residency contract terms for cloud LLM vendors (or prioritize self-hosted vLLM in `ap-south-1`).
2. Confirm verifiable parent/guardian consent flow UX for DPDP minor subjects ahead of May 13, 2027.
3. Confirm whether commercial tourism pilot launches under **Micro `<2 kg`** vs **Small `>2 kg` Type-Certified** partner airframe.
