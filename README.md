# drone-reel-me

Autonomous 360° AI cinematography drone platform covering flight safety arbitration, agentic shot direction, obstacle avoidance, DPDP-compliant privacy redaction, 9:16 social reel rendering, multi-tenant cloud ops, and signed A/B OTA updates.

> **Roadmap Status:** All **16 Sprints (S0–S15) / 8 Gates / 384 tracked issues** are built in this monorepo with **`0` Backlog remaining** (`286 / 315` Sub-tasks `Done`, `27 In Review` pending physical hardware/GPU/SITL/device runs, `2 Blocked - Sign-Off` pending human gates). See [`docs/jira_board_tracker.md`](docs/jira_board_tracker.md).

## Monorepo Layout (16 Python Packages + Services + PWAs + Infra)

| Layer | Path | Purpose |
|---|---|---|
| Contracts & Config | `packages/drone-contracts/`, `packages/dynamic-config-loader/` | Frozen Pydantic v2 v1.1.0 contracts, 18 generated JSON/TS/Zod artifacts, 6-layer tightest-wins Ed25519-signed config loader |
| Flight Control & Safety | `packages/drone-fc-bridge/`, `packages/drone-failsafe-monitor/`, `packages/drone-control-arbiter/`, `packages/drone-safety-guardrails/` | 4 FC adapters (PX4/MAVSDK, ArduPilot, DJI, Mock), 100%-branch energy/failsafe monitor, isolated 11-state arbiter, projected 3D geofence & A\* RTH |
| Autonomy & Skills | `packages/drone-obstacle-avoid/`, `packages/scene-env-classifier/`, `packages/flight-skill-library/`, `packages/agentic-flight-director/` | Hybrid 3D VFH/VO + thin-wire ToF fusion + VIO breadcrumb backtrack, Layer 3 scene classifier, 6 MVP skills + enterprise 4D swarm pack, PII-scrubbed LLM planner + 56 red-team tests |
| 360° Capture & Media | `packages/video-360-stitcher/`, `packages/mission-bundle-sdk/`, `packages/vision-subject-tracker/`, `packages/media-beat-director/`, `packages/privacy-compliance/`, `packages/ai-reframe-engine/` | 6-face `c6x1` cubemap stitcher & `EncoderAdapter`, crash-safe fsync WAL recorder (`SIGKILL` verified), ±180° ByteTrack + ephemeral Re-ID, copyright-safe beat sync, DPDP blur/erasure, IMU-leveled 9:16 reframer + 6 YAML presets + IG/YT/TikTok export matrix |
| Services & Infra | `services/gateway/`, `services/cloud-api/`, `services/render-worker/`, `infra/{ci,cicd,k8s,observability,ota}/` | Hardened FastAPI `/v1/` gateway + WebRTC signaling, Postgres/PostGIS RLS schema, S3 KMS isolation, DLQ/auto-refund queue, hash-chained Black-Box ledger, PII-scrubbed telemetry, KEDA scaler, signed A/B OTA |
| Operator & Admin Web | `apps/operator-pwa/`, `apps/policy-studio/` | Mode-2 joystick cockpit, 2 s E-STOP, Go/No-Go gate, BT earbud voice, review/publish UX, offline Service Worker, Policy Studio UI |
| Simulation & Docs | `sim/`, `docs/` | 4 ENU worlds, `x500_360cam` 6-face rig, 20-fault chaos injector, Gate 5 certification, v2.1 BRD/HLD/LLD, Jira/Linear CSVs, DGCA/DPDP & BOM/PX4 launch pack |

## Quick Verification

```bash
make lint
make typecheck
make test
```

Latest verified baseline:
- `ruff check` + `check_import_boundaries.py` + `check_zero_hardcoding.py` — **clean**
- `mypy --strict --explicit-package-bases` (**84+ source files**) — **0 errors**
- `codegen_contracts.py --check` & `check_protocol_compat.py` — **OK (18 artifacts, v1.1.0)**
- `pytest --cov-branch --cov-fail-under=90` — **170+ passed · ~95% branch coverage**
- `apps/operator-pwa` (`eslint`, `tsc --noEmit`, `vitest run`) — **all green**

## External Hardware & Human Gates Still Pending
- **Docker / PX4 / Gazebo SITL host:** `S2-T1-ST5/ST6`, `S2-T2-ST6`, `S3-T2-ST5`, `S4-T3-ST1`, `S9-T1-ST5`, `S9-T3-ST5`, `S12-T3-ST5`
- **GPU / Edge / `ffmpeg` / Cloud staging / 24 h soak:** `S9-T2-ST4`, `S10-T2-ST6`, `S13-T4-ST6`, `S14-T1-ST6`, `S14-T2-ST6`, `S14-T4-ST2/ST3/ST4`, `S15-T2-ST4` *(note: Orin Nano is explicitly excluded from NVENC in `docs/hardware_handoff/arm64_deployment_manifests.yaml`)*
- **Physical Android/iOS phones & BT earbud:** `S8-T2-ST5`, `S8-T3-ST6`, `S8-T5-ST5`
- **Physical Pixhawk/Orin HIL & Stage 1–3 field trials:** `S15-T3-ST1`–`ST5`
- **Human Sign-Offs / Legal / Executive:** `S0-T2-ST4`, `S0-T4-ST2`, `S0-T4-ST5`, `S15-T5-ST5` *(do not tag `v1.0-prod-launch-ready` until completed)*
