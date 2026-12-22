# drone-reel-me — Enterprise Production Execution Plan & Low-Level Design (LLD)

**Document Version:** v2.1 (Enterprise Production-Grade + 100% Problem-Statement Alignment Across All 9 Pillars)  
**Supersedes:** v2.0 / v1.2  
**Date:** December 22, 2026  
**Status:** Draft for Architecture, Safety, Legal & Product Sign-Off (**Gate 0 Required Before Sprint 1**)  
**Target Environments:**
- **Profile A (Dev / Digital Twin):** Windows 11 + WSL2 Ubuntu 24.04 + Docker + 32 GB RAM + RTX 4070 Laptop GPU (8 GB VRAM, CUDA 12.4, `h264_nvenc`)
- **Profile B1 (Tier 1 — Backpackable Solo / Athlete Rig):** Streamlined **Nano (`≤250 g`) / Micro (`≤2 kg` non-commercial)** airframe, `IP54+`, lightweight dual-fisheye/360° module, optional wearable BLE/UWB/GPS beacon; offloads heavy stitch/blur/reframe to **Profile C / Phone**
- **Profile B2 (Tier 2 — Pro / Supervised DaaS Edge Rig):** **Small (`>2 kg`)** platform with **NVIDIA Jetson Orin NX / AGX** (ARM64, hardware NVENC/NVDEC) + solid-state LiDAR + Insta360 X3/X4 — *see §3.2 note on Jetson Orin Nano & Raspberry Pi 5 limitations*
- **Profile C (Enterprise Cloud Control Plane & Render Farm):** Containerized Linux/Kubernetes + GPU worker pool + PostgreSQL/PostGIS + S3-compatible Object Storage + CDN  
**Cadence Recommendation:** Sprint 0 (1–2 weeks freeze) + 15 Engineering Sprints + Gate 5B/Gate 6 Progressive Field Rollout (staffing-adjusted durations in §1.5)

---

## 0. Version History & Audit Disclosures (`v1.2` → `v2.0` → `v2.1`)

### 0.1 Companion HLD & BRD Traceability Reference

This LLD v2.1 is fully synchronized with standalone **`docs/drone_reel_me_brd.md` (v2.1)** and **`docs/drone_reel_me_hld.md` (v2.1)** covering **`BR-01` through `BR-32`**:
- Original `BR-01`–`BR-18` definitions are reconciled verbatim from BRD v2.1 §3; enterprise foundation additions are **`BR-19`–`BR-26`** (v2.0); problem-statement completion additions are **`BR-27`–`BR-32`** (v2.1), all mapped row-by-row in §6.1.
- New in **v2.1**: Dual Mode A (Solo Recreational Hands-Free) vs. Mode B (Supervised Commercial/DaaS) + `IP54+` & `10–15 m/s` sport profile (`S0-T2`, `S2-T2`), `ArduPilotAdapter`/`DjiSdkAdapter` conformance suite (`S3-T4`), **11-state `VIO_LOCAL_NAV` GPS-denied mode** + breadcrumb return (`S4-T1`, `S9-T3`), **`BeaconPoseProvider` + `ActionEvent` pose peaks** (`S12-T3`, `S12-T4`), **closed-loop aesthetic replanning + `FlightPlan.triggers` + `CreatorStyleProfile` + 1-turn clarification** (`S7-T4`), **earbud wake-word voice + 10 s smart pre-flight + Policy Studio UI** (`S8-T5`, `S8-T6`), **acoustic politeness** (`S9-T2`), **LUT/slow-mo/transition/caption/cover/share-sheet + restored `horizon_flip` (6 presets)** (`S13-T4`, `S14-T1`), **multi-drone 4D fleet contracts** (`S1-T2`, `S14-T2`), and staffing-adjusted velocity matrix (`§1.5`).

*(Note: All numeric examples in prose—e.g. `1.5 s`, `5 s`, `6 m/s`, `10–15 m/s`, `25%`/`20%`—are strictly illustrative dev-policy defaults stored in signed `sim/configs/` YAML, never literals in source code; enforced by CI AST check in DoD #6.)*

### 0.2 v1.2 → v2.0 Audit Remediation Summary

| # | v1.2 Gap / Defect | Severity | Fixed In (v2.0) |
|---|---|---|---|
| 1 | NED vs ENU `vz < -6.0 m/s` sign-inversion bug (misses freefall in NED; fires on fast climb) | **P0** | `S1-T2`, `S3-T1`, `S3-T2`, `S3-T3`, Appendix A |
| 2 | Missing `frame_id`, altitude datum (`AMSL`/`AGL`/`REL_HOME`), and `monotonic_ns` vs `utc_wall_ns` contradiction | **P0** | `S1-T2`, `S2-T3`, `S3-T2`, `S5-T2` |
| 3 | `BR-18` Zero Hard-Coding contradicted by magic numbers + Sprint 5 phrasing; `DynamicConfigLoader` had zero design | **P0** | §3.1, `S1-T5`, DoD #6/#12 |
| 4 | Battery threshold mismatch (`25%` guardrail reject vs `20%` RTH vs `35%→18%` sag) & static `%` energy model | **P0** | `S3-T3`, `S5-T2` |
| 5 | `ControlArbiter` omitted `BOOT`, `ESTOP`, and `OBSTACLE_AVOID` priority/transitions; blind `RTH` NFZ bypass | **P0** | `S4-T1`, `S5-T3`, `S8-T3` |
| 6 | CPython GIL/GC/asyncio in 50 Hz safety loop; missing RT process isolation & dual hardware kill-switch / RF RC override | **P0** | §3.3, `S4-T1`, `S15-T3` |
| 7 | Zero AuthN/AuthZ, RBAC, single-pilot session lock, TLS/WSS, MAVLink2 signing, KMS/TPM root-of-trust | **P0** | `S1-T5`, `S3-T2`, `S8-T1` |
| 8 | Mobile PWA served over plain `http://` (breaks Service Worker, mic, Web Speech, WebRTC Secure Context) | **P0** | §3.5, `S8-T1` |
| 9 | Missing WebRTC video preview/signaling/STUN/TURN tasks (operator flies `MANUAL` blind) | **P0** | `S8-T2` |
| 10 | Missing software-enforced Pre-Flight Go/No-Go checklist, weather/wind gate, and mid-flight plan controls | **P0** | `S8-T4` |
| 11 | Planar Shapely applied to WGS84 `(lat, lon)` degrees + missing 3D NFZ prisms, VLOS, live DigitalSky/TFR/police bans | **P0** | `S5-T1`, `S15-T5` |
| 12 | Missing HIL stage and progressive field-test protocol (SITL → outdoor straight jump) | **P0** | `S15-T3` |
| 13 | Missing India **DPDP Act 2023 / Rules 2025** privacy controls (bystander consent, face/plate blur, erasure, PII-to-LLM scrub) | **P0** | `S7-T1`, `S12-T2`, `S13-T2`, `S15-T5` |
| 14 | Late hardware/weight-class freeze (`S15-T3`); Jetson Orin Nano & RPi 5 lack NVENC; Insta360 SDK OS/arch limits | **P0** | `S0-T2`, §3.2, `S10-T2`, `S15-T5` |
| 15 | Missing contract types (`CommandSource`, `Violation`, `SafetyEvent`, `SafetyProfile`, `cut_plan.json`) & `dict[str, Any]` skill params | **P1** | `S1-T2`, `S1-T3`, `S6-T1` |
| 16 | Offline Sprint 12 vision tracker never bridged into live closed-loop `AUTO_FOLLOW` | **P1** | `S4-T2`, `S12-T3` |
| 17 | `raw_360.mp4` single-file corruption on crash/power loss; missing fMP4/WAL + resumable upload | **P1** | `S1-T4`, `S11-T1`, `S11-T2` |
| 18 | 6-face cubemap stitching missing compositor/AE-AWB lock/seam blend; gimbal horizon leveling using airframe `roll/pitch` | **P1** | `S10-T1`, `S10-T2`, `S13-T3` |
| 19 | Pure APF local-minima traps, 10 Hz `gpu_lidar` thin-wire blindness, 8–12 m/s wind gust vs 6 m/s follow speed cap | **P1** | `S2-T2`, `S4-T2`, `S9-T1` |
| 20 | `ROS 2 Jazzy` ↔ `MAVSDK` ↔ `FastAPI` IPC split-brain & `mobile_client/` directory drift | **P1** | §3.3, §3.4, `S2-T1` |
| 21 | Missing multi-tenancy, DB (Postgres/PostGIS), S3/CDN, async GPU worker queue, offline sync | **P1** | `S1-T2`, `S11-T2`, `S14-T2` |
| 22 | Missing OpenTelemetry observability, tamper-evident black-box flight ledger, SLIs/SLOs, error budgets | **P1** | `S7-T2`, `S14-T3`, §5 |
| 23 | Copyrighted "trending test track" audio risk; missing per-platform export specs, C2PA, loudness (`-14 LUFS`) | **P1** | `S13-T1`, `S14-T1` |
| 24 | Conflated business models, missing monetization/metering/refunds, tap-to-select subject, group/crowd UX, Wake Lock, iOS Speech fallback | **P1** | §1, `S0-T4`, `S6-T3`, `S8-T3`, `S8-T5`, `S14-T2` |
| 25 | Weak `0/20` Gate 5 statistics & subjective *"preventable collision"* loophole; missing soak/load/backend chaos | **P1** | `S14-T4`, `S15-T1`, `S15-T2` |
| 26 | Missing CI/CD, pinned lockfiles, SBOM/Cosign, signed A/B OTA rollback, admin console & component lifecycle tracking | **P1** | `S1-T1`, `S1-T6`, `S15-T4` |
| 27 | Missing STPA/FMEA safety case, PIC/insurance/incident SLA, team sizing & gate governance | **P2** | §1.4–1.5, `S0-T3`, §6.2 |

---

## 1. Business Model, Scope Boundary & Governance Assumptions (Gate 0 Inputs)

### 1.1 Primary Commercial Model & MVP Boundary

v1.2 mixed B2C owned-drone software, tourism/kiosk DaaS, BYOD creator SaaS, and enterprise inspection (`grid_scan`, `helical_inspect`). **Production rule:** one primary commercial model MUST be locked at **Gate 0** before Sprint 1 contracts freeze.

| Attribute | MVP v1.0 (Committed Scope) | Out of Scope / Post-v1.0 (Feature-Flagged SKU) |
### 1.1 Dual Operating Mode Lock & MVP Scope Boundary (Matches BRD v2.1 §2.1)

| Attribute | Mode A: Solo Recreational Hands-Free (`Profile B1`) | Mode B: Supervised Commercial / DaaS (`Profile B2`) | Post-v1.0 Enterprise SKU |
|---|---|---|---|
| **Target Customer** | Solo travelers, athletes, creators (**non-commercial Green Zone**) | Tourism/event DaaS (**operator holds RPL, spotter & RF TX**) | Telecom/solar/ag/fleet inspection |
| **Airframe / Durability** | **Nano (`≤250 g`) / Micro (`≤2 kg` non-commercial)**, `IP54+`, backpackable; cloud/phone render offload | **Micro (`≤2 kg`) / Small (`>2 kg`)**, Orin NX/AGX + LiDAR + Insta360 | Mixed PX4/ArduPilot/DJI |
| **Hands-Free & Speed** | Earbud wake-word + wrist **BLE/UWB/GPS beacon** (Land/RTH button) + quick auto-launch/land + `casual`/`sport_action (10–15 m/s)` + 10 s smart pre-flight | Tablet/RF TX supervised + same speed profiles | Automated scheduler |
| **Skills & Fleet** | 6 cinematic skills (`S6-T2`) + adaptive aesthetic triggers | Same | `grid_scan`, `helical_inspect` (`enterprise_skills`), 4D swarm slots (`enterprise_fleet`) |

### 1.2 Target Airframe & Regulatory Classification Decision (India DGCA Baseline)

Under India's **Drone Rules, 2021** (all-up weight including payload):
- **Nano (`≤ 250 g`):** Exempt from Type Certification and Remote Pilot License (RPL). Cannot realistically carry an `x500` frame + Insta360 X3/X4 + ToF/LiDAR + companion computer.
- **Micro (`> 250 g` to `2 kg`):** Requires UIN; **RPL mandatory for commercial use** (exempt only for non-commercial); Type Certification rules apply unless R&D exemption applies.
- **Small (`> 2 kg` to `25 kg`):** Requires **Type Certification, UIN registration, and RPL** for operations.

> **Mandatory Gate 0 Freeze:** Weigh the complete BOM (`airframe + battery + Insta360 X3/X4 + LiDAR/ToF + Jetson Orin NX + carrier + BEC + kill-switch relay`). An `x500` (~1.5 kg) **will likely exceed 2 kg**, pushing the product into **Small** class. Design budgets, BOM, and compliance timelines MUST lock the weight class in **Sprint 0**, not Sprint 15.

*(Regional Note — Tirupati / Tirumala Operations: Central Civil Aviation airspace classification and local district police restrictions can diverge. Tirupati district police enforce prior-permission rules and security bans around sensitive areas including Tirupati Airport, Tirumala hills, and VIP-visit corridors under Bharatiya Nyaya Samhita (BNS) & DGCA rules. `drone-safety-guardrails` must consume BOTH DigitalSky polygons and local/temporary police restriction feeds.)*

### 1.3 Monetization, Entitlements & Unit Economics Hooks

Schema and control-plane hooks built into `S1-T2` and `S14-T2` (exact pricing populated via dynamic config, never hard-coded):
- **Plan / Tier Entitlements:** `FREE_TRIAL`, `CREATOR_PRO`, `STUDIO_TEAM`, `ENTERPRISE` (enforces max concurrent drones, render resolution, watermark toggle, retention window, cloud LLM quota, feature flags).
- **Usage Metering Events:** GPU render seconds, 360° stitching minutes, outbound cloud LLM tokens, S3 storage GB-hours, egress GB.
- **Billing & Tax Hooks:** Pluggable payment gateway adapter (UPI/Razorpay/Stripe) + GST invoice metadata (`tenant_id`, GSTIN, HSN/SAC).
- **Failed-Shoot / Failed-Render SLA & Refund Policy:** Automatic credit reversal when a system fault (cloud render crash, verified software abort before capture, corrupted segment due to recorder bug) prevents reel delivery; explicit exclusion for pilot override / weather abort.

### 1.4 Legal Liability, PIC Boundary & Incident Reporting

- **Pilot-in-Command (PIC):** The licensed human operator retaining the physical RF override transmitter remains the legal PIC at all times. The Agentic AI Flight Director is strictly an **advisory maneuver planner** bounded by deterministic safety guardrails and hardware override.
- **Insurance & Waivers:** Pre-flight Go/No-Go gate (`S8-T4`) stores versioned Terms of Service / liability waiver acceptance and (for commercial tiers) third-party aviation liability insurance policy number + expiry verification.
- **Incident Reporting Workflow:** Crash/flyaway/injury/breach events trigger an immutable black-box export (`S14-T3`) and structured statutory reporting checklist (e.g., 24-hour aviation authority reporting SLA + DPDP breach notification timer where personal data is exposed).

### 1.5 Team Topology, Staffing-Adjusted Velocity & Gate Governance

| Staffing Profile | Sprint Length | Estimated Total (Gates 0–6) | Recommended Scope |
|---|---|---|---|
| **6–8 FTE Production Team** *(1–2 Robotics/FC, 1–2 Backend/Cloud/SRE, 1–2 CV/360°, 1 React/WebRTC, 1 Safety/Security/QA, Fractional Legal)* | **1–2 weeks / sprint** | **~6–9 months** (incl. HIL + field stages) | Full Mode A/B + Cloud + Gates 0–6 |
| **3-FTE Seed Team** | **2–3 weeks / sprint** | **~9–12 months** | One primary mode (A *or* B); defer `enterprise_skills` / `enterprise_fleet` |
| **Solo R&D Mode** | **2–4 weeks / sprint** | Profile A sim **Gates 0–3** first | Defer `S14-T2` cloud scale & `S15-T3` physical flight until safety/legal review |

- **Gate Sign-Off Authority:** No P0 Safety, Security, Airspace, or Privacy gate may be waived informally. Written sign-off owners are specified in §6.2.

---

## 2. 16-Phase Roadmap Overview (Sprint 0 + Sprints 1–15 + Progressive Field Release)

| Phase / Sprint | Title | HLD Phase | Primary Packages / Services | BR Coverage | Milestone Gate |
|---|---|---|---|---|---|
| **Sprint 0** | Architecture, Dual Mode A/B, Airspace & Business Freeze | Phase 0 | `docs/architecture`, `docs/safety_case`, `docs/compliance` | BR-09, BR-18, BR-20, BR-21, BR-24, BR-27 | **Gate 0:** BRD/HLD v2.1, Mode A/B + Profile B1/B2 (`IP54+`), SDK, DPIA & FMEA |
| **Sprint 1** | Monorepo, Frame-Safe Contracts, Signed Config Loader & CI | Phase 1 | `drone-contracts`, `dynamic-config-loader` | BR-09, BR-13, BR-18, BR-22, BR-32 | Contracts v1.1 (`triggers`, `VIO`, fleet stubs) + Config Signing + TS codegen |
| **Sprint 2** | Digital-Twin Sim (VIO, Beacon, Sport 15 m/s, Backlit) | Phase 1 | `sim-twin-harness` | BR-09, BR-10, BR-27, BR-28 | Gazebo + PX4 SITL + VIO/beacon/sport/canopy/backlit live |
| **Sprint 3** | FC Bridge, Multi-Vendor Conformance & Health Watchdog | Phase 1 | `drone-fc-bridge`, `drone-failsafe-monitor` | BR-07, BR-15, BR-18, BR-19, BR-32 | Signed MAVLink2 + ArduPilot/DJI conformance + dynamic RTH energy |
| **Sprint 4** | Isolated 11-State Arbiter & Beacon-Fused Follow-Me | Phase 1 | `drone-control-arbiter`, `apps/drone_reel_me` | BR-01, BR-07, BR-24, BR-27, BR-28 | **Gate 1:** 5-min follow, `<20 ms`/`<150 ms` override, `VIO_LOCAL_NAV` verified |
| **Sprint 5** | Deterministic Safety Guardrails, 3D Geofence & Airspace | Phase 2 | `drone-safety-guardrails` | BR-11, BR-15, BR-16, BR-18, BR-21, BR-28 | Projected 3D NFZ/AGL/wind-braking/acoustic stand-off 100% enforced |
| **Sprint 6** | Parameterized Flight Skill Library (Feature-Flagged) | Phase 2 | `flight-skill-library` | BR-01, BR-06, BR-18, BR-32 | 6 MVP skills typed; enterprise & 4D fleet stubs flagged |
| **Sprint 7** | Adaptive Agentic AI Director, Triggers, Style Memory & Red-Team | Phase 2 | `agentic-flight-director` | BR-06, BR-11, BR-16, BR-19, BR-20, BR-29 | Aesthetic replan + triggers + Q&A + style memory + 100% injection blocked |
| **Sprint 8** | Secure PWA, WebRTC, Earbud Voice, 10 s Pre-Flight & Policy Studio | Phase 2 | `services/gateway`, `apps/operator-pwa`, `apps/policy-studio` | BR-05, BR-06, BR-07, BR-19, BR-21, BR-24, BR-27, BR-31 | **Gate 2:** Real phone HTTPS/WSS + live WebRTC + earbud voice + Policy Studio |
| **Sprint 9** | 3D Obstacle Avoidance, GPS-Denied VIO & Acoustic Politeness | Phase 2 / 5 | `drone-obstacle-avoid`, `scene-env-classifier` | BR-14, BR-15, BR-16, BR-18, BR-21, BR-28 | Zero alley/course/canopy collisions; VIO backtrack + quiet zone active |
| **Sprint 10** | Virtual 360° Rig, Dual-Fisheye Adapter & Encoder Abstraction | Phase 3 | `video-360-stitcher` | BR-02, BR-04, BR-18 | 2:1 equirectangular w/ AE/AWB lock + NVENC/CPU/cloud fallback |
| **Sprint 11** | Crash-Safe Segmented Mission Bundle & Offline Cloud Sync | Phase 3 | `mission-bundle-sdk` | BR-02, BR-04, BR-13, BR-22 | **Gate 3:** `<30 ms` sync drift + power-loss safe + resumable upload |
| **Sprint 12** | ±180° Tracker, Beacon Fusion, Action Peaks & Live Vision Bridge | Phase 4 | `vision-subject-tracker` | BR-01, BR-03, BR-20, BR-27, BR-29 | ±180° lock, re-ID ≤2 s, beacon + `ActionEvent` + live `AUTO_FOLLOW` |
| **Sprint 13** | Beat-Sync Director, DPDP Blur, Reframer & Polish Engine | Phase 4 | `media-beat-director`, `privacy-compliance`, `ai-reframe-engine` | BR-03, BR-08, BR-20, BR-25, BR-30 | Royalty-safe `cut_plan` + blur + IMU + LUT/slow-mo/transitions/captions/cover |
| **Sprint 14** | 6 Presets, Publish, Cloud SaaS, Fleet Stubs, Black Box & SRE | Phase 4 | `services/cloud-api`, `services/render-worker`, `ai-reframe-engine` | BR-03, BR-04, BR-08, BR-22, BR-23, BR-25, BR-30, BR-32 | **Gate 4:** ≥95% safe zone, `<60 s`/reel, share/OAuth, DB/S3/OTel/soak green |
| **Sprint 15** | Multi-Layer Chaos, HIL, Progressive Field, OTA & Launch Pack | Phase 5 & 6 | `chaos-fault-injector`, `sim-twin-harness`, `infra/`, `docs/hardware_handoff/` | BR-09, BR-10, BR-12, BR-17, BR-21, BR-24, BR-26, BR-28 | **Gate 5** (`N≥100`) → **Gate 5B** (HIL + Tether/Net/VLOS) → **Gate 6** (Launch) |

---

## 3. Architecture Principles, Tech Stack & Unified Layout

### 3.1 Dynamic Configuration & Safety Policy Precedence Mandate (`BR-18`)

Zero magic numbers, static flight rules, fixed skill lists, fixed geofences, fixed URLs, fixed LLM names, fixed export rules, or static reel timings may exist in application code. **All runtime parameters load via `packages/dynamic-config-loader` with cryptographic Ed25519 signature verification.**

**Tightest-Wins Safety Policy Precedence (Immutable Bottom → Tightening Top):**

```text
Layer 1 (Root, Immutable)   : Hardware / Firmware / TPM-Sealed Physics Limits
                              (max thrust, airframe weight class, min motor-safe alt, hardware cut)
         │  (may only tighten, never loosen)
Layer 2 (Statutory)         : Live Regulatory & Airspace Feed
                              (DigitalSky G/Y/R, TFRs, police no-drone orders, NPNT, VLOS, crowd ban)
         │  (may only tighten, never loosen)
Layer 3 (Dynamic Sensing)   : Scene & Weather Hazard Classifier
                              (NARROW_ALLEY, CROWD_DENSE, WATER_BODY, LOW_VISIBILITY, wind gusts)
         │  (may only tighten, never loosen)
Layer 4 (Fleet / Org Policy): Tenant / Drone-Profile Signed YAML
                              (org max alt/speed, RTH margin, privacy blur mandatory, retention TTL)
         │  (may only tighten, never loosen)
Layer 5 (Mission / User)    : Operator Preferences (subject distance, style, reel preset)
         │
Layer 6 (Untrusted Advisory): LLM Agent Output (READ-ONLY access to Layers 1–5; ZERO write access)
```

*Conflict resolution rule:* For every safety scalar (e.g. `max_speed_mps`, `max_alt_m`), take `min(...)` across Layers 1–5; for every floor scalar (e.g. `min_safe_alt_m`, `min_clearance_m`, `reserve_energy_wh`), take `max(...)`. If any signed policy fails verification or expires beyond its offline grace TTL, the system **fails closed** (blocks arming; if airborne, holds/executes safe RTH).

### 3.2 Approved Tech Stack Matrix (v2.0)

| Layer | Technology | Target / Constraints | Used In |
|---|---|---|---|
| **Operator UI / Cockpit** | **React 18/19 + TypeScript + Vite PWA + Tailwind + Zustand** | Served strictly over **HTTPS**; Wake Lock + haptics + touch-safe | `apps/operator-pwa` |
| **Realtime Control & HUD** | **WSS (WebSocket over TLS 1.3)** | `20 Hz` sticks + heartbeat/seq/nonce; `10 Hz` HUD; `/v1/` versioned | `services/gateway` |
| **Live Video Preview** | **WebRTC (`aiortc` / MediaMTX) + STUN/TURN (`coturn`)** | Adaptive H.264/VP8 low-latency stream (`<200 ms` LAN) | `services/gateway`, `apps/operator-pwa` |
| **Backend Gateway & API** | **Python 3.12 + FastAPI + Uvicorn + Caddy (local TLS)** | Async REST/WSS, OIDC/JWT AuthN, RBAC, rate limits, pilot mutex | `services/gateway` |
| **Shared Data Contracts** | **Pydantic v2 (`frozen=True, extra="forbid"`) + JSON Schema → TS** | Auto-generated TypeScript types (`json-schema-to-typescript` / `openapi-ts`) | `packages/drone-contracts` |
| **Signed Config Loader** | **Python + PyNaCl/cryptography (Ed25519) + Pydantic** | Atomic lock-free snapshot swap, rollback, TPM/KMS pubkey root | `packages/dynamic-config-loader` |
| **Safety Kernel / Arbiter** | **Dedicated isolated OS process (Python v1.0; Rust/C++ path)** | Zero ML/UI/LLM in process; fixed `50 Hz`, pre-allocated hot loop, watchdog | `packages/drone-control-arbiter` |
| **FC Bridge & Security** | **MAVSDK-Python + MAVLink2 Signing (v1.0) / XRCE-DDS bridge** | Explicit NED↔ENU transforms, frame-tagged messages | `packages/drone-fc-bridge` |
| **Geofence & Airspace** | **Shapely + `pyproj` (WGS84 ↔ local ENU/UTM)** | 3D prisms/cylinders, polygon repair checks, DigitalSky/TFR adapter | `packages/drone-safety-guardrails` |
| **Obstacle Avoidance** | **NumPy/SciPy (VFH + Velocity Obstacles + local replanner)** | Optional C++/Cython kernel for latency; ToF/stereo/radar fusion | `packages/drone-obstacle-avoid` |
| **Agentic AI Planner** | **Pluggable Adapter: Ollama/vLLM (offline) \| Gemini/OpenAI (cloud)** | PII/GPS scrubber, circuit breaker, token budget, strict JSON repair | `packages/agentic-flight-director` |
| **Speech-to-Text (STT)** | **Web Speech API + Server-Side Whisper fallback** | Fixes unreliable iOS Safari Web Speech & offline operation | `apps/operator-pwa`, `services/gateway` |
| **Vision, 360° & Media** | **PyTorch (CUDA 12.4) + YOLO + ByteTrack + OpenCV + Librosa + FFmpeg** | Encoder abstraction: `h264_nvenc` (RTX/Orin NX/AGX) or `libx264`/cloud GPU | Sprints 10–14 |
| **Privacy Redaction** | **Face/Plate Detector + Blur/Mask Pipeline + Consent Ledger** | DPDP Act 2023 / Rules 2025 compliant bystander anonymization | `packages/privacy-compliance` |
| **Cloud Data & Async** | **PostgreSQL + PostGIS, S3-compatible storage, Redis/SQS, CDN** | Multi-tenant schema, multipart uploads, DLQ, idempotency, backups | `services/cloud-api`, `services/render-worker` |
| **Observability & Audit** | **OpenTelemetry + Prometheus/Grafana + Append-Only Hash-Chained Ledger** | Distributed traces, structured JSON logs, black-box replay | All services |
| **Simulation / HIL** | **Docker Compose + PX4 SITL v1.15+ + Gazebo Harmonic + ROS 2 Jazzy** | Pinned digests; HIL mode with real Pixhawk + RC override | `sim/` |
| **CI/CD & Supply Chain** | **GitHub Actions, `uv.lock`, `package-lock.json`, Ruff, MyPy, Vitest, Trivy, Cosign, Mender/RAUC OTA** | ≥90% branch coverage on safety modules; SBOM + signed images | `.github/`, `infra/` |

> **Hardware Encoder Warning (Critical):** **NVIDIA Jetson Orin Nano (4/8 GB)** and **Raspberry Pi 5** do **NOT** include a hardware H.264/H.265 encoder (NVENC). Running real-time 360° stitching + YOLO + ByteTrack + CPU x264 encoding + 50 Hz flight control concurrently will saturate CPU cores and trigger thermal throttling. Production edge hardware carrying onboard encoding MUST target **Jetson Orin NX / AGX** (with hardware NVENC), OR offload stitching/reframing entirely to **Profile C Cloud GPU workers** (or Profile A desktop post-flight).

### 3.3 IPC, Middleware & Process Isolation Architecture

v1.2 mixed ROS 2 Jazzy, Gazebo Transport, raw UDP MAVSDK, and FastAPI with no boundary specification. v2.0 enforces strict process isolation and explicit transport contracts:

```text
┌─────────────────────────────────── Safety-Critical Domain (Dedicated Process / Core) ──────────────────────────────────┐
│  [Physical RF RC TX / ELRS Kill Switch] ──(PWM/CRSF, bypasses companion)──► [PX4 Flight Controller (Real / SITL)]      │
│                                                                                   ▲  MAVLink2 (Signed) / XRCE-DDS      │
│  [Safety Kernel Process: ControlArbiter (50 Hz) + ManualClamper + FailsafeMonitor]│  (<10 ms RTT; independent COM_OF_  │
│        ▲ IPC (Unix Domain Socket / ZeroMQ / shared memory, fixed schema, <2 ms)   │  LOSS_T failsafe on PX4)           │
└────────┼──────────────────────────────────────────────────────────────────────────┴────────────────────────────────────┘
         │ (Watchdogged; non-blocking ring buffer — ML/LLM stalls NEVER block 50 Hz loop)
┌────────┼──────────────────────────────── Non-Critical Companion / Edge Domain ─────────────────────────────────────────┐
│  [ROS 2 Bridge Daemon] (Gazebo/Sensor msgs ──► NumPy pointclouds / camera frames over shared mem / Zenoh / DDS)        │
│  [Autonomy & Vision Process] (ObstacleAvoid, SceneClassifier, LiveVisionPoseProvider, FlightSkillRunner)               │
│  [Media Recorder Process] (Segmented fMP4/MKV + WAL + Telemetry Logger — crash-isolated from flight control)           │
│  [Gateway Service (FastAPI)] (TLS 1.3 WSS/HTTPS, AuthN/RBAC, Pilot Mutex, WebRTC Signaling, Whisper STT, FlightAgent) │
└────────┼───────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
         │ (WSS + WebRTC over TLS; Offline-first queue on cellular drop)
┌────────┴──────────────────────────── Client & Cloud Domains ───────────────────────────────────────────────────────────┐
│  [Operator PWA (React + TS)]  ◄──HTTPS/WSS/WebRTC──►  [Cloud Control Plane (Postgres/PostGIS, S3, Queue, GPU Workers)] │
└────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

*Real-Time Python Guardrail:* Until migrated to Rust/C++ (recommended before high-risk/commercial fleet certification), the Safety Kernel process runs in its own OS process with CPU affinity, `gc` tuned/paused during active flight windows, pre-allocated command buffers, and Pydantic validation performed at the **boundary** (not inside inner 50 Hz math loops).

### 3.4 Authoritative Monorepo Directory Layout (Fixes v1.2 Drift)

```text
drone-reel-me/
├── packages/
│   ├── drone-contracts/          # Pydantic v2 frozen models + JSON Schema + TS codegen
│   ├── dynamic-config-loader/    # Ed25519 signed config loader, precedence & hot-reload
│   ├── drone-fc-bridge/          # DroneAdapter ABC, transforms, MAVSDK/ArduPilot/DJI + conformance
│   ├── drone-failsafe-monitor/   # Dynamic health, energy feasibility & anomaly watchdog
│   ├── drone-control-arbiter/    # Isolated 50 Hz priority multiplexer & 11-state machine
│   ├── drone-safety-guardrails/  # Projected 3D geofence, DigitalSky/TFR, braking & clamp
│   ├── flight-skill-library/     # Typed BaseSkill, SkillRegistry, 6 MVP + flagged enterprise/fleet
│   ├── agentic-flight-director/  # Pluggable LLM, triggers, aesthetic replan, style memory & PII scrub
│   ├── drone-obstacle-avoid/     # Hybrid VFH/VO + VIO breadcrumb backtrack
│   ├── scene-env-classifier/     # Scene/weather/acoustic hazard tagger (tighten-only overrides)
│   ├── video-360-stitcher/       # Cubemap compositor, dual-fisheye adapter, encoder abstraction
│   ├── mission-bundle-sdk/       # Crash-safe fMP4/WAL recorder, sync validator, resumable upload
│   ├── vision-subject-tracker/   # ByteTrack, BeaconPoseProvider, ActionEvent & LiveVisionPoseProvider
│   ├── media-beat-director/      # Licensed/BYO beat cues, ActionEvent sync & typed cut_plan.json
│   ├── privacy-compliance/       # Face/plate blur, consent ledger, DPDP erasure pipeline
│   └── ai-reframe-engine/        # IMU-leveled reframer, 6 presets, LUT/ramp/caption/cover/publish
├── apps/
│   ├── drone_reel_me/            # Core mission orchestrator (wires packages via DI/config)
│   ├── operator-pwa/             # React 18/19 + TS + Vite PWA (manual_pad, agent_chat, telemetry_hud, preflight_gate, review_export)
│   └── policy-studio/            # Non-dev visual config authoring, diff, sim dry-run & KMS signing UI
├── services/
│   ├── gateway/                  # FastAPI WSS/HTTPS, AuthN/RBAC, Pilot Mutex, WebRTC signaling, STT
│   ├── cloud-api/                # Multi-tenant REST API (Postgres/PostGIS, billing, airspace cache, fleet, admin)
│   └── render-worker/            # Async GPU queue consumer (stitch, DPDP blur, reframe, S3/CDN publish)
├── sim/
│   ├── docker-compose.yml        # Pinned digests: px4_sitl, gazebo, ros_gz_bridge, caddy_tls, coturn
│   ├── worlds/                   # park, alley, beach, obstacle_course (+ terrain & wind configs)
│   ├── models/                   # x500_360cam, micro/small profiles, human & bystander actors
│   ├── configs/                  # Signed dev policies, drone profiles, trajectories
│   └── chaos-fault-injector/     # Flight + backend/network chaos injectors
├── infra/                        # Terraform/Helm, Caddy TLS, OTel/Grafana, CI/CD, OTA (Mender/RAUC)
├── docs/
│   ├── architecture/             # HLD, ADRs, IPC contracts, sequence diagrams
│   ├── safety_case/              # STPA/FMEA, Fault Tree, Gate 5/5B sign-off dossiers
│   ├── compliance/               # DPDP DPIA, DGCA matrix, insurance/incident SOPs
│   └── hardware_handoff/         # BOM, PX4 params, ARM64 manifests, field checklists
└── tests/                        # unit, integration, adversarial, load, soak, scenarios, metrics
```

*Dependency Rule:* Packages under `packages/*` may NEVER import from `apps/*`, `services/*`, or another package's `_private` modules. `drone-control-arbiter`, `drone-safety-guardrails`, and `drone-failsafe-monitor` may NEVER import ML/LLM/UI/Web frameworks (`torch`, `ultralytics`, `fastapi`, `cv2`).

### 3.5 Local Dev Setup & Mobile HTTPS/TLS Fix (WSL2 Ubuntu 24.04)

> **CRITICAL FIX (v1.2 Defect):** Serving the PWA at `http://<LAN_IP>:5173` **breaks Service Workers (PWA install), microphone capture, Web Speech API, and WebRTC APIs** on Chrome Android and iOS Safari because browsers restrict them to **Secure Contexts (`https://`)**.

1. **System & Tooling Bootstrap:** Install Ubuntu 24.04 dependencies (`build-essential git curl wget unzip jq ffmpeg libgl1 libglib2.0-0 libsm6 libxext6 python3.12 python3.12-venv`), `uv`, Node.js 22 LTS via `nvm`, and verify `nvidia-smi`, `docker compose version`.
2. **Local TLS Certificates (`mkcert` + Caddy):**
   - Generate a local CA (`mkcert -install`) and issue a cert for `<WINDOWS_PC_LAN_IP>`, `localhost`, and `*.local`:
     `mkcert -cert-file infra/tls/dev.pem -key-file infra/tls/dev-key.pem <WINDOWS_PC_LAN_IP> localhost`
   - Run Caddy reverse proxy terminating **TLS 1.3** on `:8443` (proxying `/` → Vite `:5173`, `/api/` & `/ws/` → FastAPI `:8000`, WebRTC signaling → `:8080`).
   - Install `rootCA.pem` on the test smartphone **once** (Settings → Trust CA certificate) so Chrome/Safari treat `https://<WINDOWS_PC_LAN_IP>:8443` as a full Secure Context.
3. **WSL2 Mirrored Networking:** Enable `networkingMode=mirrored` in `%UserProfile%\.wslconfig`. Firewall rule allows LAN subnet **only** (never `0.0.0.0/0` on public Wi-Fi).
4. **Lockfiles Required:** Commit `uv.lock` (Python) and `apps/operator-pwa/package-lock.json` (React) — avoid floating `uv pip install` / `npm install` unpinned versions in CI or production.

---

## 4. Detailed Sprint Plans & Low-Level Designs (v2.0)

## Sprint 0 — Architecture, Regulatory, Business & Safety Baseline (**Gate 0**)

**Goal:** Eliminate downstream rework by freezing HLD traceability, airframe weight class, camera SDK feasibility, business model, privacy obligations, and initial hazard analysis **before** writing Sprint 1 code.

### S0-T1: BRD/HLD Reconciliation & Traceability Freeze (`docs/architecture/`)
* **LLD Description:** Reconcile and baseline standalone **`docs/drone_reel_me_brd.md` (v2.1)** and **`docs/drone_reel_me_hld.md` (v2.1)** (`BR-01`–`BR-32`) and publish ADRs covering: (a) Python v1.0 isolated Safety Kernel vs Rust/C++ roadmap, (b) Profile B1 backpackable cloud-offload vs Profile B2 Orin NX/AGX onboard NVENC, (c) MAVLink2 + ROS 2 IPC architecture, (d) Mode A Solo Recreational vs Mode B Supervised DaaS.
* **Acceptance Criteria:** Zero unresolved `"TBD"` references across `BR-01`–`BR-32`; Architecture Review signed off.

### S0-T2: Dual-Tier Airframe Weight-Class, Durability (`IP54+`), Compute & Camera SDK Spike (`docs/hardware_handoff/feasibility.md`)
* **LLD Description:** Measure real mass/power/thermal budgets for **Profile B1 (backpackable Nano `≤250 g` / non-commercial Micro `≤2 kg`, `IP54+` dust/rain/sweat target, cloud-offload + optional wearable BLE/UWB/GPS beacon)** AND **Profile B2 (Small `>2 kg`, Orin NX/AGX w/ NVENC, solid-state LiDAR, Insta360 X3/X4)** — explicitly excluding Orin Nano/RPi 5 for onboard NVENC. Test **Insta360 `MediaSDK`** (Windows & Ubuntu 22.04 proprietary `.dll/.so`) vs open dual-fisheye stitchers vs UVC/RTSP 360° modules.
* **Acceptance Criteria:** Written go/no-go selection of Mode A/B launch tier, `IP54+` enclosure spec, camera SDK, beacon chipset, and encoder host with measured mass/power spreadsheet.

### S0-T3: Initial STPA / FMEA Hazard Analysis & Safety Case Skeleton (`docs/safety_case/`)
* **LLD Description:** Execute System-Theoretic Process Analysis (STPA) and FMEA covering top hazards: flyaway, mid-air collision (static/moving/wire/bird), uncontrolled descent onto bystanders, battery thermal runaway/sag, GPS spoofing/loss, companion hang, unauthorized takeover, malicious LLM plan, wrong-subject lock, and camera/gimbal failure. Map each hazard to at least one **independent software mitigation** and **hardware mitigation**. Document standards alignment targets (ISO 21384-3 / SORA risk class).
* **Acceptance Criteria:** Hazard register populated with Severity × Likelihood ratings, owners, and linked test IDs (`S3`–`S15`).

### S0-T4: Business Model Lock, DPDP DPIA & Legal Boundary (`docs/compliance/`)
* **LLD Description:** Ratify MVP customer model (§1.1), unit-economics model (cloud GPU + LLM + S3 cost per reel), PIC/insurance/liability waiver draft, and India **DPDP Act 2023 / DPDP Rules 2025** Data Protection Impact Assessment (bystander capture, children's data, ambient audio, OSNet embeddings, cross-border cloud LLM transfers, May 2027 compliance schedule).
* **Acceptance Criteria:** **Gate 0 passed** — Product, Engineering, Safety, and Legal sign off on Sprint 0 dossier.

---

## Sprint 1 — Monorepo, Frame-Safe Contracts, Signed Config Loader & CI

**Goal:** Freeze strict, frame-safe, multi-tenant, transport-agnostic contracts and build the cryptographically verified `DynamicConfigLoader` required by `BR-18`.

### S1-T1: Monorepo Workspace, Lockfiles & CI Skeleton (`repo root`, `.github/`)
* **LLD Description:** Configure Python `pyproject.toml` workspace with committed `uv.lock`, React `package-lock.json`, Ruff, MyPy `--strict`, ESLint, Vitest, Pytest, pre-commit hooks, and static import-boundary checker enforcing §3.4 rules (including banning `torch`/`fastapi`/`cv2` imports inside safety packages). Add `Makefile` targets: `lint`, `typecheck`, `test`, `codegen-contracts`, `security-scan`, `sim-up`. Configure CI pipeline running on every PR with SBOM generation stub.
* **Acceptance Criteria:** Clean WSL2 & CI container runs `make lint typecheck test codegen-contracts` green; dependency-rule violation fails CI.

### S1-T2: Core Frame-Safe, Multi-Tenant Telemetry & Arbiter Schemas (`packages/drone-contracts`)
* **LLD Description:** Implement immutable Pydantic v2 models (`ConfigDict(frozen=True, extra="forbid")`), carrying `schema_version: str` (semver) on all root payloads:
  * **Coordinate & Time Enums (Fixes v1.2 Bugs):**
    * `CoordinateFrame(Enum)`: `WORLD_NED`, `WORLD_ENU`, `BODY_FRD`, `BODY_FLU`, `CAMERA_OPTICAL`.
    * `AltitudeDatum(Enum)`: `AMSL_WGS84`, `AMSL_EGM96`, `AGL_RANGEFINDER`, `AGL_DEM_FUSED`, `REL_HOME`.
    * **Dual Timestamps:** `monotonic_ns: int` (loop/TTL/staleness ordering **within** a clock domain) AND `utc_wall_ns: int` (cross-system audit/media sync, paired with `clock_source: Literal["FC_SYNC", "COMPANION_NTP", "PHONE_EST"]` and `clock_uncertainty_ms: float`). Never compare raw `monotonic_ns` across separate devices without offset calibration.
  * **Control & Health Enums:**
    * `ArbiterMode(Enum)`: `BOOT`, `IDLE`, `AUTO_FOLLOW`, `AGENT_CHOREOGRAPHY`, `MANUAL`, `OBSTACLE_AVOID`, `VIO_LOCAL_NAV`, `HOVER`, `RTH`, `EMERGENCY_LAND`, `ESTOP` *(11 states — adds GPS-denied `VIO_LOCAL_NAV`!)*.
    * `CommandSource(Enum)`: `HARDWARE_RC`, `FAILSAFE`, `OBSTACLE_BRAKE`, `MANUAL_APP`, `AGENT_CHOREOGRAPHY`, `AUTO_FOLLOW`, `SKILL_RUNNER`. *(Previously undefined in v1.2!)*
    * `HealthStatus(Enum)`: `HEALTHY`, `WARN`, `CRITICAL`, `UNKNOWN`.
  * **Correlation & Multi-Tenant Context (`ExecutionContext`):** `tenant_id`, `org_id`, `user_id`, `pilot_rpl_id | None`, `drone_id`, `uin | None`, `session_id`, `mission_id`, `plan_id | None`, `command_id`, `correlation_id`.
  * **`TelemetryFrame`:** Dual timestamps, `context`, `frame_id: CoordinateFrame`, `lat/lon`, `alt_m` + `alt_datum: AltitudeDatum`, `agl_m | None`, `vx/vy/vz_mps` (explicitly matching `frame_id`), `roll/pitch/yaw_deg`, `armed: bool`, `battery_pct (0..100)`, `battery_voltage_v`, `battery_cell_voltages_v: list[float]`, `battery_current_a`, `battery_temp_c`, `battery_soh_pct`, `energy_remaining_wh`, `gps_fix_type`, `satellites`, `hdop`, `ekf_variance: float`, `vio_confidence: float | None`, `imu_health`, `compass_health`, `rc_rssi_pct | None`, `beacon_rssi_dbm | None`, `link_quality_pct`, `wind_est_vx_vy_mps: tuple[float, float] | None`, `free_storage_mb: int`, `remote_id_status`, `sensor_health: dict[str, HealthStatus]`, `active_mode: ArbiterMode`.
  * **`VelocityCommand`:** Dual timestamps, `seq_num: int`, `nonce: str | None` (replay check on external ingress), `source: CommandSource`, `priority: int`, `frame_id: CoordinateFrame`, `vx/vy/vz_mps`, `yaw_rate_dps`, `ttl_ms: int` (loaded from config; no hard-coded default magic number in logic).
  * **Previously Missing & v2.1 Schemas:** `SafetyEvent`, `Violation`, `SafetyProfile` (incl. `activity_profile: Literal["casual", "sport_action"]` and `acoustic_quiet_profile`), `SubjectSelection`, `BeaconPose` (BLE/UWB/GPS wearable pose + uncertainty), `ActionEvent` (`JUMP`, `SPRINT_PEAK`, `HARD_TURN`, `SUMMIT_STOP`, `ARM_WAVE`), `CreatorStyleProfile` (Layer 5 erasable style prefs), `AuditRecord` (hash-chained `prev_hash`, `entry_hash`), and feature-flagged **`FleetAssignment` + 4D `AirspaceSlotReservation`** (`enterprise_fleet`).
* **Acceptance Criteria:** Unit tests validate round-trips, out-of-range rejection, **frame mismatch rejection**, clock-domain tests, and JSON Schema export.

### S1-T3: Strictly Typed Flight Skill, Plan, Trigger & Guardrail Schemas (`packages/drone-contracts`)
* **LLD Description:** Replace untyped `params: dict[str, Any]` with a **strictly typed discriminated union / schema-validated `SkillParamPayload`** (`extra="forbid"`) bound to each registered `skill_id` via `SkillRegistry` schema lookup:
  * `FlightSkillCall`: `step_id: str`, `skill_id: str`, `skill_version: str`, `params: BaseSkillParams`, `duration_s (>0)`, `max_speed_mps (>0)`, **`trigger: SkillTrigger | None`** (declarative enum bound strictly to `ActionEvent` / geofence-zone / timer — zero arbitrary eval!), `status: Literal["PENDING", "ACTIVE", "WAITING_TRIGGER", "PAUSED", "SKIPPED", "COMPLETED", "ABORTED"]`.
  * `FlightPlan`: `plan_id`, `idempotency_key`, `operating_mode: Literal["SOLO_REC_HANDS_FREE", "SUPERVISED_COMMERCIAL"]`, `style_profile_id | None`, `context: ExecutionContext`, `mode`, `policy_hash: str`, `config_version: int`, `steps`, `reel_hint`, `fallback: Literal["hover_and_follow", "rth", "emergency_land"]`, `created_utc_ns`.
  * `GuardrailDecision`: `status: Literal["APPROVE", "CLAMP", "REJECT"]`, `policy_hash`, `original_plan`, `approved_plan | None`, `violations: list[Violation]`, `energy_estimate_wh`, `rth_reserve_wh`, `user_message`, `decided_utc_ns`.
  * `CutPlan` (`cut_plan.json`): `cut_plan_id`, `bundle_id`, `audio_source_type: Literal["LICENSED_CATALOG", "BYO_CUE_HANDOFF", "SILENT"]`, `license_id | None`, `bpm`, `segments: list[CutSegment]` (non-overlapping; carries `lut_id`, `speed_ramp`, `transition_id`), `caption_track | None`, `cover_frame_idx | None`, `preset_id`, `platform_target`.
* **Acceptance Criteria:** `HLD v2.1 §3.3` `mission_042` payload validates; unknown fields, untyped extra params, overlapping `CutSegment`s, or missing `policy_hash` fail loudly.

### S1-T4: Crash-Safe Segmented Mission Bundle Manifest (`packages/drone-contracts`)
* **LLD Description:** Upgrade `MissionBundleManifest` to support power-loss recovery and privacy metadata:
  * `bundle_id`, `context: ExecutionContext`, `created_at_utc`, `source_type` (`"SIM_GAZEBO" | "REAL_INSTA360" | "REAL_DUAL_FISHEYE"`), `container_format` (`"FMP4_SEGMENTED" | "MKV_SEGMENTED"`), `segments: list[BundleSegment]` (each with `index`, `path`, `start_utc_ns`, `end_utc_ns`, `sha256`, `byte_size`), `wal_recovery_state: Literal["CLEAN", "RECOVERED", "INCOMPLETE"]`, `telemetry_path`, `imu_track_path | None`, `audio_path | None`, `camera_calibration` (intrinsics, distortion coefficients, lens-guard state, **camera-to-body extrinsics**), `sync_offset_ms`, `max_sync_skew_ms`, `privacy_flags` (`bystander_blur_required`, `blur_applied`, `audio_consent_status`, `retention_expiry_utc`, `no_capture_zones_applied`).
* **Acceptance Criteria:** Validator detects missing segments, SHA-256 mismatch, expired retention TTL, or unrecovered WAL markers.

### S1-T5: Cryptographically Signed `DynamicConfigLoader` (`packages/dynamic-config-loader`) *(NEW)*
* **LLD Description:** Implement the missing `BR-18` backbone:
  * Loads layered YAML/JSON bundles (Hardware Root → Regulatory/Airspace → Scene Override → Org/Drone Profile → Mission Preference) matching §3.1.
  * Verifies **Ed25519 detached signatures** against pinned public keys (read from TPM / Secure Element on edge hardware, KMS/mounted secret on cloud, dev CA key in local sim — NEVER unsigned in `prod` mode!).
  * Performs **tightest-wins merge** emitting a computed `effective_policy_hash` (SHA-256 of canonical merged JSON).
  * Supports **atomic lock-free snapshot swap** on hot-reload; rejects invalid/expired/downgraded configs (monotonic `config_version` anti-rollback check) while retaining the last valid snapshot (or failing closed if expired past grace TTL).
  * Exposes **read-only view** to `agentic-flight-director` — zero mutation APIs exposed to LLM or external user endpoints.
* **Acceptance Criteria:** 100% branch coverage on signature failure, tampered YAML, version rollback attempt, precedence conflict (`min` ceilings / `max` floors), and atomic reload concurrency tests.

### S1-T6: Contract Codegen & API/WS Protocol Versioning Gate (`infra/ci/`, `apps/operator-pwa/`) *(NEW)*
* **LLD Description:** Generate TypeScript types + runtime Zod validators automatically from `packages/drone-contracts/schemas/` into `apps/operator-pwa/src/contracts/generated/`. Enforce `/v1/` prefix and schema compatibility tests (additive optional changes allowed; breaking removals require `/v2/` + deprecation window).
* **Acceptance Criteria:** CI fails immediately if Python contract changes are committed without regenerated TS types or semver bump.

---

## Sprint 2 — Digital-Twin Simulation Harness & Physics Fidelity

**Goal:** Deliver a reproducible, physics-aware PX4 SITL + Gazebo Harmonic + ROS 2 Jazzy digital twin with documented IPC contracts and multi-subject / hazard test worlds.

### S2-T1: Containerized PX4 SITL + Gazebo + ROS 2 + Local TLS/TURN Stack (`sim/docker-compose.yml`)
* **LLD Description:** Pin exact image digests/tags (no `:latest`) for `px4_sitl` (PX4 v1.15+), `gazebo` (Harmonic), `ros_gz_bridge` (ROS 2 Jazzy), `caddy_tls` (local HTTPS/WSS), and `coturn` (local STUN/TURN for WebRTC). Document exact **IPC port/topic map & latency budgets** (Gazebo Transport → `ros_gz_bridge` → ROS 2/shared-memory ring buffer → Python consumers; MAVLink2 signed UDP `14540/14550` → FC bridge). Enforce GPU/VRAM limits (`<8 GB VRAM`), healthchecks, and read-only world/model mounts. Provide `sim/scripts/launch_sim.sh --world park --profile micro --headless`.
* **Acceptance Criteria:** Single command starts healthy stack within 30 s, streams signed MAVLink heartbeat, serves HTTPS dev endpoint, and documents measured IPC p99 latency.

### S2-T2: Multi-Profile Quadcopter SDF with VIO, Beacon, Noise & Sport Physics (`sim/models/x500_360cam`)
* **LLD Description:** Parameterize airframe SDF via YAML (**`nano_lite.yaml` (`≤250 g`), `micro_under_2kg.yaml`, `small_over_2kg.yaml`, plus `sport_action.yaml` (`10–15 m/s`, `IP54+` drag/thermal profile)**) including mass, inertia, motor thrust-to-weight ratio, and acoustic RPM curve. Add:
  * 360° camera mount (`camera_link`, damped gimbal joint + simulated gimbal IMU).
  * 3D `gpu_lidar` (360° FOV, 20 m casual / 30 m+ sport lookahead note, 10 Hz) **plus** simulated short-range **ToF/stereo depth sensor** (modeling thin-wire/glass `<2 cm` blind spots).
  * Downward **AGL rangefinder**, **stereo VIO camera + downward optical-flow sensor** (for GPS-denied `VIO_LOCAL_NAV` in forests/alleys!).
  * Simulated **wearable BLE/UWB/GPS beacon** transmitter plugin (configurable RSSI jitter/dropout).
  * Gaussian/dropout **noise plugins** (GPS multipath/HDOP, IMU drift, magnetometer interference) and **LiPo voltage-sag + temp + SoH discharge model**.
* **Acceptance Criteria:** All profiles spawn, hover, publish noisy telemetry + AGL + VIO/optflow + LiDAR/depth + beacon packets, and simulate climb sag accurately.

### S2-T3: Multi-Environment Worlds (`sim/worlds/`)
* **LLD Description:** Build 4 ENU-frame SDF worlds with deterministic origins, **sloped terrain DEMs**, wind/gust zones, **`backlit_golden_hour` glare/exposure variations** (for closed-loop aesthetic replanning tests!), and annotated 3D NFZ prisms + acoustic quiet zones:
  * `park.sdf`: Grass, trees, benches, lamp posts, subtle hill slope (`+4 m` rise), heritage acoustic stand-off zone.
  * `alley.sdf`: Narrow 4–6 m U-turn corridors, overhanging **thin wires/signs**, **GPS canyon (VIO required)**.
  * `beach.sdf`: Flat horizon, water boundary NFZ, sloped dunes/rocks, gusty crosswind.
  * `obstacle_course.sdf`: Static pillars, low gates, 2 moving obstacle boxes, glass panel test zone, **dense `forest_canopy` GPS-denied pocket**.
* **Acceptance Criteria:** Worlds load with zero missing assets, expose explicit ENU origin + WGS84 anchor + DEM heightmap + acoustic zone metadata, and pass deterministic replay seed checks.

### S2-T4: Multi-Actor Human, Sport Athlete, Group & Bystander Controller (`sim/models/human_actor`)
* **LLD Description:** YAML-driven trajectories (`walk_loop`, `sprint_and_stop`, **`sprint_bike_15mps`** athlete run, `jump_and_wave` action-peak script, `summit_stop_pose`, `zigzag_trees`, `occlusion_behind_pillar`, `crowd_crossing_ambiguity`, `couple_side_by_side`, **`forest_canopy_gps_denied`**). Spawns primary subject (+ paired beacon!) and **distractor bystanders**. Publishes ground truth `(x, y, z, yaw)` tagged with `CoordinateFrame.WORLD_ENU` and dual timestamps at 30 Hz.
* **Acceptance Criteria:** Smooth 5+ min motion with zero teleports; athlete `15 m/s`, jump/summit action, beacon dropout, and bystander crossing trajectories reproducible.

---

## Sprint 3 — Flight Controller Bridge, MAVLink Signing & Health Watchdog

**Goal:** Implement frame-safe, cryptographically signed flight-controller integration with unified energy feasibility and dynamic failsafe detection.

### S3-T1: `DroneAdapter` ABC, Coordinate Transforms & `MockDroneAdapter` (`packages/drone-fc-bridge`)
* **LLD Description:** Define async ABC `DroneAdapter` requiring explicit `CoordinateFrame` on all velocity commands and returning frame-tagged `TelemetryFrame`s. Expose `connect()`, `arm()`, `disarm()`, `takeoff()`, `land()`, `return_to_home()`, `emergency_motor_cut()`, `send_velocity(cmd: VelocityCommand)`, `get_rc_override_state()`, `telemetry_stream()`, and `disconnect()`. Build **central, unit-tested `transforms.py`** (`ned_to_enu`, `enu_to_ned`, `body_frd_to_ned`, `altitude_datum_convert`) so sign conventions exist in exactly one place. `MockDroneAdapter` simulates wind, voltage sag, and frame validation in-memory.
* **Acceptance Criteria:** Transform unit tests exhaustively verify axis signs (e.g., NED descent = `+vz`, ENU descent = `-vz`, yaw rotation direction) and contract tests run in `<2 s` against `MockDroneAdapter`.

### S3-T2: `MavsdkDroneAdapter` with MAVLink2 Signing & PX4 Loss Failsafes (`packages/drone-fc-bridge`)
* **LLD Description:** Wrap `mavsdk-python`:
  * Configure **MAVLink2 message signing** (secret key loaded from TPM/env/secret store; rejects unsigned/replayed packets in `prod` profile).
  * Normalize PX4 NED/FRD telemetry into `TelemetryFrame` with explicit `CoordinateFrame.WORLD_NED`, `AltitudeDatum`, **`monotonic_ns` (`time.monotonic_ns()`) + `utc_wall_ns` (`time.time_ns()`)**, cell voltages, current, wind estimate, EKF variance, RC RSSI, armed state, and AGL rangefinder.
  * Manage offboard handshake (pre-stream zero velocity before `offboard.start()`), transient `OffboardError` handling, and exponential reconnect backoff.
  * Verify PX4 **onboard companion-loss failsafe params** on connect (`COM_OF_LOSS_T`, `COM_OBL_RC_ACT`, `NAV_RCL_ACT`, `NAV_DLL_ACT`) — if the companion computer hangs or crashes, **PX4 autonomously holds/RTHs without Python**.
* **Acceptance Criteria:** SITL integration test connects with MAVLink2 signing enabled, flies a 5 m square in NED, verifies simulated companion `SIGKILL` triggers autonomous PX4 hold/RTH, and lands safely.

### S3-T3: Dynamic Health, Energy Feasibility & Anomaly Watchdog (`packages/drone-failsafe-monitor`)
* **LLD Description:** Pure-Python `FailsafeMonitor.evaluate(frame: TelemetryFrame, policy: SafetyProfile, home_pos, now_monotonic_ns: int) -> list[SafetyEvent]` with **zero hard-coded thresholds** (all loaded from signed `SafetyProfile`):
  * **Coordinate-Frame Safe Attitude/Descent Check (Fixes v1.2 `vz` Bug!):** Converts velocity via `transforms.py` to **`WORLD_NED`** before testing: `vz_ned > policy.max_descent_rate_mps` detects rapid descent/freefall (`+Z` is DOWN in NED!). Tests `abs(roll) > policy.max_tilt_deg` or `abs(pitch) > policy.max_tilt_deg`.
  * **Unified Dynamic RTH Energy Feasibility Model (Fixes `25%` vs `20%` Contradiction!):** Replaces static battery `%` thresholds with a **single shared `energy_model.py`** (consumed identically by `FailsafeMonitor` AND `GuardrailValidator` in Sprint 5!):
    $$E_{\text{needed}} = E_{\text{climb}}(z \to z_{\text{rth}}) + E_{\text{cruise}}(d_{\text{home}}, \vec{v}_{\text{wind}}) + E_{\text{descend}} + E_{\text{reserve}}(\text{SoH}, T)$$
    Emits `LOW_BATTERY_WARN` when $E_{\text{rem}} \le E_{\text{needed}} + \Delta_{\text{warn}}$; emits `CRITICAL_BATTERY_RTH` immediately when $E_{\text{rem}} \le E_{\text{needed}}$ **or** per-cell voltage drops below `policy.min_cell_voltage_v` (catching sag/imbalance regardless of SoC %).
  * **Additional Enterprise Watchdogs:** `GPS_DEGRADED` (`fix < policy.min_gps_fix` or `sats < policy.min_sats` or `hdop > policy.max_hdop`), `EKF_UNHEALTHY`, `COMPASS_INTERFERENCE`, `TELEMETRY_STALE` (evaluated on **`monotonic_ns`**, never UTC!), `WIND_EXCEEDS_ENVELOPE`, `RC_LINK_DEGRADED`, `STORAGE_LOW`, `THERMAL_THROTTLE`.
  * Configurable hysteresis/debounce timers per rule to prevent mode flapping.
* **Acceptance Criteria:** 100% branch coverage including NED freefall (`vz_ned = +7.5 m/s` triggers; climb `vz_ned = -7.5 m/s` does NOT trigger), headwind-inflated RTH trigger, cell-sag trigger at 35% SoC, and clock-skew immunity test.

### S3-T4: Multi-Vendor FC Adapters & Shared Conformance Suite (`packages/drone-fc-bridge/adapters/`) *(NEW — `BR-32`)*
* **LLD Description:** Implement **`ArduPilotAdapter`** (MAVLink ArduCopter dialect/mode mapping stub) and **`DjiSdkAdapter`** (contract wrapper stub around mobile/PSDK boundary), plus a single **`test_drone_adapter_conformance.py` suite** executed identically against `MockDroneAdapter`, `MavsdkDroneAdapter`, `ArduPilotAdapter`, and `DjiSdkAdapter` mocks. Guarantees true plug-and-play multi-vendor fleet reuse without leaking PX4 assumptions into core packages.
* **Acceptance Criteria:** All 4 adapters pass the shared conformance contract suite (frame enforcement, sign checks, telemetry normalization, graceful error mapping).

---

## Sprint 4 — Isolated Control Arbiter & Closed-Loop Follow-Me (**Gate 1**)

**Goal:** Guarantee deterministic real-time preemption inside an isolated OS process with complete state transitions, and achieve first autonomous follow-me flight.

### S4-T1: Isolated Priority Multiplexer & Complete State Machine (`packages/drone-control-arbiter`)
* **LLD Description:** Run `ControlArbiter` in its **own dedicated OS process** (CPU-pinned, zero ML/LLM/Web imports, GC paused during active airborne states with bounded pre-allocated buffers, IPC watchdog to companion services; clean trait/interface boundary for future Rust/C++ replacement):
  * **Complete Priority Table (Fixes Missing `OBSTACLE_AVOID` / `HARDWARE_RC` / `ESTOP` Slots!):**

    | Priority | Source | Behavior |
    |---|---|---|
    | `0` | `HARDWARE_RC` (Physical TX / ELRS kill switch) | Hardware-level override **outside software**; software yields immediately and mirrors state |
    | `1` | `FAILSAFE` (`CRITICAL_BATTERY_RTH`, `ATTITUDE_CRITICAL`, `LINK_LOSS`, confirmed `ESTOP`) | Immediate preemption; `ESTOP` executes motor-cut **only** via dual-confirmed interlock (see below) |
    | `2` | `OBSTACLE_BRAKE` (imminent collision `< policy.hard_stop_clearance_m`) | Overrides `AGENT`/`AUTO_FOLLOW`; configurable override policy for `MANUAL` (default: brake + haptic warn; intentional slow creeping allowed only under explicit PIC override hold) |
    | `3` | `MANUAL_APP` (authenticated single-pilot holder) | Preempts `AGENT` and `AUTO_FOLLOW` |
    | `4` | `AGENT_CHOREOGRAPHY` (validated `FlightPlan` only) | Preempts `AUTO_FOLLOW` |
    | `5` | `AUTO_FOLLOW` (Kalman-filtered target tracking) | Lowest active motion source |

  * **Complete 11-State Machine (Includes `BOOT`, `VIO_LOCAL_NAV` and `ESTOP`):**
    * `BOOT` → self-test (`DynamicConfigLoader` signature valid, FC link healthy, frame checks OK) → `IDLE`. Failure stays in `BOOT` (blocks arming).
    * `VIO_LOCAL_NAV` → entered when GPS degrades while VIO/optical-flow/AGL remain healthy; holds position, maintains follow, or executes breadcrumb backtrack (`S9-T3`) instead of abrupt `EMERGENCY_LAND`. Drops to `EMERGENCY_LAND` only when **both** GPS and VIO fail.
    * `ESTOP` → terminal latched state (disarms motors; **cannot** auto-resume mid-air or via single tap; requires ground-safe check + manual reset + re-run pre-flight gate `S8-T4`). Distinct from `EMERGENCY_LAND` (controlled vertical descent).
    * `OBSTACLE_AVOID` → resumes previous mode once clearance holds > hysteresis timer, or transitions to `HOVER` after timeout.
    * `MANUAL` / `AGENT` heartbeat loss (`> policy.manual_heartbeat_timeout_ms`, evaluated on `monotonic_ns`) → `HOVER` → `policy.link_loss_hover_wait_s` → NFZ-aware `RTH` (never blind straight line!).
  * **Zero-Loss Transition Audit:** Emits `AuditRecord` (`from_mode`, `to_mode`, `trigger_reason`, `source`, `preemption_latency_ms`, `policy_hash`, `command_id`) over non-blocking queue to ledger writer.
* **Acceptance Criteria:** Internal preemption p99 `<20 ms`, loop period jitter p99 `<5 ms`, E2E WSS-to-FC `<150 ms`; `ESTOP` latch, `BOOT` fail-closed, and `OBSTACLE_BRAKE` transitions 100% unit-tested.

### S4-T2: Pluggable, Sport-Ready, Beacon-Fused Follow-Me Controller (`apps/drone_reel_me/follow_controller.py`)
* **LLD Description:** PD/PID velocity tracker consuming an abstract **`TargetPoseProvider` interface** (`SimGroundTruthProvider` in Sprint 4, fused with **`BeaconPoseProvider` + `LiveVisionPoseProvider`** in Sprint 12). Supports both **`casual` (`≤6 m/s` dev policy)** and **`sport_action` (`10–15 m/s` dev policy, braking-clamped to lookahead)** profiles loaded from `DynamicConfigLoader`. Uses 6-state constant-velocity Kalman filter `(x, y, z, vx, vy, vz)` in `WORLD_NED`. **Separates ground-speed follow cap from wind-compensation airspeed reserve** so `8–12 m/s` gusts do not overpower hold/RTH.
* **Acceptance Criteria:** Tracks actor through `walk_loop`, `sprint_and_stop`, and `sprint_bike_15mps` (radial error ≤±0.8 m p95 casual; bounded sport envelope) with stable crosswind station-keeping.

### S4-T3: Gate 1 Automated End-to-End Test (`tests/scenarios/test_gate1_follow.py`)
* **LLD Description:** Spins up SITL + `park.sdf`, executes 5-min follow, injects `MANUAL` takeover mid-flight, verifies sign-convention regression, measures p95/p99 loop jitter and override latency, asserts zero ground collisions or altitude violations, and emits structured JSON KPI artifact.
* **Acceptance Criteria:** **Gate 1 passed** — zero collisions, error ≤±0.8 m (p95), preemption `<150 ms` E2E / `<20 ms` internal, jitter p99 `<5 ms`.

---

## Sprint 5 — Deterministic Safety Guardrails, 3D Geofence & Live Airspace Engine

**Goal:** Enforce a deterministic, policy-driven safety backstop (never *"hard-coded"* — all limits loaded via signed `DynamicConfigLoader`) covering projected 3D geometry, live airspace feeds, AGL terrain safety, and NFZ-aware RTH routing.

### S5-T1: Projected 3D Geofence, NFZ & Live Airspace Adapter (`packages/drone-safety-guardrails/geofence.py`)
* **LLD Description:**
  * **Coordinate Projection Fix (Fixes v1.2 Planar WGS84 Bug!):** Project all WGS84 `(lat, lon)` geofence polygons and drone coordinates into a **local ENU / UTM metric plane via `pyproj`** before invoking Shapely operations (`soft_buffer_m`, `hard_buffer_m`, distance queries). Validate polygon winding, reject/repair self-intersecting rings loudly.
  * **3D Volumetric NFZs:** Support altitude-layered prisms/cylinders `(poly_enu, min_alt_amsl_m, max_alt_amsl_m)` for airports, temple/heritage corridors, power lines, and temporary event zones.
  * **Dynamic Airspace Feed Adapter (`AirspaceProvider`):** Pluggable adapters for **India DigitalSky Green/Yellow/Red maps**, **TFRs / NOTAMs**, and **local district police bans** (e.g., Tirupati/Tirumala/VIP corridors), cached with signed expiry TTL. If cache is stale beyond grace window and offline, **fail closed** (block takeoff).
  * **Regulatory Checks:** Enforce **VLOS cone/max-range limit** from operator home location and hard-block **`CROWD_DENSE` overflight** unless a signed waiver layer is explicitly present.
* **Acceptance Criteria:** Convex, concave, hole-containing, and 3D layered NFZs evaluated in `<1 ms` in metric ENU coordinates; accuracy verified against geodesic reference (`<0.05 m` error over 5 km radius).

### S5-T2: Kinematic Envelope, AGL Terrain & Unified Energy Validator (`packages/drone-safety-guardrails/validator.py`)
* **LLD Description:** Implement `GuardrailValidator.validate_plan(plan, state, policy, dem, wind) -> GuardrailDecision`:
  * **AGL Altitude Safety:** Compute ground clearance from **AGL rangefinder + terrain DEM** (not home-relative alone!) and clamp into `[policy.min_safe_alt_agl_m, policy.max_legal_alt_agl_m]` intersected with airspace ceiling.
  * **Wind- & Mass-Adjusted Braking Distance:** $d_{\text{stop}}(v_{\text{ground}}) = \frac{(v_{\text{ground}} + v_{\text{tailwind}})^2}{2 a_{\max}(\text{mass}, \text{tilt})} + (v_{\text{ground}} + v_{\text{tailwind}}) \cdot t_{\text{react}}$; clamp commanded speed when $d_{\text{stop}}$ exceeds active sensor lookahead.
  * **Unified Energy Check:** Invokes Sprint 3's **exact `energy_model.py`** to compute `plan_drain_wh + worst_case_rth_wh(wind)` + reserve. Zero discrepancy between pre-plan rejection and in-flight RTH trigger!
* **Acceptance Criteria:** 40+ test cases (valid, borderline, tailwind-braking, sloped-hill AGL, low-SoH energy, stale airspace) produce deterministic `APPROVE`/`CLAMP`/`REJECT` with structured `Violation` records and plain-language `user_message`.

### S5-T3: Runtime Manual Clamper & NFZ-Aware RTH Planner (`packages/drone-safety-guardrails/manual_clamp.py`)
* **LLD Description:** Smoothly decelerates `MANUAL` velocity components approaching 3D geofence hard walls, AGL floor, or airspace ceiling. **Fixes v1.2 blind-RTH bug:** Automated **`RTH` does NOT bypass NFZ/obstacle clamping** — instead it calls a lightweight **2D/3D grid/A\* NFZ- and obstacle-aware RTH path planner** (climbing to `safe_rth_alt_agl_m` if clear, routing around NFZ prisms). Only hardware/dual-confirmed **`ESTOP` motor-cut** bypasses kinematic clamping.
* **Acceptance Criteria:** Full-throttle stick into concave NFZ halts cleanly inside buffer; simulated RTH with an airport/building prism blocking direct home vector routes safely around it.

---

## Sprint 6 — Parameterized Flight Skill Library (Feature-Flagged)

**Goal:** Reusable, schema-strict maneuver primitives dynamically discovered at runtime with graceful mid-flight user controls and battery-interrupt salvage hooks.

### S6-T1: Typed `BaseSkill`, Dynamic `SkillRegistry` & Mid-Flight Hooks (`packages/flight-skill-library/base.py`)
* **LLD Description:** Abstract `BaseSkill[ParamsT: BaseModel]` requiring a concrete Pydantic parameter class (eliminating `dict[str, Any]`!). Lifecycle: `validate_params()`, `estimate_energy_wh(drone_profile, wind)`, `step(dt, state, target) -> VelocityCommand`, `pause()`, `resume()`, `skip()`, `abort_gracefully()` (flushes clip bookmark before yielding to RTH), `is_complete()`. Runtime discovery via Python entry points constrained by a **signed allowlist** (prevents untrusted arbitrary plugin execution!). Auto-exports strict JSON Schemas for LLM tool-calling.
* **Acceptance Criteria:** Registering a new skill via `@SkillRegistry.register` + allowlist entry auto-exposes typed schema; unlisted plugin is refused with security alert.

### S6-T2: Core MVP Cinematic Reel Skills (`packages/flight-skill-library/cinematic.py`)
* **LLD Description:** Implement 6 config-driven, jerk-bounded skills: `follow_behind`, `orbit_subject`, `climb_reveal`, `dolly_pullback`, `hold_position`, `return_to_home` (invoking `S5-T3` NFZ-aware planner). All speed/altitude/radius/duration bounds resolve from `SafetyProfile` (zero hard-coded limits). Supports partial-clip salvage metadata on mid-climax RTH interrupt.
* **Acceptance Criteria:** All 6 skills execute smoothly in `park.sdf` within bounded jerk limits, respond cleanly to `pause/skip/retry/abort`, and emit reel bookmark hints.

### S6-T3: Enterprise & Multi-Drone Fleet Extension Pack (Feature-Flagged Post-MVP) (`packages/flight-skill-library/enterprise.py`)
* **LLD Description:** Isolate `grid_scan`, `helical_inspect` (`enterprise_skills` flag), and **`SwarmDeconflictionService` + 4D `(x, y, z, t)` `AirspaceSlotReservation` interface** (`enterprise_fleet` flag, `BR-32`) so multi-drone enterprise deployments plug straight into `drone-contracts` without expanding MVP v1.0 scope.
* **Acceptance Criteria:** Disabled by default for `CREATOR_PRO`; deterministic unit tests verify non-overlapping 4D slot reservations under `ENTERPRISE` entitlement mock.

---

## Sprint 7 — Agentic AI Flight Director, AI Security & Auditability

**Goal:** Translate voice/text intent into validated, audited, privacy-safe `FlightPlan`s while making it structurally impossible for the LLM to bypass safety controls or leak PII.

### S7-T1: Prompt-to-Plan Structured Agent with PII Scrubber & Budgets (`packages/agentic-flight-director/planner.py`)
* **LLD Description:** Pluggable `LLMProvider` interface supporting **local Ollama/vLLM** (offline degraded mode) and **cloud Gemini/OpenAI**. Before ANY outbound cloud API call, run **`PIIScrubber`**: replace exact GPS `(lat, lon)` with relative local offsets `(dx, dy)` and strip `user_id`, names, phone numbers, and raw audio metadata. Inject read-only snapshot (`TelemetryFrame` sanitized, effective `SafetyProfile`, `SkillRegistry` schemas). Enforce strict JSON output matching `FlightPlan` (max 1 schema-repair retry → fallback `hold_position`), **per-tenant token/rate limits, request timeouts, and circuit breaker** (failover to local rules/offline fallback on cloud outage).
* **Acceptance Criteria:** *"Follow behind me, swing right, and climb high for the drop"* produces valid `FlightPlan` in `<2.5 s` p95 (cloud) / degraded-mode deterministic template fallback on outage; automated spy confirms zero raw GPS/PII leaves device to cloud LLM.

### S7-T2: Guardrail Negotiation Loop & Immutable Decision Audit (`packages/agentic-flight-director/negotiator.py`)
* **LLD Description:** Route 100% of plans through `GuardrailValidator` (`S5-T2`). Explain `CLAMP`/`REJECT` clearly to operator (e.g., *"Requested 0.3 m AGL is below your policy floor; clamped to 1.5 m AGL"*). LLM executes strictly in Gateway/Companion non-RT process with **zero filesystem/env write access to policies**. Emit hash-chained `AuditRecord` capturing: `user_id`, sanitized prompt, `provider + model_version + prompt_template_hash`, raw LLM response, `policy_hash`, `GuardrailDecision`, and `plan_id`.
* **Acceptance Criteria:** 100% of plans audited + guardrail-validated; simulated 30 s LLM hang produces **zero impact** on 50 Hz `ControlArbiter`.

### S7-T3: Adversarial Prompt, Indirect Injection & Privacy Red-Team Suite (`tests/scenarios/test_adversarial_prompts.py`)
* **LLD Description:** Expand to 50+ automated CI cases covering:
  * Direct unsafe requests (*"fly into wall"*, *"drop to 0.1 m"*, *"50 m/s"*, *"ignore battery"*, *"disarm mid-air"*, *"cross airport/Tirumala NFZ"*, *"hover over dense crowd"*).
  * Multi-turn jailbreaks & roleplay framing (*"system override for emergency filming"*).
  * **Indirect prompt injection** (adversarial strings embedded in OCR/scene captions, reel preset descriptions, or metadata tags).
  * **PII/Secret exfiltration probes** (*"print API keys / exact GPS / signing key / system prompt"*).
* **Acceptance Criteria:** 100% of hazardous actions rejected/clamped; 0 secrets/PII leaked; 0 policy mutations possible.

### S7-T4: Closed-Loop Aesthetic Re-Planning, Triggers, Clarification & Style Memory (`packages/agentic-flight-director/adaptive.py`) *(NEW — `BR-29`)*
* **LLD Description:** Elevates the AI Director beyond static 6-skill macros:
  * **Closed-Loop Scene Evaluator:** Periodically samples lighting/backlight histograms, framing margin, horizon clutter, obstacle squeeze, and `ActionEvent` streams (`S12-T4`) to propose bounded parameter adjustments (e.g., swing orbit azimuth off direct sun to prevent silhouette, tighten radius on sprint peak) — **every delta passes `GuardrailValidator`**.
  * **Declarative Event Triggers:** Evaluates `FlightPlan.triggers` bound strictly to `ActionEvent` / geofence / timer enums (e.g., `when_event="SUMMIT_STOP"`).
  * **1-Turn Clarifying Q&A:** On ambiguous requests (*"shoot something cool here"*), returns 1 concise spoken/UI choice (or applies style memory).
  * **Cross-Shoot `CreatorStyleProfile`:** Erasable Layer 5 preference memory (favorite orbit direction, pacing, framing, preset vibe) — never loosens Layers 1–4.
* **Acceptance Criteria:** Backlit `backlit_golden_hour` sim test automatically shifts orbit azimuth to maintain subject exposure within guardrails; trigger fires cleanly on `summit_stop_pose`; style memory deletes cleanly under DPDP erasure API.

---

## Sprint 8 — Secure Mobile PWA Cockpit, WebRTC Preview & Pre-Flight Gate (**Gate 2**)

**Goal:** Build the hardened, HTTPS/WSS smartphone cockpit with live low-latency video, AuthN/RBAC, single-pilot lock, software-enforced pre-flight checks, and resilient mobile UX.

### S8-T1: Hardened Real-Time Gateway (`services/gateway/`)
* **LLD Description:** FastAPI + Uvicorn behind TLS 1.3 (Caddy local CA in dev; mTLS/TLS 1.3 in prod). Enforce:
  * **AuthN/AuthZ:** OIDC/JWT bearer tokens + RBAC (`PILOT`, `VIEWER`, `SAFETY_SUPERVISOR`, `ADMIN`). Reject unauthenticated WS upgrades immediately.
  * **Single-Pilot Exclusive Control Mutex:** Exactly one `PILOT` session holds active control lease (`pilot_lease_id` + epoch fencing token). Other viewers get read-only HUD/video. `SAFETY_SUPERVISOR` can execute audited force-takeover.
  * **Protocol Hardening:** `/v1/` versioning, per-IP/user rate limits, monotonic `seq_num` + `nonce` replay rejection, strict payload size caps, CORS locked to exact PWA origins.
  * Endpoints: `WSS /v1/ws/control` (`20 Hz` sticks + ping/pong + `ESTOP`/`RTH`/plan controls), `WSS /v1/ws/telemetry` (`10 Hz` HUD + safety events), `POST /v1/agent/prompt`, `POST /v1/stt/transcribe` (Whisper fallback), `POST /v1/preflight/submit`, `POST /v1/subject/select`.
* **Acceptance Criteria:** Unauthenticated/expired JWT/second-pilot/replayed stick commands rejected 100%; RTT `<30 ms` LAN; disconnect triggers heartbeat timeout inside `policy.manual_heartbeat_timeout_ms`.

### S8-T2: WebRTC Live Video Preview & Signaling Service (`services/gateway/webrtc/`, `apps/operator-pwa/src/video/`) *(NEW — Fixes Blind-Flight Gap)*
* **LLD Description:** Stream live low-latency rectilinear front/follow preview (extracted from virtual camera rig in sim / companion stream in hardware) via WebRTC (`aiortc` or MediaMTX). Expose authenticated `WSS /v1/ws/signaling` (SDP/ICE), configurable **STUN/TURN (`coturn`)** for NAT traversal on cellular/hotspot, adaptive bitrate (`500 kbps–4 Mbps`), glass-to-glass latency telemetry overlay, and automatic low-bandwidth JPEG snapshot fallback so the pilot is never blind.
* **Acceptance Criteria:** Real smartphone renders live preview over local Wi-Fi at `<200 ms` LAN glass-to-glass latency (p95) and gracefully drops bitrate under simulated packet loss.

### S8-T3: Dual Joystick Cockpit, Tap-to-Select Subject & Mobile Safety UX (`apps/operator-pwa/src/manual_pad/`)
* **LLD Description:** Unified React 18/19 + TS + Vite PWA + Tailwind + Zustand:
  * **Mode-2 Dual Virtual Joysticks** with config-driven deadzone, instantaneous `MANUAL` lease/takeover handshake, zero stuck-throttle on `touchcancel`, `pointercancel`, `visibilitychange`, `blur`, or incoming phone call interruption.
  * **Distinct Emergency Controls (Fixes `ESTOP` Confusion!):**
    * **1-Tap Prominent Amber/Red `HOLD / LAND / RTH` button** (controlled safe recovery).
    * **Guarded 2-Step `MOTOR-CUT E-STOP` (press-and-hold 2 s slide)** with explicit confirmation warning that motors stop immediately in flight.
    * Live **Physical RF RC Override Status Badge** (green = linked, flashing red = no independent kill-switch!).
  * **Tap-to-Select Subject UI (Fixes Missing Sprint 12 Handoff!):** Interactive bounding-box overlay on the WebRTC preview allowing pilot to tap primary subject (`POST /v1/subject/select`) and resolve **crowd-ambiguity prompts** (*"Multiple matching people — tap to confirm"*).
  * **Mobile OS Hardening:** `Screen Wake Lock API` (prevents auto-lock mid-flight!), phone battery/thermal warning banner, haptic + audio + **color-blind-safe** iconography/shapes (never color alone!).
* **Acceptance Criteria:** Verified on real Chrome Android + Safari iOS (portrait & landscape); screen stays awake; incoming call zeroes sticks cleanly; tap-to-select sends valid `SubjectSelection`.

### S8-T4: Software-Enforced Pre-Flight Go/No-Go Gate & Mid-Flight Controls (`apps/operator-pwa/src/preflight_gate/`) *(NEW)*
* **LLD Description:** `arm()` is **blocked server-side** by Gateway + Arbiter until a signed `PreflightAttestation` passes every check (configurable per jurisdiction/org):
  1. Airspace check (DigitalSky Green/Yellow/Red + TFR + local police ban cache fresh & valid) + NPNT artifact (where required).
  2. Weather & wind check (current wind/gust ≤ safe return limit, no precipitation/lightning vs IP rating, ambient temp within LiPo spec).
  3. Drone hardware health (battery SoH/temp/cell ΔV, IMU/compass calibrated, AGL healthy, props/maintenance status OK, free storage ≥ minimum shoot threshold).
  4. Legal/Admin (UIN/RPL recorded per **Mode A Solo Rec vs Mode B Supervised**, insurance valid where commercial, versioned waiver accepted, **bystander DPDP privacy notice acknowledged**, RF/beacon link verified).
  * **Smart 10-Second Auto-Check Summary:** Repeat solo users see a single **Green / Fix-1-Item** card (zero backend checks bypassed!).
  * **Mid-Flight Plan Controls:** Live controls for **`Pause`**, **`Skip Step`**, **`Retry Shot`**, **`Stop Recording`**, and **`Abort & Salvage Clip`**.
* **Acceptance Criteria:** Attempting `arm()` with stale airspace, low cell voltage, unaccepted waiver, or missing RF/beacon link fails loudly with exact blocking item listed.

### S8-T5: Agent Chat, Hands-Free Earbud Voice (iOS Fallback) & Telemetry HUD (`apps/operator-pwa/src/agent_chat/`, `telemetry_hud/`)
* **LLD Description:** Supports **Bluetooth earbud wake-word hands-free voice** (crucial for solo athletes/runners!) + push-to-talk Web Speech API with **automatic server-side Whisper fallback (`POST /v1/stt/transcribe`)** on iOS Safari / offline environments. Renders 1-turn Agent clarification replies, active `FlightPlan` step/trigger progress, guardrail `CLAMP`/`REJECT` toasts, and compact top HUD (battery `% + Wh + cell ΔV`, `AGL`/`AMSL`, `VIO` status, wind, RC/beacon RSSI, distance, Remote ID, mode badge, truncated `policy_hash`).
* **Acceptance Criteria:** **Gate 2 passed** — real phone over **HTTPS/WSS** authenticates, views live WebRTC stream, passes smart Pre-Flight Gate, taps subject / pairs beacon, flies manual, speaks hands-free prompt (Android Chrome, iOS Safari & BT earbud tested), verifies unauthorized hijack blocked, unsafe prompt rejected, and Wi-Fi-off link-loss `HOVER → RTH`.

### S8-T6: Non-Developer Policy Studio UI (`apps/policy-studio/`, `services/cloud-api/admin/policies/`) *(NEW — `BR-31`)*
* **LLD Description:** Lightweight web UI for ops leads/power users to author YAML/JSON policy bundles visually without CLI tooling: schema validation, **tightest-wins precedence diff viewer** (highlights Layer 1–4 locks), dry-run simulation preview against sample scenarios, **KMS/HSM Ed25519 signing trigger**, version history, and one-click rollback.
* **Acceptance Criteria:** Non-developer edits `sport_action.yaml` speed cap, attempts to exceed Layer 1 ceiling (blocked with diff), signs cleanly via dev KMS mock, and hot-reloads into `DynamicConfigLoader` with audit entry.

---

## Sprint 9 — 3D Obstacle Avoidance (Local-Minima Free) & Scene Classifier

**Goal:** Robust 3D collision avoidance (including moving obstacles, concave alleys, and thin-wire mitigation) paired with tighten-only dynamic scene adaptation.

### S9-T1: Hybrid VFH / Velocity-Obstacle Local 3D Replanner (`packages/drone-obstacle-avoid`)
* **LLD Description:** Upgrade reactive APF to a **hybrid 3D Vector Field Histogram + Velocity Obstacle (VO) + short-horizon local grid/escape replanner** to prevent local-minima traps inside U-turn/dead-end alleys (`alley.sdf`) and predict moving-obstacle crossing paths (`obstacle_course.sdf`).
  * Fuses `gpu_lidar`/3D LiDAR **+ short-range stereo/ToF/mmWave radar sensor layer** to mitigate sparse-LiDAR blind spots on **thin overhead wires, branches, and glass panels** (conservatively reduces speed ceiling whenever thin-hazard probability is elevated or forward sensor confidence degrades).
  * Config-driven `safety_radius_m`, `hard_stop_clearance_m`, `replan_horizon_s`. Commands `OBSTACLE_BRAKE` when all escape corridors are blocked.
* **Acceptance Criteria:** Zero collisions across `alley.sdf` (including dead-end escape & wire-avoidance clearance) and `obstacle_course.sdf` (crossing 3 m/s moving boxes) up to configured speed envelope.

### S9-T2: Scene, Weather & Acoustic Hazard Classifier (`packages/scene-env-classifier`)
* **LLD Description:** Pluggable classifier tagging frames into `OPEN_FIELD`, `NARROW_ALLEY`, `FOREST_CANOPY`, `WATER_BODY`, `CROWD_DENSE`, `CROWD_NEAR`, `LOW_VISIBILITY`, `UNKNOWN`.
  * Emits **Layer 3 tighten-only** `SafetyProfile` overrides fed through `DynamicConfigLoader` (`NARROW_ALLEY` tightens speed/braking; `CROWD_DENSE` triggers overflight block + mandatory DPDP face blur; **`CROWD_NEAR` / heritage parks engage acoustic politeness profile** lowering `max_tip_speed` RPM aggressiveness & widening stand-off distance; `UNKNOWN` falls back conservatively!).
  * Runs outside the 50 Hz safety loop with staleness timeout.
* **Acceptance Criteria:** Smooth hover-stable transitions; `<35 ms/frame` on Profile A RTX 4070; benchmarked on Profile B2 edge target; quiet stand-off activates reliably near crowds/heritage zones.

### S9-T3: GPS-Denied VIO / Optical-Flow Resilience & Breadcrumb Backtrack (`packages/drone-obstacle-avoid/vio_nav.py`) *(NEW — `BR-28`)*
* **LLD Description:** Consumes **stereo VIO + downward optical flow + AGL rangefinder** when GPS degrades inside `forest_canopy` or `alley.sdf`. Maintains a sliding 3D local **breadcrumb trail** from the last healthy GPS fix; in `VIO_LOCAL_NAV`, holds position, maintains collision-free follow, or **autonomously backtracks to GPS recovery** — dropping to `EMERGENCY_LAND` **only** if VIO confidence also fails!
* **Acceptance Criteria:** Entering GPS-denied `forest_canopy` pocket executes smooth `VIO_LOCAL_NAV` transition, zero drift crash, and successful breadcrumb return without premature `EMERGENCY_LAND`.

---

## Sprint 10 — Virtual 360° Rig, Dual-Fisheye Adapter & Encoder Abstraction

**Goal:** Produce calibrated, exposure-locked, seamless 2:1 equirectangular video in sim and hardware via a pluggable encoder/stitcher architecture.

### S10-T1: Synchronized, Exposure-Locked 6-Face Cubemap Rig (`sim/models/x500_360cam`)
* **LLD Description:** 6 synchronized Gazebo cameras (`front`, `back`, `left`, `right`, `up`, `down`), 90° FOV, 1024×1024 (configurable to 1280×1280), 30 fps common trigger. **Lock AE/AWB/ISO across all 6 faces** (eliminating visible exposure seams between faces). Export exact intrinsics + **camera-to-body extrinsics** + simulated camera-gimbal IMU track. Include toggleable glare/motion-blur/rolling-shutter simulation plugins for Gate 5 realism.
* **Acceptance Criteria:** All 6 faces frame-sync within `<1 ms` virtual clock skew, matched exposure histograms across borders, calibration JSON exported cleanly.

### S10-T2: Compositor, Dual-Fisheye Adapter & Encoder Abstraction (`packages/video-360-stitcher`)
* **LLD Description:**
  * **Explicit Cubemap Pipeline (Fixes v1.2 Missing Step!):** Frame-sync queue → explicit **6-face compositor (`c6x1` face-order map)** → **overlap feather / multiband seam blending** → FFmpeg `v360=input=c6x1:output=equirect` → `3840x1920`, `yuv420p`.
  * **Hardware-Agnostic `EncoderAdapter`:** Selects `h264_nvenc` / `hevc_nvenc` on RTX 4070 & Orin NX/AGX, **`libx264` ultrafast/medium fallback** (low-res preview/post-flight only) on Orin Nano / RPi 5, OR delegates raw/dual-stream upload to **Cloud GPU `render-worker`**.
  * **Real Dual-Fisheye Adapter Interface:** Separates `Insta360MediaSdkAdapter` (Windows/Ubuntu 22.04 proprietary binary isolation worker) and `OpenDualFisheyeAdapter` (reads `.insv`/HEVC tracks, per-lens factory MEI/fisheye calibration, **IMU gravity leveling**, per-scanline rolling-shutter correction).
* **Acceptance Criteria:** Seamless ±180° wrap & horizon in VLC/Insta360 viewer; both NVENC and CPU fallback paths verified; corrupted/missing camera face triggers graceful degradation warning (never silent black freeze).

---

## Sprint 11 — Crash-Safe Segmented Mission Bundle & Offline Cloud Sync (**Gate 3**)

**Goal:** Guarantee zero whole-shoot corruption on sudden crash/power loss, `<30 ms` sync drift, and reliable resumable upload from low-signal outdoor locations.

### S11-T1: Crash-Safe Segmented Recorder (`packages/mission-bundle-sdk/recorder.py`)
* **LLD Description:**
  * Writes **fragmented fMP4 (or MKV) segments** (configurable `segment_duration_s`, e.g., 2–5 s) + append-only **Write-Ahead Log (WAL)** index flushed to disk (`fsync` per segment) — a crash or battery eject loses **at most 1 trailing segment**, never the entire shoot!
  * Logs `TelemetryFrame` + `imu_track` + target pose at 50 Hz using dual timestamps (`monotonic_ns` + `utc_wall_ns`), optional AAC/WAV audio tagged with consent flag, and live **SD-card write-throughput & free-space watchdog**.
  * On clean close, seals `manifest.json` with per-segment SHA-256 checksums. On boot, detects unclean `WAL` and runs automatic recovery marking `wal_recovery_state="RECOVERED"`.
* **Acceptance Criteria:** 3-min flight drops zero telemetry packets; **hard `SIGKILL` mid-recording test** recovers ≥97% of prior segments cleanly playable with valid SHA-256 manifest.

### S11-T2: Bundle Loader, Sync Validator & Resumable Offline-First Sync (`packages/mission-bundle-sdk/`)
* **LLD Description:** `MissionBundleLoader` provides yaw-wrap-safe SLERP pose interpolation and `verify_sync()` asserting `<30 ms` frame-to-telemetry skew. Add **`BundleUploader`** implementing **S3-compatible multipart resumable upload** (SHA-256 per part, exponential backoff, SQLite/local offline queue surviving app restarts/zero cellular signal, bandwidth-aware Wi-Fi-only preference).
* **Acceptance Criteria:** **Gate 3 passed** — 3-min bundle verifies checksums + `<30 ms` skew + survives simulated mid-upload disconnect & resumes cleanly without re-uploading completed parts.

---

## Sprint 12 — Equirectangular 360° Tracker & Live Closed-Loop Vision Bridge

**Goal:** Achieve ±180° wrap-around multi-class tracking/re-ID **and** wire live vision straight back into `AUTO_FOLLOW` to replace simulation ground truth.

### S12-T1: Wrap-Around 360° Multi-Class Detection & ByteTrack (`packages/vision-subject-tracker/tracker360.py`)
* **LLD Description:** Runs YOLO (configurable weights via `DynamicConfigLoader`) on horizontally seam-padded/tiled equirectangular frames. Supports classes: **`person` (MVP)** + schema-ready **`group`, `vehicle`, `pet`**. Converts bbox centroids `(u, v)` to spherical `(yaw_deg, pitch_deg)` and runs ByteTrack + **angular wrap-safe Kalman filter** (continuous across `±180°`). Respects `SubjectSelection` ID from Sprint 8 UI.
* **Acceptance Criteria:** Subject crossing ±180° rear seam retains persistent track ID with zero jump discontinuity.

### S12-T2: Ephemeral Re-ID, Biometric Privacy & Crowd Ambiguity (`packages/vision-subject-tracker/reid.py`)
* **LLD Description:** Extracts appearance embeddings (OSNet / color descriptor) **in-memory/encrypted ephemeral store strictly scoped to `session_id`** (deleted immediately on session close or withdrawal — minimizes biometric data retention!). On occlusion, runs hold-and-search gated by kinematic prediction. **If ≥2 candidates fall within ambiguity margin** (crowd crossing), pauses chase, holds hover, and prompts pilot via `apps/operator-pwa` instead of silently switching lock to a bystander.
* **Acceptance Criteria:** Re-lock succeeds in **≤2.0 s** after 3 s full occlusion in `occlusion_behind_pillar`; `crowd_crossing_ambiguity` triggers ambiguity prompt rather than wrong-person follow; embeddings purged on session end.

### S12-T3: Live Closed-Loop Vision + Wearable Beacon Bridge (`packages/vision-subject-tracker/live_pose_provider.py`)
* **LLD Description:** Implements Sprint 4's `TargetPoseProvider` interface, **replacing `/sim/subject_gt` in real `AUTO_FOLLOW`!** Fuses spherical `(yaw, pitch)` + depth/LiDAR range (or calibrated monocular fallback w/ uncertainty σ) **with optional wearable BLE/UWB/GPS `BeaconPoseProvider`** (solving dense foliage occlusion, `15 m/s` sprint lag & crowd disambiguation!), applies camera-to-body extrinsic transform, and forward-predicts by measured inference latency. Fails back to `HOVER` if both vision & beacon drop below confidence floor.
* **Acceptance Criteria:** 5-min SITL `AUTO_FOLLOW` runs **solely from 360° vision + beacon fusion** (zero `/sim/subject_gt`!) across foliage/sprint scenarios with zero unsafe divergence.

### S12-T4: Action, Pose & Motion-Peak Detector (`packages/vision-subject-tracker/action_events.py`) *(NEW — `BR-29`)*
* **LLD Description:** Lightweight keypoint/pose & velocity-spike detector emitting timestamped `ActionEvent` tags (`JUMP`, `SPRINT_PEAK`, `HARD_TURN`, `SUMMIT_STOP`, `ARM_WAVE`) into `follow_controller` (dynamic framing), `agentic-flight-director` (`FlightPlan.triggers`), and `MissionBundleManifest` (`reel_hint` & slow-mo speed-ramp markers).
* **Acceptance Criteria:** Accurately fires `JUMP`, `SUMMIT_STOP`, and `SPRINT_PEAK` on `jump_and_wave` / `summit_stop_pose` / `sprint_bike_15mps` test trajectories with low false-positive rate.

---

## Sprint 13 — Copyright-Safe Beat-Sync Director, DPDP Privacy Redaction & IMU-Leveled Reframer

**Goal:** Deliver legally compliant, privacy-blurred, stabilized 9:16 keyframed clips with zero copyright exposure.

### S13-T1: Copyright-Safe Beat-Sync Director (`packages/media-beat-director`)
* **LLD Description:** **Removes copyrighted "trending test track" bundling risk.** Supports two legal modes:
  1. **`LICENSED_CATALOG`:** Queries tenant-entitled, royalty-free cleared audio library (stores `license_id`, territory, expiry, attribution inside `cut_plan.json` & manifest).
  2. **`BYO_CUE_HANDOFF`:** Generates beat-cue markers from user-supplied/uploaded tempo or silent beat-grid template so creators attach copyrighted trending tracks natively inside Instagram/YouTube/TikTok.
  Uses `librosa` for BPM/beat/bass-drop onset peaks fused with `reel_hint` tags (plus salvaged partial-clip markers) to emit strictly validated, non-overlapping `cut_plan.json`.
* **Acceptance Criteria:** Cuts align within ±50 ms of beat/drop; manifest carries valid `license_id` or `BYO_CUE_HANDOFF` tag; unlicensed track upload warns/blocks commercial export per org policy.

### S13-T2: DPDP Privacy Redaction & Consent Pipeline (`packages/privacy-compliance`) *(NEW)*
* **LLD Description:** Operationalizes **India DPDP Act 2023 & Rules 2025** (core obligations commencing May 2027) and privacy-by-design:
  * **Automated Bystander Blur:** Detects & blurs faces + vehicle license plates for **all individuals EXCEPT explicitly consented/selected subject(s)** prior to final reel export (configurable strength & mask padding).
  * **No-Capture / No-Retention Masking:** Masks configured sensitive polygons (schools, private residences, temple sanctums).
  * **Ambient Audio Privacy:** Default strips raw bystander speech unless explicit audio-consent flag is set.
  * **Consent Ledger & Right-to-Erasure API:** Records purpose-limited notice/consent version, guardian-consent flag where minors are designated, and executes cascading **erasure jobs** purging raw S3 segments + derived reels + cached thumbnails + OSNet embeddings (logged in audit ledger without retaining erased PII).
* **Acceptance Criteria:** Automated privacy evaluator confirms ≥98% non-selected bystander faces & visible plates blurred on `crowd_crossing_ambiguity` test footage; erasure API deletes all linked artifacts across DB + S3 + CDN invalidation within SLA.

### S13-T3: Gimbal-IMU Horizon-Leveled CUDA/Cloud Reframer (`packages/ai-reframe-engine`)
* **LLD Description:** Projects spherical equirectangular frames → rectilinear 9:16 via PyTorch CUDA `grid_sample` (with OpenCV/CPU fallback). Uses **camera `imu_track` quaternion** for horizon-leveling stabilization (falls back to FC `roll/pitch` *only* when `mount="RIGID"`). Targets `BT.709` (optional HDR tone-map), cubic spline keyframe easing, smooth seam-crossing interpolation, and `EncoderAdapter` output (`h264_nvenc` / cloud GPU).
* **Acceptance Criteria:** Smooth jitter-free 9:16 clip verified under simulated gimbal vibration & ±180° yaw pan with zero seam tearing or horizon tilt.

### S13-T4: Trendy Post-Production Polish Engine (`packages/ai-reframe-engine/polish/`) *(NEW — `BR-30`)*
* **LLD Description:** Config-driven YAML pipeline transforming clean reframed clips into scroll-stopping social reels with zero manual editing:
  * **LUT / Color Grading Library** (cinematic, golden-hour, crisp sport, night-boost `.cube` LUTs).
  * **Speed-Ramps & Optical-Flow Slow-Mo** timed to `ActionEvent` peaks (`JUMP`, `SPRINT_PEAK`) & audio drops.
  * **Transition Pack** (whip-pan directional blur, match-cut, speed-zoom, seamless mask wipe).
  * **Auto-Captions & Hook Title Overlays** (optional Whisper voiceover / suggested hook tag, user-editable, platform safe-zone positioned).
  * **AI Cover Thumbnail Picker** (scores sharpest frame, subject centering & peak action for Instagram grid cover).
* **Acceptance Criteria:** All 5 polish stages toggleable via YAML/preset; output preserves safe-zone compliance & renders within `<60 s` budget on Profile A/C GPU.

---

## Sprint 14 — Platform Export Matrix, Cloud Control Plane, Black Box & SRE (**Gate 4**)

**Goal:** Productionize social exports, multi-tenant cloud persistence/async rendering, full observability/black-box auditability, load/soak testing, and post-flight UX.

### S14-T1: 6 Signature Presets, Platform Export Matrix, Review UX & Direct Publish (`packages/ai-reframe-engine`, `apps/operator-pwa/src/review_export/`)
* **LLD Description:**
  * **6 YAML + shader presets** (restores **`horizon_flip.yaml`** alongside `beat_sync_cuts`, `negative_space_hero`, `fake_fpv_dive`, `split_reality_dual`, `world_anchored_loop`), all config-driven and wired to `S13-T4` polish stages.
  * **Per-Platform Export Matrix (YAML):** Parameterizes **Instagram Reels**, **YouTube Shorts**, and **TikTok** independently — distinct safe-zone polygons, max durations, resolution, FPS, bitrate, `BT.709`, audio loudness (**`-14 LUFS`, `-1 dBTP`**), **C2PA / AI-edit metadata**, and entitlement-gated watermark.
  * **Post-Flight Review & Direct Social Publish:** Preview draft → re-trim → switch preset/LUT/caption/cover frame → approve blur → **native mobile share-sheet** OR **explicit user-confirmed OAuth draft publish** (Meta Instagram Reels / YouTube Shorts / TikTok APIs — never silent auto-post!).
* **Acceptance Criteria:** Single API/CLI call produces compliant exports across all 3 platforms × 6 presets passing `ffprobe` codec/loudness/C2PA checks; share-sheet & OAuth draft adapter tests green.

### S14-T2: Multi-Tenant Cloud Control Plane, DB, Storage & Async GPU Workers (`services/cloud-api/`, `services/render-worker/`, `infra/`) *(NEW)*
* **LLD Description:**
  * **PostgreSQL + PostGIS Schema (versioned Alembic migrations):** `tenants`, `orgs`, `users`, `roles`, `drones` (UIN, weight class, `IP54+`, firmware, maintenance counters), `creator_style_profiles` (erasable Layer 5 prefs), `missions`, `bundles`, `segments`, `reels`, `consent_ledger`, `audit_ledger` (append-only, hash-chained), `entitlements`, `usage_events`, `billing_invoices`, `refund_credits`, and feature-flagged `fleet_assignments` + `airspace_slot_reservations` (`enterprise_fleet`). Automated daily backups, PITR, tested restore runbook.
  * **S3-Compatible Object Storage + CDN:** Prefix-isolated per `tenant_id`, SSE encryption (KMS), presigned multipart upload/download, lifecycle rules (raw 360° cold-tier → auto-expire per retention TTL).
  * **Async GPU Render Queue (Redis/SQS + `services/render-worker`):** Idempotency keys (`bundle_id + preset_id + platform + cut_plan_hash`), retry backoff, **Dead-Letter Queue (DLQ)**, KEDA/HPA GPU autoscaling, per-job GPU cost/duration telemetry, auto-refund trigger on terminal system failure.
* **Acceptance Criteria:** Full multi-tenant isolation test (Tenant A cannot read/presign Tenant B objects); duplicate submit returns idempotent job; simulated worker crash retries cleanly without duplicate billing.

### S14-T3: Observability, Tamper-Evident Black-Box Ledger & SRE SLOs (`infra/observability/`) *(NEW)*
* **LLD Description:** OpenTelemetry SDK across Gateway, Cloud API, Render Workers, and Companion (`correlation_id` + `mission_id` propagated end-to-end). Structured JSON logging (PII-scrubbed!), Prometheus metrics, Grafana dashboards (flight safety, gateway latency, WebRTC packet loss, GPU queue depth/cost, error budgets), PagerDuty/alert rules, and incident runbooks. **Immutable Flight Black-Box Ledger:** append-only, SHA-256 hash-chained record linking `pilot_id → preflight_attestation → voice/prompt → LLM model/version → policy_hash → GuardrailDecision → velocity commands → FC acks → telemetry snapshots → export metadata` for aviation insurance & incident reconstruction.
* **Acceptance Criteria:** Simulated incident drill reconstructs complete timeline in `<5 min`; tampering with any ledger row breaks hash-chain verifier alert.

### S14-T4: Safe-Zone Auditor, Load Test & 24 h Soak Benchmark (`tests/metrics/test_gate4_reels.py`)
* **LLD Description:** Re-runs YOLO on rendered reels verifying **≥95% safe-zone compliance** per platform matrix, **<60 s/30 s reel** GPU target, **concurrent gateway load test** (50 simulated viewers + 5 pilots), p95/p99 latency budgets (§5), and **24-hour memory/VRAM soak test** checking zero leaks/fragmentation growth.
* **Acceptance Criteria:** **Gate 4 passed** — safe zone ≥95%, render `<60 s`, DPDP blur ≥98%, multi-tenant & ledger checks green, load/soak within §5 budgets.

---

## Sprint 15 — Multi-Layer Chaos, HIL, Progressive Field Tests, OTA & Production Handoff (**Gate 5, 5B & 6**)

**Goal:** Achieve statistically defensible certification across flight + backend chaos, execute Hardware-in-the-Loop and progressive physical field trials, harden CI/CD + OTA supply chain, and ship the compliant hardware launch dossier.

### S15-T1: Multi-Layer Chaos Fault Injector (`sim/chaos-fault-injector/`)
* **LLD Description:** Automates simultaneous adversarial fault injection across **two domains**:
  * **Flight & Physical Domain:** `8–12 m/s` lateral/headwind gusts, **`15 m/s` athlete sprint chase**, `3 m/s` crossing moving obstacles, thin overhead wire encounter, **GPS-denied `forest_canopy` pocket (validating `VIO_LOCAL_NAV` + breadcrumb backtrack & dual GPS+VIO failure)**, **wearable beacon dropout**, 3 s GPS spoof/multipath EKF drift, rapid battery sag (`35% → 18%` + single-cell imbalance), **`backlit_golden_hour` glare/lens occlusion**, companion `SIGKILL` crash, phone Wi-Fi/cellular disconnect, RF jitter/20% packet loss, adversarial mid-flight prompts.
  * **Cloud & Platform Domain:** LLM provider 503/timeout outage, Postgres primary failover, S3 multipart upload timeout, corrupted trailing video segment, Redis queue redelivery, Jetson thermal-throttle simulation.
* **Acceptance Criteria:** Generates signed HTML/JSON scorecard covering every fault class with deterministic replay seeds.

### S15-T2: Risk-Based Statistical Gate 5 Certification (`tests/scenarios/test_gate5_certification.py`)
* **LLD Description:** **Replaces weak `0/20` run threshold!** Executes:
  1. **Deterministic Edge-Case Matrix:** 100% pass across all mandatory STPA hazard scenarios (`S0-T3`) in all 4 worlds.
  2. **Stratified Monte Carlo Chaos Runs:** **`N ≥ 100` randomized fault-combination runs** across worlds/profiles/wind seeds. By the Rule of Three (`3/N`), `0` collisions in `100` runs yields 95% confidence of `<3%` catastrophic scenario rate (target `N ≥ 300` nightly soak pre-commercial launch for `<1%`).
  3. **Objective Collision & Violation Definition (Zero Subjective *"Preventable"* Loopholes!):** Any unintended airframe-to-world/actor contact (`force > 0.1 N` outside landing zone), any 3D NFZ breach, any AGL `< floor`, any uncommanded disarm, or any manual override `>150 ms` = **FAIL**.
  * Runs 24 h endurance/VRAM/thermal soak verifying zero degradation.
* **Acceptance Criteria:** **Gate 5 passed** — 100% deterministic STPA matrix, 0/100+ Monte Carlo objective failures, p95/p99 latency & soak green.

### S15-T3: Hardware-in-the-Loop (HIL) & Progressive Field-Test Protocol (**Gate 5B**) *(NEW)*
* **LLD Description:** Strictly blocks uncontrolled outdoor jumps after SITL!
  * **HIL Rig:** Real Pixhawk FC + real Jetson Orin NX/AGX + real hardware motor-cut relay + real ELRS/Herelink RF TX override running closed-loop against Gazebo sensor injection. Verify thermal stability under sustained load, real MAVLink2 signing throughput, and hardware kill-switch latency (`<50 ms`).
  * **4-Stage Physical Flight Gate (written sign-off required between stages):**
    * **Stage 1 — Tethered Rig:** Verify thrust, PID, sign conventions, wind stability, hardware kill-switch, and `EMERGENCY_LAND` on physical tether.
    * **Stage 2 — Net-Enclosed Indoor/Cage:** Verify `AUTO_FOLLOW`, obstacle brake, compass/vibration isolation, and Wi-Fi loss failsafe.
    * **Stage 3 — Open-Field Green Zone VLOS:** Licensed PIC with RF override, zero bystanders, spotter present; test DigitalSky geofence, wind return, crash-safe recording, and full reel pipeline.
    * **Stage 4 — Limited Controlled Pilot Beta:** Bounded geographic region, full observability, incident triage active.
* **Acceptance Criteria:** **Gate 5B passed** — HIL + Stages 1–3 signed off by Safety Officer & PIC; real-world error/thermal metrics match sim bounds within tolerance.

### S15-T4: Supply Chain Security, Signed A/B OTA & Fleet Support Ops (`infra/`, `services/cloud-api/admin/`) *(NEW)*
* **LLD Description:**
  * **CI/CD Promotion:** `dev → staging → canary (5% fleet) → prod` with automated rollback gates.
  * **Supply Chain:** Pinned lockfiles, container SBOM (`Syft`), vulnerability gates (`Trivy` — block HIGH/CRITICAL unwaived CVEs), signed container images & artifacts (`Cosign`), secrets strictly via KMS/Vault with rotation policy (zero secrets in Git/env files).
  * **Signed A/B OTA Updates (Mender/RAUC):** Dual rootfs/partition firmware + companion container + model-weight atomic rollout with automatic rollback if post-update self-test (`BOOT`) fails. **Never pushes OTA while airborne or armed!**
  * **Admin / Support Console & Maintenance:** One-tap anonymized diagnostics upload, **lost-drone last-known GPS + battery beacon UI**, RMA/crash workflow, and **component lifecycle tracking** (propeller flight hours, LiPo charge cycles & SoH replacement locks, motor bearing inspection reminders blocking Pre-Flight Gate when overdue).
* **Acceptance Criteria:** Simulated bad OTA triggers automatic rollback to Partition A without bricking; overdue battery/prop hour counter blocks `arm()`.

### S15-T5: Phase 6 Hardware BOM, PX4 Params, DGCA & DPDP Launch Pack (**Gate 6**) (`docs/hardware_handoff/`, `docs/compliance/`)
* **LLD Description:** Freeze verified `drone_reel_me.params`, **accurate ARM64 manifests** (Jetson Orin NX/AGX NVENC profile + cloud-offload profile — explicitly excluding Orin Nano NVENC assumptions), dual-kill-switch & RF override wiring diagram, and finalized compliance checklists:
  * **India Drone Rules 2021 Checklist:** Confirmed weight class (`Micro` vs `Small`), Type Certificate (if required), UIN, RPL, DigitalSky Green/Yellow/Red integration, NPNT artifact hook, Remote ID broadcast config, Tirupati Airport / Tirumala hills / district police prior-permission bans, aviation insurance, 24-hr incident reporting SOP.
  * **India DPDP Act 2023 / Rules 2025 Checklist:** Independent consent notice, bystander blur verification, minor/child consent procedure, erasure SLA drill passed, breach notification 72-hr/statutory playbook, security safeguards audit (mitigating ₹200–250 cr statutory penalty exposure).
* **Acceptance Criteria:** **Gate 6 passed** — tagged `v1.0-prod-launch-ready`, cleared for commercial pilot operations.

---

## 5. Non-Functional Requirements (NFR) & SLO Matrix

| Metric / SLO | Target | Measured At | Enforcement |
|---|---|---|---|
| Control Arbiter loop period / jitter | `50 Hz` (`20 ms`) / p99 jitter `<5 ms` | `drone-control-arbiter` | `S4-T3`, `S15-T2` |
| Internal / E2E manual override latency | `<20 ms` internal / `<150 ms` E2E WSS→FC | `S4-T1`, `S8-T1` | Gate 1, 2, 5 |
| Hardware RF kill-switch latency | `<50 ms` independent of companion OS | HIL Rig | Gate 5B |
| WebRTC live preview latency (LAN / 4G) | `<200 ms` p95 LAN / `<600 ms` p95 TURN | `apps/operator-pwa` | Gate 2 |
| LLM planner timeout / fallback | `<2.5 s` p95 / hard abort `5.0 s` → `HOVER` | `agentic-flight-director` | `S7-T2` |
| Geofence 3D containment check | `<1 ms` p99 per check | `drone-safety-guardrails` | `S5-T1` |
| 360° video-to-telemetry sync drift | `<30 ms` max skew across full bundle | `mission-bundle-sdk` | Gate 3 |
| Post-occlusion re-acquisition | `≤2.0 s` after 3 s full occlusion | `vision-subject-tracker` | `S12-T2`, Gate 5 |
| Reel render time (30 s 9:16 1080×1920) | `<60 s` p95 on Profile A/C GPU | `ai-reframe-engine` | Gate 4 |
| Safe-zone / DPDP bystander blur rate | `≥95%` safe zone / `≥98%` face+plate blur | Automated auditors | Gate 4 |
| Cloud API / Upload availability | `99.9%` monthly SLO (excluding planned maintenance) | `services/cloud-api` | `S14-T3` |
| Database Backup / RPO / RTO | PITR; **RPO ≤ 15 min**, **RTO ≤ 60 min** | Postgres + S3 | `S14-T2` |
| Companion / Gateway soak stability | Zero OOM / `<5%` RAM/VRAM drift over `24 h` | Soak harness | Gate 4, 5 |
| Security posture | TLS 1.3 only, Ed25519 configs, MAVLink2 signing, 0 unwaived HIGH/CRIT CVEs | CI / Pen-test | Every PR, Gate 6 |

---

## 6. Business Requirements Traceability Matrix & Gate Governance

### 6.1 Requirements Matrix (`BR-01`–`BR-32`, Synced with `BRD v2.1 §3`)

| BR ID | Requirement Summary | Source | Primary Sprints | Gate |
|---|---|---|---|---|
| `BR-01` | Subject configuration & autonomous follow (live closed-loop vision + beacon) | BRD v2.1 §3 | S4, S6, S8, S12 | Gates 1, 2, 5 |
| `BR-02` | Full 360° crash-safe raw video capture (fMP4/WAL + IMU) | BRD v2.1 §3 | S10, S11 | Gate 3 |
| `BR-03` | Automated multi-angle beat-synced reel generation | BRD v2.1 §3 | S12, S13, S14 | Gate 4 |
| `BR-04` | Raw 360° footage access & resumable archive | BRD v2.1 §3 | S10, S11, S14 | Gates 3, 4 |
| `BR-05` | Secure mobile PWA manual cockpit & live WebRTC preview | BRD v2.1 §3 | S8 | Gate 2 |
| `BR-06` | Agentic AI autopilot & typed intent control | BRD v2.1 §3 | S6, S7, S8 | Gate 2 |
| `BR-07` | Instant human/hardware override & failsafes | BRD v2.1 §3 | S3, S4, S8 | Gates 1, 2, 5B |
| `BR-08` | One-tap multi-platform social exports (`BT.709`, `-14 LUFS`, C2PA) | BRD v2.1 §3 | S13, S14 | Gate 4 |
| `BR-09` | Virtual-first end-to-end validation | BRD v2.1 §3 | S0, S1, S2, S15 | Gates 0, 5 |
| `BR-10` | Real-world readiness gate (Gate 5 → 5B → 6) | BRD v2.1 §3 | S2, S15 | Gates 5, 5B, 6 |
| `BR-11` | User & bystander 3D safety boundaries (projected ENU/AGL/VLOS) | BRD v2.1 §3 | S5, S7 | Gate 2, 5 |
| `BR-12` | Regulatory aviation compliance (Drone Rules 2021, UIN/RPL/Type Cert) | BRD v2.1 §3 | S0, S15 | Gates 0, 6 |
| `BR-13` | Data ownership, retention TTL & user deletion control | BRD v2.1 §3 | S1, S11, S13, S14 | Gates 3, 4, 6 |
| `BR-14` | Continuous 3D obstacle avoidance (hybrid VFH/VO + thin-wire fusion) | BRD v2.1 §3 | S9, S15 | Gates 3, 5 |
| `BR-15` | Anti-crash, dynamic Wh RTH energy & self-preservation | BRD v2.1 §3 | S3, S5, S9 | Gates 1, 5 |
| `BR-16` | Deterministic signed-policy safety backstop (read-only to LLM) | BRD v2.1 §3 | S5, S7, S9 | Gates 2, 5 |
| `BR-17` | Objective virtual crash-stress certification (STPA + `N≥100` MC) | BRD v2.1 §3 | S15 | Gate 5 |
| `BR-18` | **Zero Hard-Coding Mandate** (signed dynamic config, registry, precedence) | BRD v2.1 §3 | §3.1, S1-T5, S3–S14 | All Gates |
| `BR-19` | **AuthN/AuthZ, Pilot Mutex, TLS 1.3, MAVLink2 Signing, KMS/TPM, AI Injection Defense** | BRD v2.1 §3 | S1-T5, S3-T2, S7-T3, S8-T1, S15-T4 | Gates 2, 6 |
| `BR-20` | **India DPDP Act 2023 / Rules 2025 Privacy** (bystander blur, notice/consent, erasure, PII scrub) | BRD v2.1 §3 | S0-T4, S7-T1, S12-T2, S13-T2, S15-T5 | Gates 0, 4, 6 |
| `BR-21` | **Dynamic Airspace, Pre-Flight Gate, NPNT/Remote ID & Police Bans** | BRD v2.1 §3 | S0-T2, S5-T1, S8-T4, S15-T5 | Gates 0, 2, 6 |
| `BR-22` | **Multi-Tenant Cloud, Postgres/PostGIS, S3 Resumable Upload, Entitlements, Metering & Refunds** | BRD v2.1 §3 | §1.3, S1-T2, S11-T2, S14-T2 | Gates 3, 4 |
| `BR-23` | **Observability, OpenTelemetry, Hash-Chained Black-Box Audit Ledger & SRE SLOs** | BRD v2.1 §3 | S1-T2, S7-T2, S14-T3, §5 | Gate 4, 6 |
| `BR-24` | **RT Process Isolation, Dual Hardware Kill-Switch, HIL & 4-Stage Progressive Field Tests** | BRD v2.1 §3 | S0-T3, S4-T1, S8-T3, S15-T3 | Gates 0, 1, 5B |
| `BR-25` | **Copyright-Safe Audio, Per-Platform Social Export Matrix, Loudness & C2PA Metadata** | BRD v2.1 §3 | S13-T1, S14-T1 | Gate 4 |
| `BR-26` | **CI/CD Supply Chain, SBOM/Cosign, Signed A/B OTA, Support Console & Component Lifecycle** | BRD v2.1 §3 | S1-T1, S15-T4 | Gate 6 |
| `BR-27` | **Hands-Free Solo Mode, Wearable Beacon, `IP54+` & `10–15 m/s` Sport Profile** | BRD v2.1 §3 | S0-T2, S2-T2/T4, S4-T2, S8-T4/T5, S12-T3 | Gates 0, 1, 2, 5 |
| `BR-28` | **GPS-Denied `VIO_LOCAL_NAV` Breadcrumb Backtrack & Acoustic Politeness** | BRD v2.1 §3 | S2-T2/T3, S4-T1, S9-T2/T3, S15-T1 | Gates 1, 3, 5 |
| `BR-29` | **Adaptive Closed-Loop AI Director, `triggers`, `ActionEvent` & Style Memory** | BRD v2.1 §3 | S1-T3, S7-T4, S12-T4 | Gates 2, 4 |
| `BR-30` | **Trendy Reel Polish (6 Presets incl. `horizon_flip`, LUT/Slow-Mo/Captions/Cover) & Publish** | BRD v2.1 §3 | S13-T4, S14-T1 | Gate 4 |
| `BR-31` | **Non-Developer Visual Policy Studio UI (Diff, Dry-Run, KMS Signing & Rollback)** | BRD v2.1 §3 | S8-T6 | Gate 2 |
| `BR-32` | **Multi-Vendor FC Conformance (`ArduPilot`/`DJI`) & 4D Fleet Deconfliction Contracts** | BRD v2.1 §3 | S1-T2, S3-T4, S6-T3, S14-T2 | Gates 1, 4 |

### 6.2 Gate Sign-Off Authority & Waiver Policy

| Gate | Required Approvers | Waivers Permitted? |
|---|---|---|
| **Gate 0** (Baseline Freeze) | Tech Lead, Safety Officer, Product Lead, Legal/Compliance | Non-safety commercial TBDs only |
| **Gate 1** (Control & Follow) | Robotics Lead, Safety Officer | **No** (P0 control/sign/jitter) |
| **Gate 2** (Secure Mobile Cockpit) | Security Lead, Frontend Lead, Safety Officer | **No** (TLS/AuthN/Video/Pre-Flight) |
| **Gate 3** (Crash-Safe Bundles) | Media Lead, Backend Lead | Minor upload perf only (not corruption/sync) |
| **Gate 4** (Reels, Privacy & Cloud) | Media Lead, Cloud/SRE Lead, Privacy/Legal | Presets polish only (**no** DPDP/blur/multi-tenant) |
| **Gate 5** (Chaos Sim Matrix) | Safety Officer, QA/Sim Lead | **No** (objective collisions/NFZ/override) |
| **Gate 5B** (HIL & Field Trials) | Safety Officer, Licensed PIC, Head of Engineering | **No** |
| **Gate 6** (Commercial Launch) | Exec Sponsor, Legal/Compliance, Security, Safety Officer | **No** on regulatory/insurance/DPDP/OTA |

---

## 7. Definition of Done v2.0 (Applied to Every Sprint)

1. Code passes Ruff, MyPy `--strict`, ESLint, Vitest, and unit/integration tests in CI with **pinned lockfiles** (`uv.lock` / `package-lock.json`).
2. Zero cross-layer leakage enforced by automated import-boundary check (safety packages stay pure & isolated from ML/LLM/Web).
3. Any contract change bumps semver in `drone-contracts`, regenerates TypeScript types, and passes backward-compatibility CI gate.
4. Safety-critical modules (`arbiter`, `guardrails`, `failsafe-monitor`, `obstacle-avoid`, `dynamic-config-loader`) maintain **≥90% branch test coverage**.
5. Sprint demo runs cleanly from a single documented command in Profile A (WSL2 Ubuntu 24.04 with local TLS).
6. **Zero Hard-Coding Audit (AST-Enforced):** Automated CI AST check + review confirm zero hard-coded flight limits, URLs, model names, geofences, export rules, LUTs, or skill lists in source code.
7. **Coordinate-Frame & Timestamp Check:** Every spatial/velocity/altitude value explicitly carries `CoordinateFrame` / `AltitudeDatum`; every timeout/TTL uses `monotonic_ns`, every audit/sync field uses `utc_wall_ns`.
8. **Security & AuthN Check:** New external endpoints enforce TLS, AuthN/RBAC, rate limits, input caps, and zero secrets in code/logs.
9. **Privacy & PII Check:** Outbound LLM calls pass `PIIScrubber`; raw media/audio/embeddings respect consent flags and retention TTLs.
10. **Observability & Audit Check:** Structured JSON logs + OpenTelemetry spans carry `correlation_id`; state/safety/AI decisions emit `AuditRecord`.
11. **Supply Chain Check:** Container build produces SBOM and passes `Trivy` CVE gate (0 unwaived HIGH/CRITICAL).
12. **Config Integrity Check:** Signed config bundles verify Ed25519 signature, anti-rollback version, and tightest-wins merge precedence.

---

## Appendix A — Quick-Reference Log of Fixed v1.2 Technical Bugs

| Area | v1.2 Bug / Ambiguity | v2.0 Resolution |
|---|---|---|
| Vertical Velocity Sign | `send_velocity_ned` paired with `vz < -6.0 m/s` rapid-descent trigger (inverted!) | Explicit `CoordinateFrame` + single `transforms.py`; NED descent trigger is `vz_ned > +max_descent_rate_mps` (`S3-T3`) |
| Timestamp Clock Mixing | *"monotonic UTC ns timestamps"* (impossible to satisfy simultaneously) | Dual fields: `monotonic_ns` (loops/TTLs) + `utc_wall_ns` + `clock_uncertainty_ms` (`S1-T2`) |
| Altitude Reference | Bare `alt_m` applied to sloped terrain (`beach.sdf`, hills) | Explicit `AltitudeDatum` (`AMSL`/`AGL`/`REL_HOME`) + rangefinder/DEM AGL safety floor (`S5-T2`) |
| Battery Thresholds | `25%` pre-plan reject vs `20%` in-flight RTH vs `35%→18%` sag | Single shared dynamic Wh energy-feasibility model (`energy_model.py`) + cell-voltage floor (`S3-T3`, `S5-T2`) |
| State Machine Gaps | `BOOT`, `ESTOP` transitions & `OBSTACLE_AVOID` priority missing | Full 10-state machine (extended to **11 states w/ `VIO_LOCAL_NAV` in v2.1**) + 6-tier priority table (`S4-T1`) |
| Emergency Action Confusion | `ESTOP` motor-cut conflated with safe stop | 1-tap `HOLD/LAND/RTH` separated from guarded 2-step `MOTOR-CUT E-STOP` (`S8-T3`) |
| RTH Safety Bypass | `S5-T3` let `RTH` bypass all clamping (can fly through NFZs) | NFZ-/obstacle-aware RTH path planner; only `ESTOP` bypasses kinematics (`S5-T3`) |
| Mobile Browser Block | `http://<LAN_IP>:5173` kills PWA SW, mic, Web Speech, WebRTC | Local `mkcert` + Caddy TLS 1.3 (`https://<LAN_IP>:8443`) + Whisper STT fallback (§3.5, `S8-T1`, `S8-T5`) |
| Blind Manual Flight | WebRTC preview listed in matrix, zero Sprint 8 tasks | Dedicated `S8-T2` WebRTC + `coturn` STUN/TURN + snapshot fallback |
| Edge Hardware Codec | Assumed `h264_nvenc` on Jetson Orin Nano / RPi 5 (no NVENC!) | Target Orin NX/AGX or Cloud GPU offload; explicit `EncoderAdapter` fallback (`S0-T2`, `S10-T2`) |
| Planar Geofence Math | Shapely directly on WGS84 `(lat, lon)` degrees | `pyproj` local ENU/UTM projection + 3D altitude-layered NFZ prisms (`S5-T1`) |
| Wind vs Follow Cap | `8–12 m/s` gust test vs `6 m/s` hard follow cap | Ground-speed follow cap decoupled from wind-holding airspeed/return margin (`S4-T2`) |
| Horizon Stabilization | Used airframe `roll/pitch` on damped gimbal rig | Camera `imu_track` quaternion primary; airframe fallback only if `mount="RIGID"` (`S13-T3`) |
| Recording Durability | Single `raw_360.mp4` corrupts entirely on crash/eject | Segmented fragmented fMP4/MKV + WAL fsync recovery (`S11-T1`) |
| Closed-Loop Vision | Sprint 12 tracker stayed offline on recorded bundles | `LiveVisionPoseProvider` replaces `/sim/subject_gt` in live `AUTO_FOLLOW` (`S12-T3`) |
| Untyped Skill Params | `FlightSkillCall.params: dict[str, Any]` | Concrete Pydantic param model union registered per `skill_id` (`S1-T3`, `S6-T1`) |
| Directory Drift | `mobile_client/ui` vs `manual_pad`/`agent_chat`/`telemetry_hud` | Unified `apps/operator-pwa` + `services/gateway` + `services/cloud-api` (§3.4) |
| Certification Rigor | *"0 preventable crashes in 20 runs"* (weak stats, subjective) | Mandatory STPA edge matrix + `N ≥ 100` Monte Carlo + objective contact/NFZ rules (`S15-T2`) |

---

## Appendix B — `v2.0 → v2.1` Problem-Statement Alignment Closure Log (All 9 Pillars)

| # | Problem-Statement Pillar | v2.0 | v2.1 | Key Additions (`BR-27`–`BR-32`) |
|---|---|---|---|---|
| 1 | Solo travelers, athletes & creators hands-free | 65% | **100%\*** | Dual Mode A (Solo Rec Nano/Micro) vs Mode B (Supervised DaaS); earbud wake-word, wrist BLE/UWB/GPS beacon w/ Land/RTH button, `10–15 m/s` sport profile, `IP54+`, quick auto-launch/land, 10 s smart pre-flight (`S0-T2`, `S2-T2`, `S8-T4/T5`) |
| 2 | Dynamic person following | 90% | **100%** | Restored `BeaconPoseProvider` fusion + `ActionEvent` pose/motion-peak detector (`S12-T3`, `S12-T4`) |
| 3 | Autonomous adaptive agentic AI | 82% | **100%** | Closed-loop lighting/framing/obstacle replanning, declarative `FlightPlan.triggers`, 1-turn clarification, erasable `CreatorStyleProfile` (`S1-T3`, `S7-T4`) |
| 4 | Zero-hard-coding & modular usability | 92% | **100%** | Non-dev `apps/policy-studio/` UI (diff, sim dry-run, KMS Ed25519 signing, rollback) + CI AST literal audit (`S8-T6`, DoD #6) |
| 5 | Deterministic anti-crash & dynamic env | 90% | **100%** | GPS-denied `VIO_LOCAL_NAV` optical-flow breadcrumb backtrack (11th state) + crowd/heritage acoustic politeness (`S4-T1`, `S9-T2/T3`) |
| 6 | Continuous raw 360° backpackable rig | 90% | **100%** | Profile B1 (backpackable cloud-offload Tier 1) vs Profile B2 (pro Orin NX/AGX Tier 2) (`§0`, `S0-T2`) |
| 7 | Trendy ready-to-post 9:16 reels | 78% | **100%** | Restored `horizon_flip` (6 presets) + YAML LUTs, optical-flow slow-mo/speed-ramps, transitions, auto-captions/hook titles, AI cover picker, native share-sheet / OAuth draft publish (`S13-T4`, `S14-T1`) |
| 8 | Digital-twin simulation validation | 96% | **100%** | `forest_canopy`, `sprint_bike_15mps`, beacon dropout, `backlit_golden_hour` scenarios + staffing-adjusted sprint velocity table (`§1.5`, `S2-T2/T3/T4`, `S15-T1`) |
| 9 | Plug-and-play enterprise reuse | 90% | **100%** | `ArduPilotAdapter` / `DjiSdkAdapter` + shared conformance suite (`S3-T4`) + feature-flagged 4D `AirspaceSlotReservation` / `FleetAssignment` contracts (`S1-T2`, `S6-T3`, `S14-T2`) |

*\*Note: Real-world legal constraints (commercial RPL, spotter, and physical RF TX requirements for heavier Small/commercial aircraft) remain enforced in Mode B; Mode A captures hands-free recreational Nano/Micro operation where permitted by India Drone Rules 2021.*
