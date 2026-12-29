# drone-reel-me — High-Level Design (HLD)

**Document Version:** v2.1 (Enterprise Production & Problem-Statement Complete Architecture)  
**Supersedes:** Combined HLD & BRD v2.0 / v1.2 (split into standalone HLD & BRD)  
**Date:** December 22, 2026  
**Companion Specifications:**
- Business Requirements Document (BRD): `docs/drone_reel_me_brd.md` (v2.1, `BR-01`–`BR-32`)
- Low-Level Design & Execution Plan (LLD): `docs/drone_reel_me_15_sprints_lld_plan.md` (v2.1)  
**Project Repository:** `drone-reel-me` (`apps/`, `packages/`, `services/`, `sim/`, `infra/`, `docs/`, `tests/`)  
**Target Deployment & Hardware Tier Profiles:**
- **Profile A (Dev / Digital Twin):** Windows 11 + WSL2 Ubuntu 24.04 + Docker + 32 GB RAM + RTX 4070 Laptop GPU (8 GB VRAM, CUDA 12.4, `h264_nvenc`)
- **Profile B1 (Tier 1 — Backpackable Solo / Athlete Rig):** Streamlined **Nano (`≤250 g`) / Micro (`≤2 kg` non-commercial)** airframe, `IP54+` weather-resistant, lightweight dual-fisheye/360° module, optional wearable BLE/UWB/GPS beacon; offloads heavy stitching/blur/reframe to **Profile C Cloud GPU / Phone**
- **Profile B2 (Tier 2 — Pro / Supervised DaaS Edge Rig):** **Small (`>2 kg`)** platform with **NVIDIA Jetson Orin NX / AGX** (ARM64, hardware NVENC/NVDEC) + solid-state LiDAR + Insta360 X3/X4 — *Jetson Orin Nano and Raspberry Pi 5 lack hardware NVENC; see §8*
- **Profile C (Enterprise Cloud Control Plane & Render Farm):** Kubernetes/containers + GPU worker pool + PostgreSQL/PostGIS + S3-compatible object storage + CDN

---

## 0. Version History (`v1.2` → `v2.0` → `v2.1`)

| Version | Key Architectural Changes |
|---|---|
| **v1.2** | Initial virtual-first architecture, PX4/Gazebo/ROS 2 stack, 14-package layout, 6-phase gates. |
| **v2.0** | Isolated 50 Hz Safety Kernel process, Ed25519 `dynamic-config-loader`, 6-tier priority, `CoordinateFrame`/`AltitudeDatum`/dual timestamps, `pyproj` metric 3D geofencing, unified dynamic Wh `energy_model.py`, TLS 1.3 + OIDC/JWT + Pilot Mutex + WebRTC/`coturn` + MAVLink2 signing, `privacy-compliance` DPDP pipeline, crash-safe fMP4/WAL bundles, live closed-loop `LiveVisionPoseProvider`, Postgres/PostGIS + S3 + GPU queue, OpenTelemetry + hash-chained black box, HIL + 4-stage field protocol, signed A/B OTA. |
| **v2.1** | Split HLD from BRD; added **Profile B1 vs B2** hardware tiers, **`VIO_LOCAL_NAV` 11th state** + breadcrumb backtrack, **`BeaconPoseProvider` + `ActionEvent`**, **closed-loop aesthetic replanning + `FlightPlan.triggers` + `CreatorStyleProfile`**, **`apps/policy-studio/`**, **6 presets (restored `horizon_flip`) + polish engine + share-sheet/OAuth publish**, **`ArduPilotAdapter`/`DjiSdkAdapter` conformance suite**, and feature-flagged **4D multi-drone fleet contracts**. |

---

## 1. Core Architectural Design Principles

1. **Safety Over Creativity:** Keeping the drone airborne, compliant, and clear of people/obstacles always supersedes framing perfection or user prompt execution.
2. **Defense-in-Depth Autonomy (`BR-16`, `BR-18`):** Agentic AI plans maneuvers dynamically, bounded by a **deterministic, Ed25519-signed, read-only policy layer** (`dynamic-config-loader`) enforcing **6-layer tightest-wins precedence** — zero hard-coded magic numbers in source code.
3. **Human & Hardware Supremacy (`BR-07`, `BR-24`):** Physical **RF RC override / hardware kill switch** sits outside companion software (`<50 ms`); authenticated manual touch preempts AI (`<20 ms` internal / `<150 ms` E2E); **1-tap `HOLD/LAND/RTH`** is strictly separated from **2-step guarded `MOTOR-CUT E-STOP`**.
4. **Crash-Safe, Decoupled Video Pipeline (`BR-02`, `BR-04`):** Sim and hardware emit identical **segmented fMP4/MKV + WAL** Mission Bundles with `telemetry.jsonl`, `imu_track`, `ActionEvent` bookmarks, calibration, and privacy flags (`<30 ms` max sync skew).
5. **Plug-and-Play Reusability (`BR-32`):** 16 pure transport-agnostic packages with strict CI import boundaries, versioned Pydantic v2 contracts auto-generating TypeScript/Zod types, multi-vendor `DroneAdapter` conformance tests, and feature-flagged enterprise/fleet extensions.
6. **Zero-Trust Security, Privacy & Compliance by Design (`BR-19`–`BR-21`):** TLS 1.3/WSS, OIDC/JWT + RBAC, single-pilot lease mutex, MAVLink2 signing, KMS/TPM root-of-trust, `PIIScrubber`, DPDP bystander blur/erasure, copyright-safe audio, and live DigitalSky/TFR/police-ban airspace gating.
7. **Real-Time Isolation & Black-Box Auditability (`BR-23`–`BR-24`):** 50 Hz Safety Kernel runs in an isolated OS process free of ML/LLM/Web runtimes; OpenTelemetry + SHA-256 hash-chained black-box ledger link every command to policy hash & telemetry.

---

## 2. High-Level System Architecture (HLD v2.1)

```mermaid
flowchart TB
    subgraph Client["Operator Smartphone & Admin (HTTPS PWA — Profile A/B/C)"]
        UI["Operator PWA: Sticks, Tap-Select, Wake Lock, 10s Smart Pre-Flight, Earbud Voice, Review/Publish"]
        PS["Policy Studio UI: Visual Authoring, Precedence Diff, Sim Dry-Run, KMS Sign"]
        EM["1-Tap HOLD/LAND/RTH vs. 2-Step MOTOR-CUT E-STOP"]
        VID["WebRTC Live Preview (<200 ms LAN) + HUD"]
    end

    subgraph Cloud["Enterprise Cloud Control Plane (Profile C)"]
        CAPI["Cloud API: Multi-Tenant AuthN/RBAC, Billing, Style Memory, Fleet 4D Slots, Admin, Erasure"]
        DB["PostgreSQL + PostGIS + Hash-Chained Black-Box Ledger"]
        OBJ["S3 Object Storage + CDN (Multipart Resumable, KMS SSE)"]
        AIR["Live Airspace Feed (DigitalSky / TFR / Police Bans)"]
        RW["GPU Render Workers (Queue + DLQ): Stitch, DPDP Blur, Beat Director, Reframe, Polish"]
        OBS["OpenTelemetry + Prometheus / Grafana + Alerts"]
    end

    subgraph Edge["Companion / Gateway (Non-RT Isolated Domain)"]
        GW["Gateway Service: TLS 1.3 (Caddy), OIDC/JWT, Pilot Mutex, WebRTC/TURN, Whisper STT"]
        AG["Adaptive Agentic AI Director + PIIScrubber + Triggers + Style Memory"]
        GV["Deterministic Guardrail Validator (pyproj 3D NFZ + Energy Model)"]
        CFG["DynamicConfigLoader (Ed25519 Signed, Tightest-Wins, Read-Only to LLM)"]
        AV["Autonomy & Vision: Hybrid VFH/VO, VIO Nav, Scene/Acoustic Classifier, Vision+Beacon+ActionEvent, Skills"]
        REC["Crash-Safe Recorder: Segmented fMP4/MKV + WAL + IMU + Telemetry"]
    end

    subgraph Safety["Safety-Critical Isolated Domain (Dedicated 50 Hz Process / Core)"]
        ARB["ControlArbiter (6-Tier Priority + 11-State Machine incl. VIO_LOCAL_NAV + ManualClamper + FailsafeMonitor)"]
        FC["PX4 Autopilot (SITL / Pixhawk) + Independent COM_OF_LOSS_T"]
        RC["Physical RF RC TX / ELRS Kill Switch (Mode B/Field) + Wrist Beacon SOS"]
    end

    subgraph World["Simulation / Physical World"]
        SIM["Gazebo Harmonic + DEM/Canopy/Backlit/Sport + Noise/Wind/Bystanders (or Real World)"]
        CAM["360° Camera Rig (Locked 6-Face Cubemap or Dual-Fisheye + IMU)"]
    end

    UI <-->|"TLS 1.3 WSS (/v1/, seq/nonce)"| GW
    PS <-->|"HTTPS / KMS Sign"| CAPI
    EM -->|"Priority Action"| GW
    GW <-->|"WebRTC + coturn STUN/TURN"| VID
    GW -->|"Scrubbed Prompt"| AG
    AG -->|"Typed FlightPlan + Triggers"| GV
    CFG -.->|"Read-Only Effective Policy"| AG
    CFG -->|"Signed Policy Snapshot"| GV
    CFG -->|"Signed Policy Snapshot"| ARB
    AIR -->|"Signed TTL Cache"| GV
    AIR --> CAPI
    GW -->|"Manual / Controls (IPC)"| ARB
    GV -->|"Approved Skills"| AV
    AV -->|"Velocity + Brake + VIO Vectors (IPC)"| ARB
    ARB <-->|"MAVLink2 Signed / XRCE-DDS"| FC
    RC ==>|"PWM/CRSF Direct (<50 ms)"| FC
    FC --> SIM
    SIM --> CAM
    CAM --> AV
    CAM --> REC
    REC -->|"Resumable Multipart"| OBJ
    GW <-->|"Sync / Telemetry / Audit"| CAPI
    CAPI <--> DB
    CAPI --> RW
    OBJ <--> RW
    RW -->|"Polished Blurred 9:16 Reels"| UI
    GW -.-> OBS
    ARB -.->|"Non-blocking Audit"| OBS
    CAPI -.-> OBS
```

### Layered Dynamic Policy Precedence (`BR-18`)

```text
Layer 1 (Immutable Root)  : Hardware / Firmware / TPM-Sealed Physics Limits
Layer 2 (Statutory)       : Live Airspace Feed (DigitalSky G/Y/R, TFRs, Police Bans, NPNT, VLOS, Crowd Ban)
Layer 3 (Dynamic Sensing) : Scene, Weather & Acoustic Classifier (tighten-only; UNKNOWN → conservative)
Layer 4 (Tenant / Drone)  : Signed Org / Drone-Profile YAML (alt/speed/RTH/privacy blur/retention TTL)
Layer 5 (Mission / User)  : Operator Preferences & CreatorStyleProfile (bounded by Layers 1–4)
Layer 6 (Untrusted LLM)   : Agentic AI Flight Director (READ-ONLY view of Layers 1–5; ZERO write access)
```

---

## 3. Component Specifications

### 3.1 Operator PWA (`apps/operator-pwa/`) & Policy Studio (`apps/policy-studio/`)
* **Secure Context Mandatory:** Served strictly over **HTTPS/WSS** (local `mkcert` + Caddy TLS 1.3 in dev; managed TLS in prod) — required for Service Worker, microphone, Web Speech API, and WebRTC.
* **Manual Pad (`src/manual_pad/`):** Mode-2 touch joysticks, deadzone config, instant pilot-lease takeover, `touchcancel`/`pointercancel`/`visibilitychange`/`blur` zero-throttle safety, **Screen Wake Lock API**, haptic + audio + color-blind-safe alerts, phone battery/thermal banner.
* **Emergency Separation:** **1-tap `HOLD / LAND / RTH`** vs **guarded 2-step hold-to-confirm `MOTOR-CUT E-STOP`** + live **Physical RF RC / Beacon Override link badge**.
* **Live Preview & Subject Selection (`src/video/`):** WebRTC adaptive preview (`<200 ms` LAN), JPEG snapshot fallback, **tap-to-select subject bbox**, **BLE/UWB/GPS beacon pairing**, and **crowd-ambiguity confirmation dialog**.
* **Pre-Flight Gate (`src/preflight_gate/`):** Server-enforced Go/No-Go checklist with **10-second smart auto-check summary** (green / fix-1-item, zero bypassed backend checks) + live mid-flight plan controls (`Pause / Skip / Retry / Stop Recording / Salvage Clip`).
* **Agent Chat, Hands-Free Voice & HUD (`src/agent_chat/`, `src/telemetry_hud/`):** **Bluetooth earbud wake-word voice**, Web Speech API with **automatic server-side Whisper fallback** (iOS Safari / offline), 1-turn clarifying Q&A, step/trigger progress, `CLAMP`/`REJECT` toasts, full HUD (`% + Wh + cell ΔV`, `AGL + AMSL`, `VIO`, wind, RC/beacon RSSI, Remote ID, subject distance, truncated `policy_hash`).
* **Post-Flight Review & Direct Publish (`src/review_export/`):** Draft preview, re-trim, alternate preset regeneration (6 presets incl. `horizon_flip`), LUT/caption/cover-frame editor, DPDP blur check, **native mobile share-sheet / explicit OAuth draft publish**.
* **Policy Studio UI (`apps/policy-studio/`):** Visual config authoring, schema check, tightest-wins precedence diff viewer, sim dry-run preview, KMS/HSM Ed25519 signing, version history & rollback (`BR-31`).

### 3.2 Secure Gateway & WebRTC (`services/gateway/`)
* FastAPI + Uvicorn behind Caddy TLS 1.3 with `/v1/` versioning, OIDC/JWT AuthN, RBAC (`PILOT`, `VIEWER`, `SAFETY_SUPERVISOR`, `ADMIN`), **single-pilot exclusive control mutex** (with audited supervisor force-takeover), rate limits, replay nonce/seq rejection.
* Endpoints: `WSS /v1/ws/control` (`20 Hz`), `WSS /v1/ws/telemetry` (`10 Hz`), `WSS /v1/ws/signaling` (WebRTC SDP/ICE + `coturn` STUN/TURN), `POST /v1/agent/prompt`, `POST /v1/stt/transcribe`, `POST /v1/preflight/submit`, `POST /v1/subject/select`.

### 3.3 Agentic AI Planner, Guardrails & Config Loader
* **`dynamic-config-loader`:** Ed25519 signature verification (TPM/KMS pubkey root), anti-rollback version check, atomic lock-free snapshot swap, 6-layer tightest-wins merge producing canonical `effective_policy_hash`.
* **`agentic-flight-director`:** Pluggable LLM (local Ollama/vLLM offline fallback \| cloud Gemini/OpenAI), `PIIScrubber`, closed-loop aesthetic replanning, declarative `triggers`, 1-turn clarification, erasable `CreatorStyleProfile`, token/rate/circuit-breaker budgets, hash-chained `AuditRecord`.
* **`drone-safety-guardrails`:** `pyproj` metric ENU/UTM 3D geofence & NFZs, DigitalSky/TFR/police-ban cache adapter, AGL DEM+rangefinder floor, wind/mass-adjusted braking distance, shared `energy_model.py`, NFZ-aware RTH path planner, acoustic politeness stand-off.
* **Canonical `mission_042` Contract Example (`schema_version: 1.1.0`):**

```json
{
  "schema_version": "1.1.0",
  "plan_id": "mission_042",
  "idempotency_key": "8f3c1b9e-2d1a-4c77-a201-5b9e0d3f7a11",
  "mode": "AGENT_CHOREOGRAPHY",
  "operating_mode": "SOLO_REC_HANDS_FREE",
  "style_profile_id": "sty_cinematic_warm",
  "policy_hash": "sha256:9f2c4e1a...b73d",
  "config_version": 42,
  "created_utc_ns": 1797937200000000000,
  "context": {
    "tenant_id": "tnt_creator_01",
    "org_id": "org_default",
    "user_id": "usr_pilot_07",
    "pilot_rpl_id": null,
    "drone_id": "drn_micro_01",
    "uin": "UA00XXXXXXX",
    "session_id": "ses_901",
    "mission_id": "msn_042",
    "command_id": "cmd_104",
    "correlation_id": "cor_7e41"
  },
  "steps": [
    {
      "step_id": "step_1",
      "skill_id": "follow_behind",
      "skill_version": "1.0.0",
      "params": { "distance_m": 4.0, "altitude_agl_m": 2.2 },
      "duration_s": 8.0,
      "max_speed_mps": 4.5,
      "status": "PENDING"
    },
    {
      "step_id": "step_2",
      "skill_id": "orbit_subject",
      "skill_version": "1.0.0",
      "params": { "direction": "right", "angle_deg": 180.0, "radius_m": 5.0 },
      "duration_s": 10.0,
      "max_speed_mps": 4.0,
      "trigger": { "when_event": "SUMMIT_STOP", "min_confidence": 0.75 },
      "status": "PENDING"
    },
    {
      "step_id": "step_3",
      "skill_id": "climb_reveal",
      "skill_version": "1.0.0",
      "params": { "target_altitude_agl_m": 12.0, "pullback_m": 10.0 },
      "duration_s": 6.0,
      "max_speed_mps": 5.0,
      "status": "PENDING"
    }
  ],
  "reel_hint": "sync_climb_with_audio_drop",
  "fallback": "hover_and_follow"
}
```

### 3.4 Isolated Control Arbitrator, FC Bridge & Autonomy
* **`drone-control-arbiter`:** Dedicated OS process (CPU affinity, zero ML/LLM/Web imports, GC pause control during flight, IPC watchdog, Rust/C++ migration interface, **6-tier priority + 11-state machine incl. `VIO_LOCAL_NAV`**).
* **`drone-fc-bridge`:** `DroneAdapter` ABC + central `transforms.py` (single source of truth for NED↔ENU/FRD) + `MavsdkDroneAdapter` (**MAVLink2 signing**, `COM_OF_LOSS_T`) + **`ArduPilotAdapter` & `DjiSdkAdapter` stubs passing the shared conformance suite**.
* **`drone-failsafe-monitor`:** Frame-safe NED descent (`vz_ned > +max_descent_rate_mps`), shared `energy_model.py`, cell-voltage/SoH/temp/wind/EKF/VIO/GPS/compass/acoustic/storage/thermal watchdogs.
* **`drone-obstacle-avoid`:** Hybrid **3D VFH + Velocity Obstacles + local escape replanner** fusing LiDAR + ToF/stereo/radar for thin wires/glass, **plus stereo VIO + optical-flow + AGL breadcrumb return**.
* **`vision-subject-tracker`:** Wrap-around ±180° ByteTrack, ephemeral session-scoped Re-ID, crowd-ambiguity pause, **`LiveVisionPoseProvider` + wearable `BeaconPoseProvider` fusion**, and **`ActionEvent` pose/motion-peak detector**.

### 3.5 Virtualization, Digital-Twin & HIL Stack (`sim/`)

| Layer | Technology | Rationale & v2.1 Spec |
|---|---|---|
| Flight Firmware | PX4 Autopilot v1.15+ (SITL / HIL) | Identical firmware on SITL, HIL Pixhawk, and production drone |
| 3D Physics & Actors | Gazebo Harmonic (pinned digest) | DEM slopes, `forest_canopy`, `sprint_bike_15mps`, thin wires, `backlit_golden_hour`, beacon/noise/sag plugins |
| Middleware & IPC | ROS 2 Jazzy + `ros_gz_bridge` | Explicit topic/shared-memory IPC map with measured p99 latency budgets |
| Local TLS / WebRTC | Caddy TLS 1.3 + `coturn` STUN/TURN | Unblocks real-phone PWA SW, mic, Web Speech, WebRTC over local Wi-Fi |
| Flight API | MAVSDK-Python (MAVLink2 Signing) | Frame-tagged async interface swapping SITL ↔ Pixhawk / ArduPilot / DJI |
| Virtual 360° Rig | Locked 6-face cubemap (90° FOV) | AE/AWB/ISO locked + compositor + seam blend + `EncoderAdapter` (`nvenc` / CPU / cloud) |
| Reel / Privacy Engine | PyTorch (CUDA 12.4), YOLO, ByteTrack, Librosa, FFmpeg | GPU tracking, licensed/BYO beat sync, DPDP blur, polish engine, IMU-leveled 9:16 export |
| Containerization | Docker Compose (pinned digests) | Reproducible; zero `:latest` tags; resource/VRAM limits enforced |

### 3.6 Media, Privacy & Enterprise Cloud Control Plane
* **Stitcher & Reframer:** `video-360-stitcher` (`c6x1` compositor + feather blend + `EncoderAdapter` + `Insta360MediaSdkAdapter` / `OpenDualFisheyeAdapter`); `ai-reframe-engine` (camera-IMU horizon leveling, `BT.709`, cubic easing, **6 signature presets incl. `horizon_flip`**, YAML **LUTs, optical-flow slow-mo/speed-ramps, transitions, auto-captions/hook titles, AI cover picker**, 3-platform matrix, `-14 LUFS`, C2PA, native share-sheet / OAuth draft publish).
* **Privacy & Audio:** `privacy-compliance` (`≥98%` bystander face/plate blur, no-capture masking, default audio strip, consent ledger, cascading erasure); `media-beat-director` (`LICENSED_CATALOG` / `BYO_CUE_HANDOFF`, `ActionEvent` sync, typed non-overlapping `cut_plan.json`).
* **Cloud Control Plane (`services/cloud-api/`, `services/render-worker/`):** Multi-tenant PostgreSQL + PostGIS (incl. `creator_style_profiles`, flagged `fleet_assignments` + `airspace_slot_reservations`), Alembic migrations, PITR backups (`RPO ≤15 min / RTO ≤60 min`), S3 + CDN (KMS SSE, multipart resumable, retention TTL), Redis/SQS GPU workers (idempotency keys, DLQ, KEDA autoscaling, cost telemetry, auto-refund hooks), OpenTelemetry + Prometheus/Grafana + SHA-256 hash-chained black-box ledger.

---

## 4. Complete Control State Machine (11 States)

```mermaid
stateDiagram-v2
    [*] --> BOOT
    BOOT --> IDLE: Self-Test + Signed Config + FC Link OK
    BOOT --> BOOT: Fail-Closed (Block Arming)

    IDLE --> AUTO_FOLLOW: Pre-Flight Passed + Subject/Beacon Lock + Launch
    IDLE --> MANUAL: Pre-Flight Passed + Manual Launch

    AUTO_FOLLOW --> AGENT_CHOREOGRAPHY: Guardrail-Approved FlightPlan / Trigger
    AGENT_CHOREOGRAPHY --> AUTO_FOLLOW: Plan Complete / Skip
    AUTO_FOLLOW --> OBSTACLE_AVOID: Hazard < Clearance
    AGENT_CHOREOGRAPHY --> OBSTACLE_AVOID: Hazard < Clearance
    OBSTACLE_AVOID --> AUTO_FOLLOW: Path Clear (> Hysteresis)
    OBSTACLE_AVOID --> HOVER: Blocked / Escape Timeout

    AUTO_FOLLOW --> VIO_LOCAL_NAV: GPS Degraded & VIO/OptFlow Healthy
    AGENT_CHOREOGRAPHY --> VIO_LOCAL_NAV: GPS Degraded & VIO/OptFlow Healthy
    HOVER --> VIO_LOCAL_NAV: GPS Lost & VIO Healthy (Breadcrumb Return)
    VIO_LOCAL_NAV --> AUTO_FOLLOW: GPS Restored (> Hysteresis)
    VIO_LOCAL_NAV --> EMERGENCY_LAND: VIO Confidence Lost

    AUTO_FOLLOW --> MANUAL: Authenticated Stick / Takeover (<150 ms)
    AGENT_CHOREOGRAPHY --> MANUAL: Authenticated Stick / Takeover (<150 ms)
    OBSTACLE_AVOID --> MANUAL: Pilot Override (Braked + Warned)
    VIO_LOCAL_NAV --> MANUAL: Pilot Override (VIO Hold Assist)
    MANUAL --> AUTO_FOLLOW: Resume Auto

    AUTO_FOLLOW --> HOVER: Link Loss / Occlusion / Crowd Ambiguity / Vision Drop
    AGENT_CHOREOGRAPHY --> HOVER: Link Loss / LLM Timeout
    MANUAL --> HOVER: Heartbeat Timeout (Config, e.g. 1.5s)
    HOVER --> RTH: Wait Timeout / Low Dynamic Energy (NFZ-Aware Path)
    HOVER --> EMERGENCY_LAND: No GPS & No VIO / Critical Degradation

    RTH --> EMERGENCY_LAND: Cell Voltage Floor / Landing Fault
    AUTO_FOLLOW --> EMERGENCY_LAND: 1-Tap Land / Beacon SOS / Severe Fault
    MANUAL --> EMERGENCY_LAND: 1-Tap Land / Severe Fault
    EMERGENCY_LAND --> IDLE: Touchdown & Disarmed

    state "ESTOP (Motor-Cut Latch)" as ESTOP
    AUTO_FOLLOW --> ESTOP: Dual-Confirmed Kill / HW RC Cut
    AGENT_CHOREOGRAPHY --> ESTOP: Dual-Confirmed Kill / HW RC Cut
    MANUAL --> ESTOP: Dual-Confirmed Kill / HW RC Cut
    HOVER --> ESTOP: Dual-Confirmed Kill / HW RC Cut
    RTH --> ESTOP: Dual-Confirmed Kill / HW RC Cut
    VIO_LOCAL_NAV --> ESTOP: Dual-Confirmed Kill / HW RC Cut
    ESTOP --> BOOT: Ground-Safe Inspection + Manual Reset + Re-Run Pre-Flight
```

*(Note: Physical **`HARDWARE_RC`** override operates at Priority 0 outside software and seizes control or cuts motors from any airborne state within `<50 ms`.)*

---

## 5. Authoritative Monorepo Blueprint

```text
drone-reel-me/
├── packages/                       # Pure domain SDKs (zero ML/Web imports in safety packages)
│   ├── drone-contracts/            # Pydantic v2 frozen schemas + JSON Schema + TS/Zod codegen
│   ├── dynamic-config-loader/      # Ed25519 signed config loader, anti-rollback & precedence
│   ├── drone-fc-bridge/            # DroneAdapter ABC, transforms.py, MAVSDK/ArduPilot/DJI + conformance
│   ├── drone-failsafe-monitor/     # NED-safe watchdogs & shared dynamic energy_model.py
│   ├── drone-control-arbiter/      # Isolated 50 Hz 6-tier priority & 11-state machine (incl. VIO_LOCAL_NAV)
│   ├── drone-safety-guardrails/    # pyproj 3D geofence, DigitalSky/TFR, braking & NFZ-aware RTH
│   ├── flight-skill-library/       # Typed BaseSkill, allowlisted registry, 6 MVP + flagged enterprise/fleet
│   ├── agentic-flight-director/    # Pluggable LLM, triggers, aesthetic replan, style memory & PIIScrubber
│   ├── drone-obstacle-avoid/       # Hybrid VFH/VO + VIO breadcrumb backtrack (LiDAR/ToF/stereo/optflow)
│   ├── scene-env-classifier/       # Scene/weather/acoustic hazard tagger (tighten-only overrides)
│   ├── video-360-stitcher/         # Locked 6-face compositor, dual-fisheye adapter, EncoderAdapter
│   ├── mission-bundle-sdk/         # Crash-safe fMP4/WAL recorder, sync check, resumable S3 upload
│   ├── vision-subject-tracker/     # ±180° ByteTrack, BeaconPoseProvider, ActionEvent & LiveVisionPoseProvider
│   ├── media-beat-director/        # Licensed/BYO beat cues, ActionEvent sync & typed cut_plan.json
│   ├── privacy-compliance/         # DPDP face/plate blur, consent ledger & cascading erasure
│   └── ai-reframe-engine/          # IMU-leveled reframer, 6 presets, LUT/ramp/caption/cover/publish
├── apps/
│   ├── drone_reel_me/              # Thin mission orchestrator wiring packages via config/DI
│   ├── operator-pwa/               # React 18/19 + TS + Vite HTTPS PWA
│   └── policy-studio/              # Non-dev visual config authoring, diff, sim dry-run & KMS signing UI
├── services/
│   ├── gateway/                    # TLS 1.3 FastAPI WSS/REST, AuthN/RBAC, Pilot Mutex, WebRTC, STT
│   ├── cloud-api/                  # Multi-tenant API, Postgres/PostGIS, airspace cache, fleet, billing, admin
│   └── render-worker/              # Async GPU queue consumer (stitch, blur, polish, reframe, S3/CDN)
├── sim/                            # docker-compose.yml (pinned + caddy_tls + coturn), worlds/, models/, configs/, chaos-fault-injector/
├── infra/                          # Terraform/Helm, Caddy TLS, OTel/Grafana, CI/CD, Mender/RAUC OTA
├── docs/                           # BRD, HLD, LLD, safety_case/, compliance/, hardware_handoff/
└── tests/                          # unit, integration, adversarial, load, soak, scenarios, metrics
```

---

## 6. Reusable Plug-and-Play Catalog & Shared Contracts Boundary

| Layer / Package | Single Responsibility | Enterprise Reuse |
|---|---|---|
| **`dynamic-config-loader`** | Ed25519-signed config loader, anti-rollback, tightest-wins merge | Regulated fleets, multi-jurisdiction SaaS |
| **`drone-control-arbiter`** | Isolated 50 Hz 6-tier priority & 11-state machine (`VIO_LOCAL_NAV`) | Security patrols, warehouse & delivery drones |
| **`drone-safety-guardrails`** | Metric `pyproj` 3D geofence, DigitalSky/TFR, braking, dynamic Wh, NFZ-aware RTH | Airport/heritage/powerline inspections |
| **`drone-obstacle-avoid`** | Hybrid VFH/VO + escape replanner + VIO breadcrumb backtrack | Warehouses, mining, urban/forest corridors |
| **`drone-fc-bridge`** | Signed MAVLink2/MAVSDK + ArduPilot/DJI stubs + conformance suite | Mixed PX4/ArduPilot/DJI fleets |
| **`drone-failsafe-monitor`** | NED-safe watchdogs & shared dynamic `energy_model.py` | Cargo/medical, offshore wind, BVLOS |
| **`agentic-flight-director`** | PII-scrubbed NL/voice → typed `FlightPlan`, triggers, aesthetic replan, style memory | SAR, perimeter patrols, construction walks |
| **`flight-skill-library`** | Allowlisted typed skills (6 MVP + flagged `enterprise_skills` / `enterprise_fleet`) | Precision ag, telecom inspection, swarms |
| **`vision-subject-tracker`** | ±180° ByteTrack, ephemeral Re-ID, `BeaconPoseProvider`, `ActionEvent`, `LiveVisionPoseProvider` | Security, wildlife, SAR |
| **`scene-env-classifier`** | Scene/weather/acoustic hazard tagger (tighten-only overrides) | Urban vs rural adaptation |
| **`mission-bundle-sdk`** | Crash-safe fMP4/WAL recorder, `<30 ms` sync & resumable S3 uploader | Insurance/legal evidence, photogrammetry |
| **`video-360-stitcher`** | Locked cubemap compositor, seam blend, dual-fisheye adapter, `EncoderAdapter` | Virtual tours, remote command centers |
| **`privacy-compliance`** | DPDP face/plate blur (`≥98%`), consent ledger, cascading erasure | Public-space capture, smart-city compliance |
| **`media-beat-director`** | Licensed/BYO beat cues + `ActionEvent` → typed `cut_plan.json` | Tourism, concerts, corporate events |
| **`ai-reframe-engine`** | IMU-leveled reframer, 6 presets (`horizon_flip`), LUT/slow-mo/captions/cover/publish | Sports broadcasts, creator SaaS |
| **`sim-twin-harness` / `chaos-fault-injector`** | Pinned PX4+Gazebo + flight/cloud chaos matrix + objective scorecard | CI/CD safety regression & certifications |
| **`operator-pwa` / `policy-studio` / `gateway`** | HTTPS cockpit, WebRTC, earbud voice + STT, Policy Studio, AuthN/RBAC/mutex | Ground-control & ops consoles |
| **`cloud-api` / `render-worker` / `infra`** | Multi-tenant DB/S3/queue, billing, 4D fleet contracts, OTel/black box, SBOM/OTA | Commercial multi-tenant drone SaaS |

**Shared Contracts (`packages/drone-contracts`):** Frozen Pydantic v2 (`extra="forbid"`, `schema_version`) auto-generating TS/Zod types: `CoordinateFrame`, `AltitudeDatum`, dual timestamps (`monotonic_ns`, `utc_wall_ns`), `ExecutionContext`, `CommandSource`, `HealthStatus`, `ArbiterMode` (11 states), `TelemetryFrame`, `VelocityCommand`, `SafetyEvent`, `Violation`, `SafetyProfile`, `AuditRecord`, `FleetAssignment`, `AirspaceSlotReservation`, `FlightSkillCall` (strict typed params — zero `dict[str, Any]`), `FlightPlan` (with `triggers`), `CreatorStyleProfile`, `ActionEvent`, `BeaconPose`, `GuardrailDecision`, `SubjectSelection`, `PreflightAttestation`, `MissionBundleManifest`, `CutPlan`.

---

## 7. Build Phases, Progressive Gates, Staffing & SLO Targets

| Phase | Sprints | Objective Exit / Go-No-Go Gate |
|---|---|---|
| **Phase 0: Baseline Freeze** | S0 | **Gate 0:** BRD/HLD/LLD v2.1, Mode A/B + Profile B1/B2 (`IP54+`), SDK, STPA/FMEA & DPIA signed |
| **Phase 1: Core Sim & Isolated Arbiter** | S1–S4 | **Gate 1:** 5-min follow ≤±0.8 m (p95), `0` collisions, `<20 ms`/`<150 ms` override, `<5 ms` jitter, FC conformance green |
| **Phase 2: Secure Cockpit & Adaptive AI** | S5–S8 | **Gate 2:** Real phone HTTPS/WSS + WebRTC (`<200 ms` LAN), earbud voice + iOS STT, 100% unsafe/injection blocked, Policy Studio sign verified |
| **Phase 3: Avoidance, VIO & Crash-Safe 360°** | S9–S11 | **Gate 3:** Zero alley/course/canopy collisions, VIO backtrack, `<30 ms` sync skew, `SIGKILL` recovers ≥97% segments |
| **Phase 4: Vision, Polish, Privacy & Cloud** | S12–S14 | **Gate 4:** ≥95% safe zone, `<60 s`/30 s reel, ≥98% blur, 6 presets + publish, multi-tenant/black-box/load/24 h soak green |
| **Phase 5: Chaos Sim Certification** | S15 (T1–T2) | **Gate 5:** 100% STPA matrix, **0/100+** objective failures (`force>0.1N`, NFZ, AGL, disarm, override `>150ms`), ≤2 s re-lock |
| **Phase 5B: HIL & Progressive Field** | S15 (T3) | **Gate 5B:** `<50 ms` HW kill-switch, HIL + Stage 1 Tether → Stage 2 Net Cage → Stage 3 Open Green Zone VLOS signed |
| **Phase 6: Supply Chain & Launch Pack** | S15 (T4–T5) | **Gate 6:** SBOM/Cosign/A-B OTA rollback, maintenance locks, DGCA & DPDP launch dossier, tagged `v1.0-prod-launch-ready` |

*Staffing-Adjusted Sizing:* **6–8 FTE:** 1–2 wk/sprint (~6–9 mo) · **3-FTE Seed:** 2–3 wk/sprint (~9–12 mo) · **Solo R&D:** Profile A sim Gates 0–3 (2–4 wk/sprint).  
*Key SLOs:* API `99.9%` · Arbiter `50 Hz` (`<5 ms` p99 jitter) · Override `<150 ms` E2E · LLM abort `5.0 s` · Geofence `<1 ms` p99 · Sync `<30 ms` · Render `<60 s` · DB `RPO ≤15 min / RTO ≤60 min` · `0` unwaived HIGH/CRIT CVEs · 24 h soak `<5%` drift.

---

## 8. Sim-to-Real Swap Matrix (v2.1)

| Subsystem | Virtualization / HIL Phase | Real-World Production Phase |
|---|---|---|
| **Flight Firmware & Vendors** | PX4 v1.15+ SITL → HIL Pixhawk (`ArduPilotAdapter` / `DjiSdkAdapter` stubs) | Pixhawk / Holybro Kakute frozen `.params` + `COM_OF_LOSS_T` (swappable via `DroneAdapter`) |
| **Hardware Safety Override** | Simulated priority-0 source / beacon SOS | **Mode B / Field:** Dedicated RF RC TX / ELRS / Herelink + motor-cut relay (`<50 ms`); **Mode A Solo:** Wrist beacon Land/RTH + phone |
| **Onboard Compute & Encode** | WSL2 + RTX 4070 (`h264_nvenc`) | **Profile B1:** Low-power ARM SoC (`IP54+`, cloud/phone offload) · **Profile B2:** **Jetson Orin NX / AGX** w/ NVENC *— Orin Nano & RPi 5 lack NVENC* |
| **360° Camera & Stitch** | Exposure-locked 6-face cubemap + `v360` compositor | B1: Dual-fisheye module · B2: Insta360 X4/X3 (`Insta360MediaSdkAdapter` Win/Ubuntu 22.04 or `OpenDualFisheyeAdapter`) |
| **Tracking & Beacon** | Sim GT → Live 360° vision + sim BLE/GPS beacon + `ActionEvent` | `LiveVisionPoseProvider` + **optional wearable BLE/UWB/GPS `BeaconPoseProvider`** |
| **GPS-Denied Navigation** | Simulated VIO + optical flow + AGL (`forest_canopy`) | Stereo VIO + optical flow + AGL rangefinder (`VIO_LOCAL_NAV` breadcrumb backtrack) |
| **Obstacle Sensing** | `gpu_lidar` + ToF/stereo depth | Stereo/ToF (+ solid-state LiDAR / mmWave radar on B2 for thin wires/glass) |
| **Airspace & Weather** | Signed mock DigitalSky/TFR/wind YAML | Live DigitalSky G/Y/R + TFR/NOTAM + police ban cache + weather API |
| **Mobile Link, Voice & Security** | Caddy TLS 1.3 (`mkcert`) + LAN + `coturn` | TLS 1.3/WSS + OIDC/JWT + pilot mutex + MAVLink2 signing + **BT earbud wake-word** + 4G/Wi-Fi/ELRS |
| **AI Agent & Style Memory** | Ollama / cloud LLM (`PIIScrubber` + `CreatorStyleProfile`) | Cloud LLM API (scrubbed, closed-loop replan) + offline fallback |
| **Recording & Cloud Sync** | Local segmented fMP4/WAL bundle | Crash-safe SD fMP4/WAL → multipart S3 upload (KMS SSE) |
| **Reel Polish & Publish** | Local RTX 4070 GPU worker | Profile C Cloud GPU (blur, 6 presets incl. `horizon_flip`, LUTs, slow-mo, captions, cover, share-sheet/OAuth) |
| **Observability, Policy & OTA** | Local OTel + Policy Studio UI | Grafana/Alerts, SHA-256 black-box ledger, KMS Policy Studio, signed Mender/RAUC A/B OTA |

---

## 9. Technical Field Safety, Maintenance & Supply Chain Safeguards
* **4-Stage Progressive Field Rollout:** HIL → Stage 1 Tethered Rig → Stage 2 Net-Enclosed Cage → Stage 3 Open-Field Green Zone VLOS (RF kill switch, prop guards, spotter, zero bystanders) → Stage 4 Controlled Pilot Beta.
* **Airworthiness Locks:** Admin/support console tracks prop hours, LiPo cycles/SoH, motor bearings, and lost-drone last-GPS beacons; overdue items block `arm()` via Pre-Flight Gate.
* **Supply Chain & OTA:** Pinned lockfiles, `Syft` SBOM, `Trivy` CVE gate, `Cosign` signing, KMS/Vault secrets, and dual-partition A/B OTA rollback (never airborne or armed).
