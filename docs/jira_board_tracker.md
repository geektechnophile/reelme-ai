# Live Project Board Tracker (Synced with Jira & Linear CSVs)

> **Connector Note:** Arena does not offer a live Jira Cloud connector (`jira` = unsupported), so this file + the `Status` column in `docs/drone_reel_me_jira_backlog.csv` and `docs/drone_reel_me_linear_backlog.csv` serve as the **single source of truth in Git**, updated on every development commit and ready for CSV import/sync.

**Last Updated:** December 22, 2026  
**Active Branch:** `arena/6979dc52-reelme-ai`  
**Latest Sprint:** **Sprint 3 (`E2` — 20/21 Sub-tasks `Done`, 1 `In Review` awaiting live PX4 SITL host)**  
**Overall Progress:** **85 / 315 Sub-tasks `Done`** · 6 `In Review` · 1 `Blocked - Sign-Off` · 223 `Backlog` *(Global 384 issues: 96 `Done`, 12 `In Review`, 3 `In Progress`, 1 `Blocked - Sign-Off`, 272 `Backlog`)*

---

## Global Epic Rollup (`E1`–`E8` · 384 Issues)

| Epic | Phase / Gate | Sprints | Status | Stories | Sub-tasks | Progress (Done / Total Sub-tasks) |
|---|---|---|---|---:|---:|---:|
| **`E1`** | Phase 0 — Gate 0 | S0 | `In Progress` | 4 | 18 | **15 / 18** *(human sign-off pending)* |
| **`E2`** | Phase 1 — Gate 1 | S1–S4 | **`In Progress`** | 17 | 90 | **70 / 90** *(S1: 31/31 · S2: 19/22 + 3 In Review · S3: 20/21 + 1 In Review)* |
| **`E3`** | Phase 2 — Gate 2 | S5–S8 | `Backlog` | 16 | 84 | 0 / 84 |
| **`E4`** | Phase 3 — Gate 3 | S9–S11 | `Backlog` | 7 | 34 | 0 / 34 |
| **`E5`** | Phase 4 — Gate 4 | S12–S14 | `Backlog` | 12 | 61 | 0 / 61 |
| **`E6`** | Phase 5 — Gate 5 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **`E7`** | Phase 5B — Gate 5B | S15 | `Backlog` | 1 | 6 | 0 / 6 |
| **`E8`** | Phase 6 — Gate 6 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **Total** | **8 Gates** | **16 Sprints** | — | **61** | **315** | **85 / 315** |

---

## Sprint 3 Board (`E2` — Flight Controller Bridge, MAVLink Signing & Health Watchdog)

| Key | Story | Status | Sub-tasks Done | Deliverable(s) & Verification |
|---|---|---|---:|---|
| **`S3-T1`** | `DroneAdapter` ABC, Coordinate Transforms & `MockDroneAdapter` | **`Done`** | **5 / 5** | `packages/drone-fc-bridge/src/drone_fc_bridge/{adapter.py,transforms.py,adapters/mock.py}` + `tests/unit/test_transforms.py` (exhaustive NED/ENU/FRD/FLU/yaw/datum checks; mock conformance `<0.08 s`) |
| **`S3-T2`** | `MavsdkDroneAdapter` with MAVLink2 Signing & PX4 Loss Failsafes | `In Review` | **4 / 5** | `adapters/mavsdk.py` (HMAC-SHA256 signing + replay rejection, zero-velocity pre-stream offboard handshake, exponential reconnect backoff, dual timestamps, `COM_OF_LOSS_T`/`COM_OBL_RC_ACT`/`NAV_RCL_ACT`/`NAV_DLL_ACT` checks) *(live PX4 SITL 5 m NED square & `SIGKILL` test `S3-T2-ST5` pending Docker/PX4 host)* |
| **`S3-T3`** | Dynamic Health, Energy Feasibility & Anomaly Watchdog | **`Done`** | **6 / 6** | `packages/drone-failsafe-monitor/src/drone_failsafe_monitor/{energy_model.py,monitor.py}` + `tests/unit/test_failsafe_monitor.py` (**`100.00%` branch coverage**, zero hardcoded thresholds, NED descent `+7.5` vs climb `-7.5`, headwind RTH Wh, 35% SoC cell sag, `monotonic_ns` skew immunity, GPS/`VIO_LOCAL_NAV`→`EMERGENCY_LAND`, EKF/compass/wind/RC/storage/thermal, debounce & hysteresis) |
| **`S3-T4`** | Multi-Vendor FC Adapters & Shared Conformance Suite (`BR-32`) | **`Done`** | **5 / 5** | `adapters/{ardupilot.py,dji.py}` + `tests/unit/test_drone_adapter_conformance.py` (all 4 adapters pass shared suite) + `infra/ci/check_import_boundaries.py` blocks `mavsdk`/`pymavlink`/`dji_psdk`/`px4` leaks outside `drone-fc-bridge` |

### Sprint 3 Verification Snapshot
- `ruff check packages infra/ci tests sim` → **All checks passed**
- `check_import_boundaries.py` & `check_zero_hardcoding.py` → **OK** (vendor FC leaks mechanically blocked)
- `mypy --strict` (all 4 packages + `infra/ci`) → **Success: no issues found in 26 source files**
- `codegen_contracts.py --check` & `check_protocol_compat.py` → **OK (18 artifacts, v1.1.0)**
- `pytest --cov-branch` (`drone-failsafe-monitor`) → **`100.00%` branch coverage** (`155 stmts, 0 miss, 44 branch, 0 brpart`)
- `pytest --cov-branch --cov-fail-under=90` (all 4 packages) → **`36 passed in 1.54 s · 98.21%` branch coverage** (`1380 stmts, 14 miss, 242 branch, 15 brpart`)

---

## Sprint 2 Board (`E2` — Digital-Twin Simulation Harness, `a831692`)
`S2-T1` (`In Review`, 4/6) · `S2-T2` (`In Review`, 5/6) · `S2-T3` (`Done`, 5/5) · `S2-T4` (`Done`, 5/5) → **`19 / 22` Sub-tasks `Done`, 3 `In Review`** *(live Gazebo/PX4 host pending)*.

## Sprint 1 Board (`E2` — **DONE**, `3871896`)
`S1-T1`..`S1-T6` → **`6 / 6` Stories · `31 / 31` Sub-tasks `Done`** (`99.65%` branch coverage, TS/Zod codegen + Vitest green).

## Sprint 0 Board (`E1` — Gate 0 Open Pending Human Sign-Off, `6d33179`)
`15 / 18` Sub-tasks `Done` · `2 In Review` · `1 Blocked - Sign-Off` (`docs/compliance/gate0_signoff_dossier.md`).

---

## Up Next
- **Sprint 4 (`E2` — 4 Stories, 16 Sub-tasks — Gate 1!):** `packages/drone-control-arbiter` (isolated OS process, priority table 0–5, complete 11-state machine incl. `BOOT`/`VIO_LOCAL_NAV`/`ESTOP` latch, zero-loss transition audit), closed-loop follow-me, and Gate 1 integration!
- **Host Run Required When Ready:** Run `bash sim/scripts/launch_sim.sh --world park --profile micro_under_2kg --headless` on your WSL2/RTX 4070 machine to close `S2-T1-ST5`, `S2-T1-ST6`, `S2-T2-ST6`, and the live PX4 SITL `SIGKILL` integration test `S3-T2-ST5`.
