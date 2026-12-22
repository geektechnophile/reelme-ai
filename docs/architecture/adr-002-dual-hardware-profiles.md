# ADR-002: Dual Hardware Profiles (Profile B1 Backpackable Cloud-Offload vs. Profile B2 Orin NX/AGX Edge)

**Status:** Accepted (Pending Gate 0 Hardware Feasibility Bench Check)  
**Date:** December 22, 2026  
**Story:** `S0-T1`, `S0-T2` | **Requirements:** `BR-02`, `BR-12`, `BR-27`

## Context
Earlier plans assumed real-time onboard 360° stitching, YOLO/ByteTrack, and `h264_nvenc` encoding on **Jetson Orin Nano (4/8 GB)** or **Raspberry Pi 5**. Hardware verification confirms **neither Orin Nano nor Raspberry Pi 5 contains a hardware H.264/H.265 encoder (NVENC)** — forcing CPU software encoding (`libx264`), saturating cores, and inducing thermal throttling alongside 50 Hz flight control. Additionally, a single `x500` (~1.5 kg) rig carrying Insta360 X3/X4 + LiDAR + Orin NX exceeds 2 kg, pushing it into India Drone Rules 2021 **Small (`>2–25 kg`)** class (requiring Type Certification, UIN, and RPL).

## Decision
Standardize on **two explicit deployment tiers** sharing the same software contracts and Mission Bundle format:
1. **Profile B1 — Tier 1 Backpackable Solo / Athlete Rig (`Mode A` primary):**
   - Target weight class: **Nano (`≤250 g`)** or **non-commercial Micro (`>250 g–2 kg`)**, **`IP54+`** target enclosure.
   - Records raw/segmented 360° or dual-fisheye streams locally; runs lightweight flight/safety/beacon telemetry only on companion MCU/SoC.
   - **Offloads heavy stitching, DPDP blur, polish, and 9:16 encoding to Profile C Cloud GPU workers** (or companion phone / desktop post-flight).
2. **Profile B2 — Tier 2 Pro / Supervised Commercial DaaS Edge Rig (`Mode B` primary):**
   - Target weight class: **Small (`>2–25 kg`)** (or optimized commercial Micro if bench weight passes `<2 kg`).
   - Onboard compute **MUST** use **NVIDIA Jetson Orin NX / AGX** (ARM64 with hardware NVENC/NVDEC), solid-state LiDAR + short-range ToF/stereo, and Insta360 X3/X4 or calibrated dual-fisheye camera.
3. **Explicit Ban:** **Jetson Orin Nano and Raspberry Pi 5 are prohibited** as onboard real-time `h264_nvenc` / 360° stitch hosts. They may only be used for non-NVENC preview/flight-control prototyping with `libx264` low-res or cloud offload via `EncoderAdapter`.

## Consequences
- **Positive:** Preserves solo backpackable UX (`B1`) and legal Nano/Micro entry while giving pro/commercial edge rigs (`B2`) verified hardware video encoding.
- **Negative / Risk:** Profile B1 requires resumable post-flight upload connectivity (mitigated by `S11-T2` SQLite offline queue + multipart S3 upload). Profile B2 incurs higher BOM cost and DGCA Small certification burden.
- **Alternatives Rejected:** Running `libx264` 4K 360° encoding + YOLO on Orin Nano alongside 50 Hz control (fails thermal/latency budgets).
