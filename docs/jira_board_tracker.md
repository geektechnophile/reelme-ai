# Live Project Board Tracker (Synced with Jira & Linear CSVs)

> **Connector Note:** Arena does not offer a live Jira Cloud connector (`jira` = unsupported), so this file + the `Status` column in `docs/drone_reel_me_jira_backlog.csv` and `docs/drone_reel_me_linear_backlog.csv` serve as the **single source of truth in Git**, updated on every development commit and ready for CSV import/sync.

**Last Updated:** December 22, 2026  
**Active Branch:** `arena/6979dc52-reelme-ai`  
**Latest Batch:** **Phase 3 / Gate 3 — Sprints 9, 10 & 11 (`E4`: `30/34` Sub-tasks `Done`, `4` host/GPU/SITL checks `In Review` · `0` Backlog left across `E1`–`E4`!)**  
**Overall Progress:** **211 / 315 Sub-tasks `Done`** · 14 `In Review` · 1 `Blocked - Sign-Off` · 89 `Backlog` *(Global 384 issues: 240 `Done`, 28 `In Review`, 4 `In Progress`, 1 `Blocked - Sign-Off`, 111 `Backlog`)*

---

## Global Epic Rollup (`E1`–`E8` · 384 Issues)

| Epic | Phase / Gate | Sprints | Status | Stories | Sub-tasks | Progress (Done / Total Sub-tasks) |
|---|---|---|---|---:|---:|---:|
| **`E1`** | Phase 0 — Gate 0 | S0 | `In Progress` | 4 | 18 | **15 / 18** *(human sign-off pending)* |
| **`E2`** | Phase 1 — Gate 1 | S1–S4 | `In Progress` | 17 | 90 | **85 / 90** *(0 Backlog! 5 In Review awaiting Docker/PX4 host)* |
| **`E3`** | Phase 2 — Gate 2 | S5–S8 | `In Progress` | 16 | 84 | **81 / 84** *(0 Backlog! 3 In Review awaiting real phones/BT earbud)* |
| **`E4`** | Phase 3 — Gate 3 | S9–S11 | **`In Progress`** | 7 | 34 | **30 / 34** *(0 Backlog! 4 In Review awaiting SITL/GPU/ffmpeg host)* |
| **`E5`** | Phase 4 — Gate 4 | S12–S14 | `Backlog` | 12 | 61 | 0 / 61 |
| **`E6`** | Phase 5 — Gate 5 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **`E7`** | Phase 5B — Gate 5B | S15 | `Backlog` | 1 | 6 | 0 / 6 |
| **`E8`** | Phase 6 — Gate 6 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **Total** | **8 Gates** | **16 Sprints** | — | **61** | **315** | **211 / 315** |

---

## Phase 3 Board (`E4` — Avoidance, Scene Classifier, 360° Stitcher & Crash-Safe Bundle / Gate 3)

| Sprint / Key | Story | Status | Sub-tasks Done | Deliverable(s) & Verification |
|---|---|---|---:|---|
| **S9 `S9-T1`** | Hybrid 3D VFH/VO Local Replanner & Thin-Wire Fusion | `In Review` | **4 / 5** | `packages/drone-obstacle-avoid/src/drone_obstacle_avoid/{config.py, replanner.py}` (VFH polar histogram + VO dynamic obstacle checks + soft-bubble escape-away fix + 2.5D A\* dead-end escape grid + ToF/mmWave thin-wire inflation + `OBSTACLE_BRAKE`; *live Gazebo `alley.sdf`/`obstacle_course.sdf` run `S9-T1-ST5` pending SITL host*) |
| **S9 `S9-T2`** | Scene, Weather & Acoustic Hazard Classifier | `In Review` | **3 / 4** | `packages/scene-env-classifier/src/scene_env_classifier/classifier.py` (8 tags incl. `UNKNOWN` fallback, temporal smoothing, tighten-only Layer 3 `SafetyProfilePatch` verified via `merge_layers()`, `AcousticOverride` for `CROWD`/`HERITAGE_QUIET`; *RTX 4070/Orin/RPi5 benchmark `S9-T2-ST4` pending GPU/edge host*) |
| **S9 `S9-T3`** | GPS-Denied VIO / Optical-Flow Resilience & Breadcrumb Backtrack (`BR-28`) | `In Review` | **4 / 5** | `packages/drone-obstacle-avoid/src/drone_obstacle_avoid/vio_nav.py` (stereo VIO + optical-flow + AGL health estimator, sliding breadcrumb trail, `VIO_LOCAL_NAV` hold/backtrack, dual-failure grace → `EMERGENCY_LAND`; *live SITL `forest_canopy` run `S9-T3-ST5` pending host*) |
| **S10 `S10-T1`** | Synchronized, Exposure-Locked 6-Face Cubemap Rig | **`Done`** | **4 / 4** | `sim/models/x500_360cam/{model.sdf, cubemap_rig.json, export_cubemap_calibration.py}` (6 × 90° FOV 1024/1280² 30 fps common-trigger sensors, locked AE/AWB/ISO, glare/blur/RS plugin flags, intrinsics/extrinsics/gimbal IMU JSON export, `<1 ms` clock-skew validator) |
| **S10 `S10-T2`** | Compositor, Dual-Fisheye Adapter & Encoder Abstraction | `In Review` | **5 / 6** | `packages/video-360-stitcher/src/video_360_stitcher/{cubemap.py, encoder.py, fisheye.py}` (`FrameSyncQueue` neutral-gray degradation warning, `c6x1` compositor, exposure gain match, feather seam blend, vectorized equirectangular projection ±180° wrap, `Nvenc`/`CpuX264`/`CloudOffload` `EncoderAdapter`, isolated `Insta360MediaSdkAdapter`, MEI `OpenDualFisheyeAdapter` w/ IMU leveling & RS fix; *VLC/Insta360 viewer + live `ffmpeg`/NVENC encode `S10-T2-ST6` pending GPU/`ffmpeg` host*) |
| **S11 `S11-T1`** | Crash-Safe Segmented Recorder & `SIGKILL` Recovery | **`Done`** | **5 / 5** | `packages/mission-bundle-sdk/src/mission_bundle_sdk/recorder.py` (atomic temp+replace segments, fsync'd `wal.jsonl`, 50 Hz dual-clock telemetry + IMU + consent-gated audio, `StorageWatchdog`, real `subprocess` `os.kill(SIGKILL)` test recovering **40/40 = 100%** committed segments w/ valid SHA-256 manifest!) |
| **S11 `S11-T2`** | Bundle Loader, Sync Validator & Resumable Offline S3 Sync | **`Done`** | **5 / 5** | `loader.py`, `uploader.py` (yaw-wrap SLERP across `+175°→-175°`, `verify_sync()` `<30 ms` across 9,000 samples / 3-min flight, persistent SQLite offline queue surviving close/reopen, Wi-Fi-only policy, simulated mid-upload disconnect resuming strictly parts 3–6!) |

### Verification Snapshot (Phase 3 / Sprints 9–11)
- `ruff check packages apps/drone_reel_me services infra/ci tests sim` → **All checks passed**
- `check_import_boundaries.py` & `check_zero_hardcoding.py` → **OK**
- `mypy --strict --explicit-package-bases` (**66 source files**, 12 packages + `apps/drone_reel_me` + `services` + `infra/ci`) → **Success: no issues found**
- `codegen_contracts.py --check` & `check_protocol_compat.py` → **OK (18 artifacts, v1.1.0)**
- `pytest --cov-branch --cov-fail-under=90` → **`155 passed in 5.47 s · 94.89%` branch coverage** (`4082 stmts, 138 miss, 832 branch, 91 brpart`; `merge.py` 100%, `config.py` 100%, `encoder.py` 100%, `classifier.py` 99%, `vio_nav.py` 97%, `uploader.py` 97%, `cubemap.py` 95%, `fisheye.py` 95%)
- `apps/operator-pwa` (`eslint` + `tsc --noEmit` + `vitest run`) → **`2 test files, 8 tests passed in 525 ms`**

---

## Earlier Sprints (`E1`–`E3`)
- **Sprints 6–8 (`306b746`):** `flight-skill-library`, `agentic-flight-director` (56/56 red-team), hardened gateway, WebRTC signaling, preflight gate, Policy Studio & PWA cockpit — **`66 / 69` Done** (`S8-T2-ST5`, `S8-T3-ST6`, `S8-T5-ST5` physical device pending)
- **Sprint 5 (`9446a9a`):** `drone-safety-guardrails` — **`15 / 15` Done**
- **Sprint 4 (`c544fca`):** `drone-control-arbiter`, `FollowController`, Gate 1 — **`15 / 16` Done** (`S4-T3-ST1` SITL host pending)
- **Sprint 3 (`b8fcac4`):** `drone-fc-bridge` + `drone-failsafe-monitor` — **`20 / 21` Done** (`S3-T2-ST5` SITL host pending)
- **Sprint 2 (`a831692`):** Digital-twin sim harness (`sim/`) — **`19 / 22` Done** (`S2-T1-ST5/ST6`, `S2-T2-ST6` host pending)
- **Sprint 1 (`3871896`):** Monorepo CI, `drone-contracts` v1.1.0, `dynamic-config-loader`, TS/Zod codegen — **`31 / 31` Done**
- **Sprint 0 (`6d33179`):** Gate 0 ADRs, feasibility, STPA/FMEA, DPDP/DGCA docs — **`15 / 18` Done** (`2 In Review`, `1 Blocked - Sign-Off`)

---

## Up Next
- **Phase 4 (`E5` — Sprints 12, 13 & 14 · Gate 4, 61 Sub-tasks):**
  - **S12:** `packages/vision-subject-tracker` (wrap-safe ±180° ByteTrack, ephemeral session-scoped Re-ID + crowd ambiguity, `TargetPoseProvider` live fusion + BLE/UWB beacon, `ActionEvent` detector).
  - **S13:** `packages/media-beat-director` (`LICENSED_CATALOG` / `BYO_CUE_HANDOFF`), `packages/privacy-compliance` (DPDP bystander blur + consent ledger + cascading erasure), `packages/ai-reframe-engine` (IMU-leveled 9:16 reframer + 5-stage polish engine).
  - **S14:** 6 presets + Instagram/YouTube/TikTok export matrix + review/publish, multi-tenant cloud control plane (`services/cloud-api/`, `services/render-worker/`), OpenTelemetry + tamper-evident Black-Box Ledger.
- **Pending Host / Device Runs (14 total `In Review` Sub-tasks):**
  - Docker/PX4/Gazebo host: `S2-T1-ST5`, `S2-T1-ST6`, `S2-T2-ST6`, `S3-T2-ST5`, `S4-T3-ST1`, `S9-T1-ST5`, `S9-T3-ST5`
  - GPU / Edge / `ffmpeg` host: `S9-T2-ST4`, `S10-T2-ST6`
  - Physical Android/iOS phones + BT earbud: `S8-T2-ST5`, `S8-T3-ST6`, `S8-T5-ST5`
  - Gate 0 human sign-offs/bench: `S0-T2-ST4`, `S0-T4-ST2` (+ `S0-T4-ST5` `Blocked - Sign-Off`)
