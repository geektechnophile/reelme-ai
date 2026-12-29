# drone-reel-me — Business Requirements Document (BRD)

**Document Version:** v2.1 (Enterprise Production & Problem-Statement Complete Baseline)  
**Supersedes:** Combined HLD & BRD v2.0 / v1.2 (split into standalone BRD & HLD)  
**Date:** December 22, 2026  
**Companion Specifications:**
- High-Level Design (HLD): `docs/drone_reel_me_hld.md` (v2.1)
- Low-Level Design & Execution Plan (LLD): `docs/drone_reel_me_15_sprints_lld_plan.md` (v2.1)

---

## 0. Version History (`v1.2` → `v2.0` → `v2.1`)

| Version | Key Changes |
|---|---|
| **v1.2** | Initial `BR-01`–`BR-18`, Zero Hard-Coding mandate, core product vision & decision rules. |
| **v2.0** | Enterprise production audit: added `BR-19`–`BR-26` (Security/AuthN, DPDP Act 2023/Rules 2025, Airspace/Pre-Flight Gate, Multi-Tenant Cloud/Billing, OTel/Black Box, RT/HIL/Field Gates, Audio Copyright/Export Matrix, Supply Chain/OTA); replaced subjective *"preventable crash"* wording with objective STPA + `N ≥ 100` Monte Carlo criteria; added monetization/PIC/insurance/governance. |
| **v2.1** | Split BRD from HLD; added **`BR-27`–`BR-32`** achieving full alignment across all 9 problem-statement pillars (Dual Mode A Solo Hands-Free vs Mode B Supervised DaaS, wearable beacon & `10–15 m/s` sport profile, GPS-denied `VIO_LOCAL_NAV` & acoustic politeness, adaptive closed-loop AI + `triggers` + style memory, trendy reel polish incl. `horizon_flip` + LUT/slow-mo/captions/cover/publish, Policy Studio UI, multi-vendor FC conformance & 4D fleet contracts). |

---

## 1. Problem Statement & Product Vision

### 1.1 Problem Statement
Solo travelers, athletes, and everyday creators cannot simultaneously focus on their activity, safely pilot a drone, capture multiple cinematic angles, and manually edit trendy vertical Instagram Reels—while existing follow-me drones rely on rigid, hard-coded flight modes, narrow single-angle cameras, and error-prone manual post-processing that risk crashes in dynamic environments.

### 1.2 Product Vision
**drone-reel-me** is a virtualization-first, modular, zero-hard-coding autonomous drone platform powered by **adaptive Agentic AI** (bounded by deterministic, cryptographically signed anti-crash/obstacle-avoidance guardrails and instant human/hardware override) that dynamically follows a configured person, executes natural-language flight instructions, captures continuous crash-safe raw 360° video, anonymizes unconsented bystanders, and automatically generates multiple ready-to-post 9:16 vertical social reels (Instagram Reels, YouTube Shorts, TikTok)—fully validated in digital-twin simulation before hardware build, and architected as plug-and-play reusable components for broader real-time enterprise drone applications.

---

## 2. Target Users, Dual Operating Modes & Commercial Model

### 2.1 Dual Operating Mode Lock & MVP Scope Boundary (Gate 0 Decision)

To satisfy **both** hands-free solo creators/athletes **and** strict aviation compliance without legal contradiction, the business explicitly defines two selectable operating modes (primary launch SKU ratified at **Gate 0**):

| Attribute | Mode A: Solo Recreational Hands-Free (`Profile B1`) | Mode B: Supervised Commercial / DaaS (`Profile B2`) | Post-v1.0 / Feature-Flagged Enterprise SKU |
|---|---|---|---|
| **Customer / Operator** | Solo traveler, athlete, everyday creator (**non-commercial Green Zone**) | Tourism/event/creator DaaS (**licensed PIC, spotter & RF TX hold authority** — zero burden on traveler!) | Telecom, solar, ag, security & multi-drone fleets |
| **Airframe Tier** | **Nano (`≤250 g`)** or **non-commercial Micro (`≤2 kg`)** (`IP54+`, backpackable; cloud/phone reel offload) | **Micro (`≤2 kg`)** or **Small (`>2 kg`)** w/ Orin NX/AGX + LiDAR + Insta360 | Mixed PX4 / ArduPilot / DJI fleet |
| **Regulatory Basis (IN)** | Drone Rules 2021: RPL exempt for Nano & non-commercial Micro (UIN still required >250 g) | Commercial RPL + UIN (+ Type Cert for Small), DigitalSky/NPNT, insurance | BVLOS / enterprise waivers |
| **Hands-Free UX** | Earbud wake-word voice + wrist **BLE/UWB/GPS beacon** (1-button Land/RTH) + quick auto-launch/land + 10 s smart pre-flight | Traveler wears beacon / taps subject once; operator supervises from tablet/RF TX | Automated fleet mission scheduler |
| **Speed / Activity** | Casual (`≤6 m/s`) + **Sport/Athlete (`10–15 m/s`**, braking-bounded) profiles | Same + dynamic crowd stand-off | Custom mission profiles |
| **Skills & Fleet** | 6 cinematic skills + adaptive aesthetic triggers | 6 cinematic skills + adaptive aesthetic triggers | `grid_scan`, `helical_inspect` (`enterprise_skills`), 4D swarm deconfliction (`enterprise_fleet`) |

### 2.2 Target Users
* Solo travelers, adventure seekers, vloggers, and high-speed athletes (runners, cyclists, skiers, hikers, skaters).
* Social media creators producing trendy, multi-angle vertical reels across Instagram, YouTube Shorts, and TikTok with zero manual editing.
* Supervised commercial/event operators & enterprise drone teams reusing the modular SDKs.

### 2.3 Monetization, Entitlements & Refund Policy
Exact pricing and limits live in dynamic config (never hard-coded):
* **Tiers & Entitlements:** `FREE_TRIAL`, `CREATOR_PRO`, `STUDIO_TEAM`, `ENTERPRISE` (governs concurrent drones, render resolution, watermark toggle, retention window, cloud LLM quota, feature flags).
* **Metering & Billing:** Per-job GPU render seconds, 360° stitching minutes, outbound cloud LLM tokens, S3 storage GB-hours, egress GB; pluggable payment gateway (UPI/Razorpay/Stripe) + GST invoice metadata (`tenant_id`, GSTIN, HSN/SAC).
* **Failed-Shoot / Failed-Render SLA & Refund Policy:** Automated credit reversal when a verified system fault prevents reel delivery; excludes pilot override or weather abort.

### 2.4 Legal Liability, PIC Boundary & Incident Reporting
* **Pilot-in-Command (PIC):** The human operator retaining authority (licensed PIC with RF TX in Mode B/commercial; recreational operator with beacon/app emergency controls in Mode A non-commercial Green Zone) remains the legal PIC. The Agentic AI is strictly advisory and subordinate to deterministic guardrails and human/hardware override.
* **Insurance & Waivers:** Pre-flight attestation stores versioned Terms of Service / liability waiver acceptance and (for commercial tiers) third-party aviation liability insurance policy + expiry verification.
* **Incident SLA:** Crash, flyaway, injury, or data-breach events trigger an automated black-box ledger export and statutory reporting checklist (e.g., 24-hour aviation authority reporting SLA + DPDP breach notification timer where personal data is exposed).

### 2.5 Primary User Journeys
1. **Smart Pre-Flight & Hands-Free Subject Lock:** Repeat solo users see a **10-second green/fix-1-item summary** (still server-enforced — live DigitalSky/TFR/local police airspace, weather/wind/rain/`IP54+`, battery SoH/cell ΔV, calibration, UIN/insurance/waiver, beacon/RC link, DPDP bystander notice). User locks subject by tapping the **live WebRTC preview** *or* pairing their **wearable BLE/UWB/GPS beacon**, then triggers quick auto-launch (or palm takeoff where hardware-certified).
2. **Hands-Free Autonomous Reel Session (Walk & High-Speed Sport):** Drone follows using fused **vision + optional wearable beacon** across `casual` or `sport_action (10–15 m/s)` profiles, maintains lock under tree canopies via **`VIO_LOCAL_NAV`**, pauses on crowd ambiguity, records crash-safe segmented fMP4/WAL footage, detects **action peaks** (jumps/sprints/summits), and allows mid-flight `Pause / Skip Step / Retry Shot / Stop Recording / Abort & Salvage Clip`.
3. **Adaptive AI Director Mode:** Operator speaks via **phone or Bluetooth earbud wake-word** (Web Speech or server-side Whisper fallback) — e.g., *"Orbit when I stop at the summit, then climb high for the drop."* Agent clarifies in 1 concise turn if ambiguous, applies erasable **`CreatorStyleProfile`** memory, scrubs PII/exact GPS before cloud LLM calls, evaluates **closed-loop lighting/framing adjustments**, validates event-triggered `FlightPlan.triggers` through deterministic guardrails, executes safely around obstacles, and logs an immutable `AuditRecord`.
4. **Manual Override & Emergency Recovery:** At any moment, touching virtual joysticks (with Screen Wake Lock active) or pressing the **wrist beacon SOS button** preempts AI. Operator may tap **1-tap `HOLD / LAND / RTH`**, trigger a **guarded 2-step `MOTOR-CUT E-STOP`**, or (Mode B / field tests) seize control instantly via the **physical RF RC transmitter**.
5. **Trendy, Privacy-Safe Post-Flight Polish & Direct Publish:** Segmented footage uploads resumable (multipart S3). Pipeline applies **DPDP bystander face/plate blur**, pairs **licensed catalog audio or BYO beat-cue handoff**, levels horizon using **camera IMU**, adds YAML-driven **LUT color grading, speed-ramps/slow-mo, transitions, auto-captions/hook titles, and AI cover thumbnail**, and renders 3–5 reels across **6 presets** (incl. `horizon_flip`) for review/re-trim and **one-tap mobile share-sheet or explicit OAuth draft publish** (Instagram Reels, YouTube Shorts, TikTok) while keeping raw 360° archive access.

---

## 3. Business Requirements Register (`BR-01` through `BR-32`)

| ID | Category | Requirement | Priority | Acceptance Criteria |
|---|---|---|---|---|
| **BR-01** | Tracking | Subject configuration & autonomous follow (live closed-loop vision) | Must | Operator taps subject on live preview (or pairs beacon); drone tracks continuously within configured framing band using vision pose (no sim GT in Gate 5) |
| **BR-02** | Capture | Full 360° crash-safe raw video capture | Must | Continuous 2:1 exposure-locked equirectangular video stored as segmented fMP4/MKV + WAL + IMU track + calibration; hard power loss loses ≤1 segment |
| **BR-03** | Editing | Automated multi-angle beat-synced reel generation | Must | Outputs 3–5 vertical 9:16 reels with smooth IMU-leveled virtual camera cuts aligned ±50 ms to licensed or BYO beat cues |
| **BR-04** | Data | Raw 360° footage access & resumable archive | Must | Unedited 360° bundle remains accessible within tenant retention TTL with multipart resumable cloud sync & SHA-256 integrity |
| **BR-05** | Control | Secure mobile PWA manual cockpit & live preview | Must | HTTPS/WSS React PWA with dual sticks, Wake Lock, tap-to-select, WebRTC live preview (`<200 ms` LAN), iOS Whisper STT fallback, and AuthN |
| **BR-06** | Autonomy | Agentic AI autopilot & intent control | Must | Pluggable LLM converts voice/text into strictly typed, allowlisted `FlightPlan` JSON (no raw dicts/PWM); offline degraded fallback |
| **BR-07** | Safety | Instant human/hardware override & failsafes | Must | Physical RF kill switch (`<50 ms`) & manual touch (`<20 ms` internal / `<150 ms` E2E) preempt AI; distinct `HOLD/LAND/RTH` vs 2-step `MOTOR-CUT E-STOP` |
| **BR-08** | Social | One-tap multi-platform social exports | Must | Exported MP4s satisfy per-platform profiles (IG Reels, YT Shorts, TikTok), `BT.709`, `-14 LUFS`, C2PA tags, and `≥95%` safe-zone framing |
| **BR-09** | Delivery | Virtual-first end-to-end validation | Must | Full stack validated in pinned PX4 SITL + Gazebo Harmonic + ROS 2 digital twin prior to hardware procurement |
| **BR-10** | Delivery | Real-world readiness gate | Must | Physical flight proceeds strictly through Gate 5 (Sim) → Gate 5B (HIL + Tether/Net/VLOS) → Gate 6 (Commercial Launch) |
| **BR-11** | Safety | User & bystander 3D safety boundaries | Must | Metric ENU/UTM-projected 3D geofence & NFZs, AGL terrain floor, wind-adjusted braking, VLOS & crowd-overflight hard block |
| **BR-12** | Compliance | Regulatory aviation compliance | Must | Weight class locked at Gate 0; adheres to India Drone Rules 2021 (Type Cert/UIN/RPL where required), insurance, and 24-hr incident reporting |
| **BR-13** | Privacy | Data ownership, retention & user control | Must | Tenant/user owns media, controls retention/sharing/deletion, with cascading DB + S3 + CDN + embedding erasure |
| **BR-14** | Safety | Continuous 3D obstacle avoidance | Must | Hybrid VFH/VO local-minima-free replanner fusing LiDAR + ToF/stereo/radar mitigates moving hazards, U-turns, thin wires, and glass |
| **BR-15** | Safety | Anti-crash, dynamic energy & self-preservation | Must | Monitors NED-safe descent/attitude, dynamic Wh RTH energy (SoH/temp/wind/cell ΔV), wind envelope, EKF/GPS, and autonomous PX4 companion-loss failsafe |
| **BR-16** | Safety | Deterministic signed policy safety backstop | Must | Policy-driven deterministic guardrail layer (Ed25519-signed, read-only to LLM) overrides AI on uncertainty, hazard, or sensor degradation |
| **BR-17** | Validation | Objective virtual crash-stress certification | Must | 100% deterministic STPA matrix + `0` objective failures across `N ≥ 100` Monte Carlo chaos runs (`force > 0.1 N`, NFZ, AGL, override `>150 ms`) + 24 h soak |
| **BR-18** | Architecture | Zero hard-coding / dynamic policy autonomy | Must | All thresholds, skills, geofences, presets, URLs, export rules & model bindings load via signed `dynamic-config-loader` under 6-layer tightest-wins precedence |
| **BR-19** | Security | Zero-Trust AuthN/AuthZ, Transport & AI Security | Must | TLS 1.3/WSS, OIDC/JWT + RBAC, single-pilot lease mutex, MAVLink2 signing, KMS/TPM root-of-trust, replay protection, and indirect prompt-injection defense |
| **BR-20** | Privacy | India DPDP Act 2023 / Rules 2025 Compliance | Must | Automated bystander face/plate blur (`≥98%`), notice/consent & child-guardian ledger, default ambient audio strip, PII/GPS scrub before cloud LLM, ephemeral Re-ID |
| **BR-21** | Airspace | Dynamic Airspace, Pre-Flight Gate & Remote ID | Must | Live DigitalSky G/Y/R + TFR + district police ban feeds (fail-closed if stale), NPNT & Remote ID hooks, server-enforced Pre-Flight Go/No-Go Gate blocking `arm()` |
| **BR-22** | Cloud / Biz | Multi-Tenant Cloud, Storage, Billing & Refunds | Must | Tenant-isolated Postgres/PostGIS + S3/CDN + async GPU queue (idempotency/DLQ), entitlements, metering, GST invoicing hooks & auto-refund on system fault |
| **BR-23** | Ops / SRE | Observability, Black-Box Ledger & SLOs | Must | OpenTelemetry tracing/metrics/JSON logs (`correlation_id`), Grafana/alerts, `99.9%` API SLO, PITR (`RPO ≤15m`, `RTO ≤60m`), SHA-256 hash-chained black-box ledger |
| **BR-24** | Safety | RT Isolation, Dual Kill-Switch, HIL & Field Stages | Must | Isolated 50 Hz Safety Kernel process (zero ML/LLM/Web imports), independent RF RC kill-switch, HIL verification, and 4-stage signed progressive flight trials |
| **BR-25** | Media / IP | Copyright-Safe Audio & Platform Export Matrix | Must | Zero bundled copyrighted trending music (`LICENSED_CATALOG` vs `BYO_CUE_HANDOFF`); YAML-driven per-platform specs, `-14 LUFS`, `BT.709`, C2PA tags |
| **BR-26** | Supply Chain | CI/CD, SBOM/Signing, A/B OTA & Fleet Maintenance | Must | Pinned lockfiles, SBOM/Trivy/Cosign gates, signed A/B OTA with auto-rollback (never airborne), admin/lost-drone UI, and prop/LiPo lifecycle arming locks |
| **BR-27** | Solo / Athlete | Hands-Free Solo Mode, Wearable Beacon & High-Speed Sport Profile | Must | Dual Mode A (Solo Recreational Nano/Micro) vs Mode B (Supervised DaaS); earbud wake-word voice, BLE/UWB/GPS beacon w/ Land/RTH button, `10–15 m/s` sport profile, `IP54+`, quick auto-launch/land, 10 s smart pre-flight summary |
| **BR-28** | Resilience | GPS-Denied VIO / Optical-Flow Nav & Acoustic Politeness | Must | `VIO_LOCAL_NAV` degraded-GPS mode (VIO + optical flow + AGL breadcrumb backtrack) avoids premature `EMERGENCY_LAND` in forests/alleys; crowd/heritage quiet stand-off acoustic envelope |
| **BR-29** | Agentic AI | Adaptive Closed-Loop Director, Triggers, Action Peaks & Memory | Must | `ActionEvent` peak detection, closed-loop lighting/framing/obstacle replanning (bounded by guardrails), declarative `FlightPlan.triggers`, 1-turn clarification, erasable `CreatorStyleProfile` memory |
| **BR-30** | Reel Polish | Trendy Post-Production Polish & Direct Social Publish | Must | 6 presets (restored `horizon_flip`), YAML LUT/color grading, optical-flow slow-mo/speed-ramps, transition pack, auto-captions/hook titles, AI cover thumbnail picker, native share-sheet & explicit OAuth draft publish |
| **BR-31** | Config UX | Non-Developer Policy Studio UI | Must | Visual config authoring web UI with schema validation, tightest-wins diff preview, sim dry-run, KMS/HSM Ed25519 signing, version history & rollback |
| **BR-32** | Enterprise | Multi-Vendor FC Conformance & Multi-Drone Fleet Contracts | Should | `ArduPilotAdapter` / `DjiSdkAdapter` stubs passing shared `DroneAdapter` conformance suite + feature-flagged 4D `AirspaceSlotReservation`, `FleetAssignment` & `SwarmDeconflictionService` contracts |

> **Engineering Note on Objective Crash Certification (Replaces v1.2 *"Preventable"* Wording):** Subjective exemptions are eliminated. In simulation (`Gate 5`), **any** unintended airframe contact (`force > 0.1 N` outside the landing zone), 3D NFZ breach, AGL floor violation, uncommanded disarm, or manual override `>150 ms` counts as a **FAIL**. Statistically, `0` failures in `N = 100` stratified Monte Carlo runs gives 95% confidence of `<3%` catastrophic rate (Rule of Three; nightly target `N ≥ 300` pre-launch for `<1%`). Physical hardware safety additionally relies on hardware kill-switch separation and progressive field gating (`Gate 5B`), acknowledging irreducible catastrophic hardware failures (e.g., snapped propeller, bird strike).

---

## 4. Business Logic & Decision Rules

### 4.1 Authority & Priority Policy (6-Tier)
1. **Priority 0 — `HARDWARE_RC`:** Physical TX / ELRS kill switch outside companion software; yields instantly (`<50 ms`).
2. **Priority 1 — `FAILSAFE`:** Critical energy/cell-sag RTH, attitude anomaly, EKF/GPS+VIO loss, link-loss timeout, or dual-confirmed `ESTOP` (latched; never auto-resumes mid-air).
3. **Priority 2 — `OBSTACLE_BRAKE`:** Imminent collision `< policy.hard_stop_clearance_m`; overrides AI/follow immediately; under `MANUAL`, brakes + warns by default.
4. **Priority 3 — `MANUAL_APP`:** Authenticated single-pilot lease holder preempts AI in `<20 ms` internal / `<150 ms` E2E (clamped at 3D geofence/AGL bounds).
5. **Priority 4 — `AGENT_CHOREOGRAPHY`:** Guardrail-approved, strictly typed `FlightPlan` steps & declarative triggers.
6. **Priority 5 — `AUTO_FOLLOW`:** Kalman-filtered live vision + optional beacon follow when no higher authority is active.

### 4.2 Policy Precedence Policy (`BR-18`)
All limits resolve **tightest-wins** (`min` ceilings, `max` floors) across 6 layers:
`Layer 1 (Immutable Hardware/TPM Root)` → `Layer 2 (Statutory DigitalSky/TFR/Police/NPNT/VLOS/Crowd)` → `Layer 3 (Dynamic Scene/Weather/Acoustic — tighten-only)` → `Layer 4 (Signed Org/Drone Profile)` → `Layer 5 (User Preferences & CreatorStyleProfile)` → `Layer 6 (Untrusted LLM — read-only, zero write access)`.  
Invalid signature, rollback attempt, or stale offline cache **fails closed** (blocks arming; holds/RTHs airborne).

### 4.3 Agentic AI, Guardrail & Tracking Business Rules
* **PII Scrubbing:** Strip user IDs/names/audio PII and convert exact GPS to relative offsets before outbound cloud LLM requests.
* **Adaptive Planning:** Declarative `FlightPlan.triggers` (enums only), 1-turn clarifying question on ambiguous requests, closed-loop lighting/framing/action replanning (always re-validated by guardrails), max 1 schema-repair retry → `hold_position` fallback.
* **Pre-Execution Validation:** AGL terrain floor, wind/mass-adjusted braking distance, metric ENU/UTM 3D geofence/NFZ + VLOS + `CROWD_DENSE` block, unified dynamic Wh RTH energy feasibility (`energy_model.py`).
* **Energy, Wind & Link-Loss:** Dynamic Wh energy + per-cell voltage floor (replaces static `30%`/`20%`/`25%`); `casual` vs `sport_action (10–15 m/s)` speed caps decoupled from wind-holding thrust reserve; link-loss triggers `HOVER` → wait → **NFZ-aware `RTH`** (never blind straight-line bypass). *(Numeric values are illustrative dev-policy defaults stored in signed YAML.)*
* **GPS-Denied Resilience & Acoustic Politeness:** Degraded GPS transitions to **`VIO_LOCAL_NAV`** (hold/follow/breadcrumb backtrack) when VIO/optical-flow is healthy; `CROWD_NEAR` / heritage zones apply quiet stand-off acoustic envelope.
* **Beacon Fusion, Action Peaks & Crowd Ambiguity:** Fuses live vision with optional wearable BLE/UWB/GPS beacon; emits `ActionEvent` peaks; pauses in `HOVER` and prompts pilot when ≥2 candidates match (unless disambiguated by paired beacon).
* **Pre-Flight Go/No-Go Policy:** Server blocks `arm()` until signed `PreflightAttestation` passes airspace, NPNT, weather/`IP54+`, battery SoH/cell ΔV, calibration, maintenance counters, storage, UIN/RPL/insurance/waiver (per Mode A/B), beacon/RC link, and DPDP notice. Repeat solo users see a **10 s green/fix-1-item summary**.

### 4.4 Media, Privacy, Copyright & Publish Rules
* **Crash-Safe Capture:** Segmented fMP4/MKV + WAL (`≤1` trailing segment lost on power cut), `<30 ms` max sync skew, multipart resumable S3 upload.
* **DPDP Privacy Redaction:** `≥98%` bystander face/license-plate blur for non-selected individuals, sensitive no-capture masking, default ambient audio strip, ephemeral session-scoped Re-ID embeddings, cascading erasure across DB/S3/CDN.
* **Copyright-Safe Audio:** Zero bundled unlicensed trending music; supports **`LICENSED_CATALOG`** (`license_id`, territory, expiry) and **`BYO_CUE_HANDOFF`** (attach trending audio natively inside social apps).
* **Trendy Polish & Direct Publish:** **6 signature presets** (incl. restored `horizon_flip`), YAML LUTs, optical-flow slow-mo/speed-ramps, transitions, auto-captions/hook titles, AI cover picker, 3-platform export matrix (`BT.709`, `-14 LUFS`, C2PA, `≥95%` safe zone), native share-sheet / explicit user-confirmed OAuth draft publish, and partial-clip salvage on mid-climax RTH.

---

## 5. Regulatory, Privacy & Compliance Requirements

### 5.1 India DGCA — Drone Rules, 2021 (Dual Mode A / B) & Local Airspace
* **Mode A — Solo Recreational Hands-Free (`Profile B1`):** Targets **Nano (`≤ 250 g`)** (exempt from Type Certification, UIN & RPL) or **non-commercial Micro (`> 250 g` to `2 kg`)** (requires UIN; **exempt from RPL strictly for non-commercial Green Zone use**).
* **Mode B — Supervised Commercial / DaaS (`Profile B2`):** An `x500` (~1.5 kg) carrying Insta360 X3/X4, ToF/LiDAR, Orin NX, and battery will **likely exceed `2 kg`** → **Small (`> 2 kg` to `25 kg`)** class requiring **Type Certification, UIN registration, and RPL** (even commercial Micro requires RPL). In DaaS, the operator holds the RPL, spotter, and RF TX.
* **Dynamic Airspace & Local Restrictions:** Live DigitalSky Green/Yellow/Red maps (Green up to 120 m AGL; 60 m AGL within 8–12 km of airports), TFRs/NOTAMs, NPNT artifacts (where mandated), and Remote ID broadcast fields.
* **Tirupati / Tirumala Operational Awareness:** District police enforce prior-permission bans and VIP no-drone orders covering Tirupati Airport, Tirumala hills, and security corridors under BNS & DGCA rules—ingested alongside Central Civil Aviation polygons.

### 5.2 Data Privacy — India DPDP Act, 2023 & DPDP Rules, 2025
* Commercial drone operators cannot rely on the domestic-purpose exemption, and public spaces do not exempt identifiable bystander footage as "publicly available." Core notice/consent/penalty rules commence **13 May 2027** (statutory penalties up to ₹200–250 crore for major safeguard, breach, or child-data failures).
* **Mandatory Controls:** Independent notice & consent, verifiable parent/guardian consent where minors are designated subjects, automated face/plate blur (`≥98%`), no-capture zones, default ambient audio strip, ephemeral Re-ID embeddings, cascading right-to-erasure, PII/GPS scrub before cloud LLM calls, and breach-notification playbooks.

---

## 6. Governance, Sign-Off Authority & Waiver Policy

| Gate | Required Approvers | Waivers Permitted? |
|---|---|---|
| **Gate 0** (Baseline Freeze) | Tech Lead, Safety Officer, Product Lead, Legal/Compliance | Non-safety commercial TBDs only |
| **Gate 1 / 5 / 5B** (Control / Chaos / Field) | Robotics/Sim Lead, Safety Officer (+ Licensed PIC for 5B) | **No** |
| **Gate 2** (Secure Cockpit & Policy Studio) | Security Lead, Frontend Lead, Safety Officer | **No** (TLS/AuthN/WebRTC/Pre-Flight) |
| **Gate 3** (Avoidance, VIO & Bundles) | Media Lead, Backend Lead | Minor upload perf only |
| **Gate 4** (Reels, Privacy, Cloud & SRE) | Media Lead, Cloud/SRE Lead, Privacy/Legal | Preset polish only (**no** DPDP/multi-tenant) |
| **Gate 6** (Commercial Launch) | Exec Sponsor, Legal/Compliance, Security, Safety Officer | **No** (regulatory/insurance/DPDP/OTA) |
