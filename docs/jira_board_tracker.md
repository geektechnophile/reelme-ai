# Live Project Board Tracker (Synced with Jira & Linear CSVs)

> **Connector Note:** Arena does not offer a live Jira Cloud connector (`jira` = unsupported), so this file + the `Status` column in `docs/drone_reel_me_jira_backlog.csv` and `docs/drone_reel_me_linear_backlog.csv` serve as the **single source of truth in Git**, updated on every development commit and ready for CSV import/sync.

**Last Updated:** December 22, 2026  
**Active Branch:** `arena/6979dc52-reelme-ai`  
**Latest Batch:** **Phase 4 / Gate 4 — Sprints 12, 13 & 14 (`E5`: `54/61` Sub-tasks `Done`, `7` host/GPU/ffmpeg/soak checks `In Review` · `0` Backlog left across `E1`–`E5`!)**  
**Overall Progress:** **265 / 315 Sub-tasks `Done` (84.1%)** · 21 `In Review` · 1 `Blocked - Sign-Off` · 28 `Backlog` *(Global 384 issues: 301 `Done`, 40 `In Review`, 4 `In Progress`, 1 `Blocked - Sign-Off`, 38 `Backlog`)*

---

## Global Epic Rollup (`E1`–`E8` · 384 Issues)

| Epic | Phase / Gate | Sprints | Status | Stories | Sub-tasks | Progress (Done / Total Sub-tasks) |
|---|---|---|---|---:|---:|---:|
| **`E1`** | Phase 0 — Gate 0 | S0 | `In Progress` | 4 | 18 | **15 / 18** *(human sign-off pending)* |
| **`E2`** | Phase 1 — Gate 1 | S1–S4 | `In Progress` | 17 | 90 | **85 / 90** *(0 Backlog! 5 In Review awaiting Docker/PX4 host)* |
| **`E3`** | Phase 2 — Gate 2 | S5–S8 | `In Progress` | 16 | 84 | **81 / 84** *(0 Backlog! 3 In Review awaiting real phones/BT earbud)* |
| **`E4`** | Phase 3 — Gate 3 | S9–S11 | `In Progress` | 7 | 34 | **30 / 34** *(0 Backlog! 4 In Review awaiting SITL/GPU/ffmpeg host)* |
| **`E5`** | Phase 4 — Gate 4 | S12–S14 | **`In Progress`** | 12 | 61 | **54 / 61** *(0 Backlog! 7 In Review awaiting SITL/GPU/ffmpeg/soak host)* |
| **`E6`** | Phase 5 — Gate 5 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **`E7`** | Phase 5B — Gate 5B | S15 | `Backlog` | 1 | 6 | 0 / 6 |
| **`E8`** | Phase 6 — Gate 6 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **Total** | **8 Gates** | **16 Sprints** | — | **61** | **315** | **265 / 315** |

---

## Phase 4 Board (`E5` — 360° AI Tracking, DPDP Redaction, 9:16 Polish/Presets, Cloud & SRE / Gate 4)

| Sprint / Key | Story | Status | Sub-tasks Done | Deliverable(s) & Verification |
|---|---|---|---:|---|
| **S12 `S12-T1`** | Wrap-Around 360° Multi-Class Detection & ByteTrack | **`Done`** | **4 / 4** | `packages/vision-subject-tracker/src/vision_subject_tracker/tracker360.py` (horizontal seam-wrap pad, `person`/`group`/`vehicle`/`pet`, spherical `(yaw, pitch)`, wrap-safe ±180° ByteTrack keeping ID across `+175° → -175°`, `SubjectSelection` binding) |
| **S12 `S12-T2`** | Ephemeral Re-ID, Biometric Privacy & Crowd Ambiguity | **`Done`** | **5 / 5** | `reid.py` (in-memory XOR-encrypted session-scoped embedding store, `≤2.0 s` occlusion re-lock, `AMBIGUOUS_PROMPT_PILOT` on crowd crossing, immediate DPDP purge on close/withdrawal) |
| **S12 `S12-T3`** | Live Closed-Loop Vision + Wearable Beacon Bridge | `In Review` | **4 / 5** | `live_pose_provider.py` (spherical + LiDAR/depth or calibrated monocular `σ` fallback + BLE/UWB/GPS beacon inverse-variance fusion + camera-to-body extrinsics + latency prediction + dual-loss `HOVER`; *5-min live SITL run `S12-T3-ST5` pending Docker/PX4 host*) |
| **S12 `S12-T4`** | Action, Pose & Motion-Peak Detector (`BR-29`) | **`Done`** | **4 / 4** | `action_events.py` (`JUMP`, `SPRINT_PEAK`, `HARD_TURN`, `SUMMIT_STOP`, `ARM_WAVE` — **100%** branch cov!) |
| **S13 `S13-T1`** | Copyright-Safe Beat-Sync Director | **`Done`** | **4 / 4** | `packages/media-beat-director/src/media_beat_director/director.py` (`LICENSED_CATALOG` w/ territory/expiry/commercial block, `BYO_CUE_HANDOFF` beat grid, pure-NumPy RMS onset peak detector, validated non-overlapping `CutPlan`) |
| **S13 `S13-T2`** | DPDP Privacy Redaction & Consent Pipeline | **`Done`** | **6 / 6** | `packages/privacy-compliance/src/privacy_compliance/dpdp.py` (bystander face/plate anonymization preserving consented subject, no-capture polygon mask, default ambient speech strip, `ConsentLedger` w/ guardian check, cascading erasure receipt — **98%** branch cov!) |
| **S13 `S13-T3`** | Gimbal-IMU Horizon-Leveled 9:16 Reframer | **`Done`** | **4 / 4** | `packages/ai-reframe-engine/src/ai_reframe_engine/reframer.py` (spherical → 9:16 vectorized NumPy w/ CUDA backend flag, `imu_track` quaternion leveling + `RIGID`-only FC fallback, cubic Hermite seam easing) |
| **S13 `S13-T4`** | 5-Stage YAML-Toggleable Polish Engine (`BR-30`) | `In Review` | **5 / 6** | `polish.py` (LUT grading, `ActionEvent` speed-ramps, 4 transitions, safe-zone caption clamp, sharpness+action AI cover picker; *GPU `<60 s/reel` benchmark `S13-T4-ST6` pending GPU host*) |
| **S14 `S14-T1`** | 6 Signature Presets, Platform Export Matrix & Review UX | `In Review` | **5 / 6** | `exporter.py`, `presets/*.yaml` (`horizon_flip`, `beat_sync_cuts`, `negative_space_hero`, `fake_fpv_dive`, `split_reality_dual`, `world_anchored_loop`), `export_matrix.yaml` (IG/YT/TikTok, `-14 LUFS/-1 dBTP`, C2PA, watermark), `apps/operator-pwa/src/review_export/reviewExport.ts` (blur + explicit confirm gate); *live `ffprobe` run `S14-T1-ST6` pending `ffmpeg` host* |
| **S14 `S14-T2`** | Multi-Tenant Cloud Control Plane, DB, Storage & Async GPU Workers | `In Review` | **6 / 7** | `services/cloud-api/db/migrations/0001_initial_schema.sql` (18 Postgres/PostGIS RLS tables incl. `fleet_assignments` & `airspace_slot_reservations`), `storage.py` (S3 prefix/KMS cross-tenant blocker), `services/render-worker/worker.py` (idempotency, retry, DLQ, auto-refund); *KEDA/PITR cluster drill `S14-T2-ST6` pending cloud env* |
| **S14 `S14-T3`** | Observability, Tamper-Evident Black-Box Ledger & SRE | **`Done`** | **5 / 5** | `infra/observability/{black_box.py, prometheus_alerts.yml, grafana_dashboard.json}` (hash-chained `pilot → preflight → LLM → policy → FC → export` ledger, `<5 min` reconstruction & exact tamper seq detection!) |
| **S14 `S14-T4`** | Safe-Zone Auditor, Load Test & 24 h Soak Benchmark | `In Review` | **2 / 5** | `tests/metrics/test_gate4_reels.py` (100% safe-zone compliance ≥95%, 100% synthetic DPDP blur ≥98%, CPU micro-benchmark); *GPU `<60 s` `ST2`, 50-viewer/5-pilot load `ST3`, 24 h VRAM soak `ST4` pending staging GPU host* |

### Verification Snapshot (Phase 4 / Sprints 12–14)
- `ruff check packages apps/drone_reel_me services infra/ci infra/observability tests sim` → **All checks passed**
- `check_import_boundaries.py` & `check_zero_hardcoding.py` → **OK**
- `mypy --strict --explicit-package-bases` (**82 source files**, 16 packages + `apps/drone_reel_me` + `services` + `infra/ci` + `infra/observability`) → **Success: no issues found**
- `codegen_contracts.py --check` & `check_protocol_compat.py` → **OK (18 artifacts, v1.1.0)**
- `pytest --cov-branch --cov-fail-under=90` → **`166 passed in 5.80 s · 94.87%` branch coverage** (`4499 stmts, 149 miss, 920 branch, 107 brpart`; `action_events.py` 100%, `live_pose_provider.py` 98%, `dpdp.py` 98%, `director.py` 96%, `polish.py` 93%, `reid.py` 93%, `tracker360.py` 91%)
- `apps/operator-pwa` (`eslint` + `tsc --noEmit` + `vitest run`) → **`2 test files, 9 tests passed in 520 ms`**

---

## Earlier Sprints (`E1`–`E4`)
- **Phase 3 / Sprints 9–11 (`941f485`):** `drone-obstacle-avoid`, `scene-env-classifier`, 6-face cubemap rig, `video-360-stitcher`, crash-safe `mission-bundle-sdk` (real `SIGKILL` 40/40) — **`30 / 34` Done** (`4` host/GPU/`ffmpeg` pending)
- **Sprints 6–8 (`306b746`):** `flight-skill-library`, `agentic-flight-director` (56/56 red-team), hardened gateway, WebRTC signaling, preflight gate, Policy Studio & PWA cockpit — **`66 / 69` Done** (`3` physical devices pending)
- **Sprint 5 (`9446a9a`):** `drone-safety-guardrails` — **`15 / 15` Done**
- **Sprint 4 (`c544fca`):** `drone-control-arbiter`, `FollowController`, Gate 1 — **`15 / 16` Done** (`1` SITL host pending)
- **Sprint 3 (`b8fcac4`):** `drone-fc-bridge` + `drone-failsafe-monitor` — **`20 / 21` Done** (`1` SITL host pending)
- **Sprint 2 (`a831692`):** Digital-twin sim harness (`sim/`) — **`19 / 22` Done** (`3` host pending)
- **Sprint 1 (`3871896`):** Monorepo CI, `drone-contracts` v1.1.0, `dynamic-config-loader`, TS/Zod codegen — **`31 / 31` Done**
- **Sprint 0 (`6d33179`):** Gate 0 ADRs, feasibility, STPA/FMEA, DPDP/DGCA docs — **`15 / 18` Done** (`2 In Review`, `1 Blocked - Sign-Off`)

---

## Final Sprint Remaining (`E6`, `E7`, `E8` — Sprint 15 · 28 Sub-tasks)
- **Phase 5 (`E6` — Gate 5, 11 Sub-tasks):** Sim-to-real calibration, bench/HIL harness, real-drone outdoor flight test checklist & runbook.
- **Phase 5B (`E7` — Gate 5B, 6 Sub-tasks):** Controlled beta cohort feedback, crash-free telemetry gate, monetization/billing activation.
- **Phase 6 (`E8` — Gate 6, 11 Sub-tasks):** Security pen-test/SBOM/Trivy/Cosign gates, DGCA/DPDP launch readiness & enterprise GA rollout.
