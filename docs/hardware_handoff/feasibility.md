# Dual-Tier Airframe Weight-Class, Durability (`IP54+`), Compute, Beacon & Camera SDK Feasibility Study

**Story:** `S0-T2` (`docs/hardware_handoff/feasibility.md`)  
**Status:** `In Progress` (Architecture & vendor-spec analysis complete; **physical bench weighing/thermal testing pending hardware procurement**)  
**Date:** December 22, 2026  
**Requirements:** `BR-02`, `BR-12`, `BR-21`, `BR-27` | **Related ADR:** `ADR-002`, `ADR-004`

> **Measurement Honesty Notice:** Because no physical airframe, camera, or Jetson bench unit exists in the virtual-first repository stage, all mass, power, and thermal values below are **planning estimates from public vendor envelopes / target budgets** (`[EST]`). Physical scale weighing, thrust-stand draw, and thermal chamber measurements **must replace `[EST]` entries** prior to Gate 5B hardware build.

---

## 1. Dual-Tier Mass, Power & Thermal Budget (`[EST]`)

### 1.1 Profile B1 — Tier 1 Backpackable Solo / Athlete Rig (`Mode A` Primary)

| Subsystem | Target Component Class | Est. Mass (g) | Est. Peak Power (W) | Notes / Legal Impact |
|---|---|---:|---:|---|
| Airframe + Folded Props + Dampers | Sub-250 g Nano target *or* Compact Carbon Micro | 75–420 | — | Folded backpack envelope `<220 mm` |
| Motors + ESCs (4-in-1) | Brushless micro (Nano 1103–1404 / Micro 2204) | 40–180 | 60–320 | Must support `10–15 m/s` sport profile & gust reserve |
| Flight Controller + IMU + Baro + Mag | PX4-compatible mini (e.g., Pixhawk-class micro) | 12–40 | 2.0 | Runs onboard `COM_OF_LOSS_T` |
| Companion MCU / SoC (No NVENC) | Lightweight Linux SoC / Wi-Fi+BLE telemetry module | 15–45 | 3–6 | Control/telemetry/beacon relay ONLY (NO local 4K encode!) |
| 360° / Dual-Fisheye Capture Module | Compact dual-fisheye lens module (raw HEVC to microSD) | 35–95 | 3–5 | Offloads stitch/blur/reframe to Profile C Cloud / Phone |
| Downward Optical Flow + AGL ToF + Mini Stereo VIO | Micro VIO/flow/ToF array | 12–45 | 1.5–3.0 | Enables `VIO_LOCAL_NAV` under tree canopies |
| Battery (LiPo 2S–4S HV) | 2S–4S compact smart pack | 55–450 | — | Target 18–25 min hover / 12–16 min sport |
| `IP54+` Sealing, Conformal Coat & Beacon RX | Silicone gaskets, hydrophobic vents, coated PCBs | 6–25 | 0.5 | Dust/splash/sweat resistance (rain-light, NOT submersion) |
| **Total AUW (All-Up Weight) `[EST]`** | **Nano Variant / Micro Variant** | **250 g cap / 850–1,300 g** | **70–340 W flight** | **Nano ≤250 g** (no UIN/RPL); **Micro ≤2 kg** (UIN, RPL-exempt non-commercial Green Zone) |

*Key Risk:* Fitting true `IP54+`, VIO, dual-fisheye 360°, and `15 m/s` wind-resistant propulsion under **250 g** is extremely tight and likely compromises wind margin (`8–12 m/s` gusts). **Recommendation:** Plan Profile B1 primary prototype as **non-commercial Micro (`~0.9–1.3 kg`, `≤2 kg`)** with a stretch Nano SKU study only after propulsion bench tests.

### 1.2 Profile B2 — Tier 2 Pro / Supervised Commercial DaaS Edge Rig (`Mode B` Primary)

| Subsystem | Target Component Class | Est. Mass (g) | Est. Peak Power (W) | Notes / Legal Impact |
|---|---|---:|---:|---|
| Airframe + Landing Gear + Gimbal | `x500`-class carbon quadcopter | 1,000–1,400 | — | Base matches Gazebo `x500_360cam` digital twin |
| Motors + ESCs + Props | 3508 / 920 kV class (high-torque wind reserve) | 400–520 | 350–650 | High thrust-to-weight (`≥2.2:1`) |
| Flight Controller + Dual GPS + RF TX RX | Pixhawk 6C/6X + RTK/Dual GNSS + ELRS/Herelink | 120–160 | 5 | Independent physical RF kill-switch (`<50 ms`) |
| Edge Compute **(Hardware NVENC Required)** | **NVIDIA Jetson Orin NX (8/16 GB) or AGX Orin** + carrier/heatsink | 180–300 | **15–25 W (NX) / 30–60 W (AGX)** | **HW NVENC/NVDEC included; excludes Orin Nano / RPi 5!** |
| Solid-State 3D LiDAR + Short-Range ToF/Stereo | Livox/solid-state LiDAR + thin-wire stereo/ToF | 250–380 | 8–12 | 3D avoidance + wire/glass mitigation |
| 360° Camera Rig + Damped Gimbal IMU | Insta360 X3 / X4 (or dual-fisheye industrial rig) | 180–260 | 5–8 | Separate camera IMU for horizon leveling |
| Smart Battery (6S LiPo / Li-Ion) | High-discharge smart pack (160–220 Wh) | 650–950 | — | Cell-voltage telemetry to `energy_model.py` |
| `IP54+` Enclosure + Hardware Motor-Cut Relay | Sealed compute bay + filtered blower + relay | 120–200 | 2–5 | Active cooling required for Orin NX ambient >35 °C |
| **Total AUW `[EST]`** | **Small Class (`>2 kg` to `25 kg`)** | **2,900–4,170 g** | **~385–740 W** | **India Drone Rules 2021 Small class:** Type Cert + UIN + RPL + Insurance mandatory |

### 1.3 Hardware Encoder Exclusion Matrix (Verified Spec Constraint)

| Compute Module | ARM64 / OS | Hardware NVENC (H.264/HEVC) | Approved Role |
|---|---|---|---|
| RTX 4070 Laptop GPU (Profile A) | x86_64 WSL2 Ubuntu 24.04 | **Yes (`h264_nvenc` / `hevc_nvenc`)** | Digital twin, local dev stitch/reframe |
| **Jetson Orin NX / AGX (Profile B2)** | ARM64 JetPack / Ubuntu | **Yes (Hardware NVENC/NVDEC)** | **Approved onboard real-time encode + YOLO** |
| Profile C Cloud GPU Workers | x86_64 Linux + CUDA | **Yes (Hardware NVENC)** | **Approved offload for Profile B1 & batch reels** |
| Jetson Orin Nano (4/8 GB) | ARM64 | **NO (NVDEC only!)** | **Excluded for onboard NVENC/360° stitch** |
| Raspberry Pi 5 | ARM64 | **NO (CPU `libx264` only)** | **Excluded for onboard NVENC/360° stitch** |

---

## 2. `IP54+` Durability & Thermal Envelope Spec (`BR-27`)
- **Ingress Target:** `IP54` minimum (`5` = dust-protected against outdoor trail/beach grit; `4` = splashing water from any direction for sweat, mist, and light drizzle). **Not** rated for heavy monsoon downpours or water submersion.
- **Sealing Controls:** Conformal-coated flight controller/ESC stacks, IP-rated ePTFE pressure-equalization vents over barometers, silicone O-ring covers over USB-C/microSD ports, hydrophobic lens coating.
- **Thermal Operating Band:** Target `-5 °C` to `+45 °C` ambient (critical for Tirupati / Andhra Pradesh summer conditions up to 42–45 °C — requires shaded battery storage & pre-flight LiPo temperature check in `S8-T4`).

---

## 3. 360° Camera SDK Feasibility Matrix

| Option | Platform / OS Compatibility | Calibration / Stabilization | Pros | Cons / Risks | Verdict |
|---|---|---|---|---|---|
| **Insta360 `InsMediaSDK` (Proprietary `.so/.dll`)** | **Windows & Ubuntu 22.04 x86_64** primarily (limited/absent ARM64 & Ubuntu 24.04 support) | Proprietary factory stitching, FlowState IMU leveling | Mature output quality; handles `.insv` natively | Closed binary; incompatible with Jetson ARM64 & WSL2 Ubuntu 24.04 direct import; licensing restrictions | **Worker-isolated option ONLY** (`Insta360MediaSdkAdapter`, Profile C/desktop x86_64 Ubuntu 22.04 container) |
| **Open Dual-Fisheye Stitcher (`MEI` / equirectangular)** | Cross-platform (x86_64 & ARM64, CUDA/OpenCV) | Requires **per-camera factory calibration**, external IMU gravity leveling, rolling-shutter compensation | Full ARM64/container portability; zero vendor lock-in | Higher engineering effort in `S10-T2`; calibration drift after hard landings | **Primary portable adapter** (`OpenDualFisheyeAdapter`) |
| **UVC / RTSP Pre-Stitched 360° Module** | Cross-platform (standard Linux V4L2/RTSP) | On-camera ISP stitch | Simplest live preview & low companion CPU | Higher module mass/cost, lower bitrate/RAW flexibility, limited vendor supply | **Fallback candidate** for Profile B1 rapid prototype |

---

## 4. Wearable BLE / UWB / GPS Beacon Evaluation (`BR-27`)

| Technology | Range (`[EST]`) | Accuracy (`[EST]`) | Battery / Weight Target | Role in `BeaconPoseProvider` |
|---|---|---|---|---|
| **BLE 5.x (RSSI + AoA)** | 15–50 m | 1–5 m (noisy multipath) | 20+ h / `<15 g` wrist fob | Low-cost pairing, **1-button Land/RTH SOS**, wake-up trigger |
| **UWB (e.g., DW3000-class)** | 30–100 m LOS | **0.1–0.3 m** | 8–12 h / `<25 g` | Precision short-range follow disambiguation in crowds & `15 m/s` sprint |
| **Multi-GNSS L1/L5 Chipset** | Radio link (900 MHz / 2.4 GHz telemetry) | 0.8–2.5 m | 6–10 h / `<35 g` | **Canopy/occlusion recovery** & high-speed bike/ski outdoor anchor |
| **Recommended Wrist Beacon Spec** | **Hybrid BLE + GPS + optional UWB** | Fused w/ Vision in `S12-T3` | `<40 g`, `IP67`, hardware tactile SOS | Dedicated tactile **Land / RTH button** + haptic battery/lock confirmation |

---

## 5. Go / No-Go Feasibility Recommendation (Gate 0)

| Decision Item | Recommendation | Status |
|---|---|---|
| Virtual-first development host | **Profile A** (WSL2 Ubuntu 24.04 + RTX 4070 NVENC) | **GO** |
| Solo/athlete launch airframe (`Profile B1`) | Target **non-commercial Micro (`~0.9–1.3 kg`, `IP54+`)** + cloud offload; evaluate Nano `<250 g` separately | **CONDITIONAL GO** *(pending bench weight/wind test)* |
| Pro/commercial DaaS rig (`Profile B2`) | **Orin NX (16 GB) / AGX** + LiDAR + Small-class DGCA compliance | **GO** *(exclude Orin Nano / RPi 5 NVENC)* |
| Primary 360° pipeline architecture | **Abstract `CameraAdapter` + `EncoderAdapter`** (`OpenDualFisheyeAdapter` primary; `Insta360MediaSdkAdapter` isolated in Ubuntu 22.04 worker) | **GO** |
| Wearable beacon | **Hybrid BLE + GNSS (+ UWB option)** w/ tactile `IP67` Land/RTH button | **GO** *(vendor SKU bench test pending)* |
| Bench hardware procurement gate | **BLOCKED until Gate 5 simulation passes** (`BR-09`, `BR-10`) — procure only small sample beacon/camera for `S0-T2` lab validation if approved | **GATED** |
