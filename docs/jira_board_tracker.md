# Live Project Board Tracker (Synced with Jira & Linear CSVs)

> **Connector Note:** Arena does not offer a live Jira Cloud connector (`jira` = unsupported), so this file + the `Status` column in `docs/drone_reel_me_jira_backlog.csv` and `docs/drone_reel_me_linear_backlog.csv` serve as the **single source of truth in Git**, updated on every development commit and ready for CSV import/sync.

**Last Updated:** December 22, 2026  
**Active Branch:** `arena/6979dc52-reelme-ai`  
**Latest Sprint:** **Sprint 2 (`E2` — 19/22 Sub-tasks `Done`, 3 `In Review` awaiting Docker/GPU host)**  
**Overall Progress:** **65 / 315 Sub-tasks `Done`** · 5 `In Review` · 1 `Blocked - Sign-Off` · 244 `Backlog`

---

## Global Epic Rollup (`E1`–`E8` · 384 Issues)

| Epic | Phase / Gate | Sprints | Status | Stories | Sub-tasks | Progress (Done / Total Sub-tasks) |
|---|---|---|---|---:|---:|---:|
| **`E1`** | Phase 0 — Gate 0 | S0 | `In Progress` | 4 | 18 | **15 / 18** *(human sign-off pending)* |
| **`E2`** | Phase 1 — Gate 1 | S1–S4 | **`In Progress`** | 17 | 90 | **50 / 90** *(S1: 31/31 · S2: 19/22 Done, 3 In Review)* |
| **`E3`** | Phase 2 — Gate 2 | S5–S8 | `Backlog` | 16 | 84 | 0 / 84 |
| **`E4`** | Phase 3 — Gate 3 | S9–S11 | `Backlog` | 7 | 34 | 0 / 34 |
| **`E5`** | Phase 4 — Gate 4 | S12–S14 | `Backlog` | 12 | 61 | 0 / 61 |
| **`E6`** | Phase 5 — Gate 5 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **`E7`** | Phase 5B — Gate 5B | S15 | `Backlog` | 1 | 6 | 0 / 6 |
| **`E8`** | Phase 6 — Gate 6 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **Total** | **8 Gates** | **16 Sprints** | — | **61** | **315** | **65 / 315** |

---

## Sprint 2 Board (`E2` — Digital-Twin Simulation Harness)

| Key | Story | Status | Sub-tasks Done | Deliverable(s) & Verification |
|---|---|---|---:|---|
| **`S2-T1`** | Containerized PX4 SITL + Gazebo + ROS 2 + Local TLS/TURN Stack | `In Review` | **4 / 6** | `sim/docker-compose.yml` (0 `:latest`, `:ro`, healthchecks), `Caddyfile`, `turnserver.conf`, `ros_gz_bridge.yaml`, `launch_sim.sh` (`bash -n` & `--dry-run` OK), `docs/architecture/ipc_map.md` *(live boot & measured p99 latency pending Docker/GPU host)* |
| **`S2-T2`** | Multi-Profile Quadcopter SDF (`nano/micro/small/sport_action`, VIO, Beacon, Noise) | `In Review` | **5 / 6** | `sim/models/x500_360cam/{model.sdf,model.config,battery_and_noise.py,profiles/*.yaml}` (XML + sag + noise validated; *live Gazebo plugin spawn pending host*) |
| **`S2-T3`** | 4 ENU Multi-Environment Worlds (`park`, `alley`, `beach`, `obstacle_course`) | **`Done`** | **5 / 5** | `sim/worlds/*.sdf` + `*.meta.yaml` + `backlit_golden_hour.yaml` (`forest_canopy`, thin wire, water NFZ, quiet zones, DEM slopes parsed & validated) |
| **`S2-T4`** | Multi-Actor Human, Sport Athlete, Group & Bystander Controller | **`Done`** | **5 / 5** | `sim/models/human_actor/{model.sdf,trajectories.yaml,controller.py}` (10 trajectories, 30 Hz `WORLD_ENU`, 5+ min smooth motion, `15 m/s` sprint, beacon dropouts, `ActionEvent`s, deterministic replay verified) |

### Sprint 2 Verification Snapshot (Executed Locally — No Docker/Gazebo Daemon in Sandbox)
- `ruff check sim/ tests/ packages/ infra/ci` → **All checks passed**
- `check_import_boundaries.py` & `check_zero_hardcoding.py` → **OK**
- `mypy --strict` → **Success: no issues found in 15 source files**
- `pytest --cov-branch --cov-fail-under=90` → **23 passed · 99.65% branch coverage** (incl. SDF XML parsing, Compose validation, `bash -n`/`--dry-run`, battery sag, all 10 trajectories)

---

## Sprint 1 Board (`E2` — **DONE**, `3871896`)
`S1-T1`..`S1-T6` → **`6 / 6` Stories · `31 / 31` Sub-tasks `Done`** (`99.65%` branch coverage, TS/Zod codegen + Vitest green).

## Sprint 0 Board (`E1` — Gate 0 Open Pending Human Sign-Off, `6d33179`)
`15 / 18` Sub-tasks `Done` · `2 In Review` · `1 Blocked - Sign-Off` (`docs/compliance/gate0_signoff_dossier.md`).

---

## Up Next
- **Sprint 3 (`E2` — 4 Stories, 21 Sub-tasks):** `packages/drone-fc-bridge` (`DroneAdapter` ABC, single-source `transforms.py`, `MockDroneAdapter`, `MavsdkDroneAdapter` w/ MAVLink2 signing + PX4 `COM_OF_LOSS_T`, `ArduPilotAdapter`/`DjiSdkAdapter` stubs + shared conformance suite) and `packages/drone-failsafe-monitor` (NED-safe descent check + shared dynamic Wh `energy_model.py` + watchdogs!).
- **Host Run Required When Ready:** Run `bash sim/scripts/launch_sim.sh --world park --profile micro_under_2kg --headless` on your WSL2/RTX 4070 machine to close `S2-T1-ST5`, `S2-T1-ST6`, and `S2-T2-ST6`.
