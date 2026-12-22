# Live Project Board Tracker (Synced with Jira & Linear CSVs)

> **Connector Note:** Arena does not offer a live Jira Cloud connector (`jira` = unsupported), so this file + the `Status` column in `docs/drone_reel_me_jira_backlog.csv` and `docs/drone_reel_me_linear_backlog.csv` serve as the **single source of truth in Git**, updated on every development commit and ready for CSV import/sync.

**Last Updated:** December 22, 2026  
**Active Branch:** `arena/6979dc52-reelme-ai`  
**Latest Sprint:** **Sprint 4 (`E2` — Gate 1: 15/16 Sub-tasks `Done`, 1 `In Review` awaiting Docker/PX4 SITL host)**  
**Overall Progress:** **100 / 315 Sub-tasks `Done`** · 7 `In Review` · 1 `Blocked - Sign-Off` · 207 `Backlog` *(Global 384 issues: 113 `Done`, 14 `In Review`, 3 `In Progress`, 1 `Blocked - Sign-Off`, 253 `Backlog`)*

---

## Global Epic Rollup (`E1`–`E8` · 384 Issues)

| Epic | Phase / Gate | Sprints | Status | Stories | Sub-tasks | Progress (Done / Total Sub-tasks) |
|---|---|---|---|---:|---:|---:|
| **`E1`** | Phase 0 — Gate 0 | S0 | `In Progress` | 4 | 18 | **15 / 18** *(human sign-off pending)* |
| **`E2`** | Phase 1 — Gate 1 | S1–S4 | **`In Progress`** | 17 | 90 | **85 / 90** *(0 Backlog! 5 In Review awaiting Docker/PX4 host)* |
| **`E3`** | Phase 2 — Gate 2 | S5–S8 | `Backlog` | 16 | 84 | 0 / 84 |
| **`E4`** | Phase 3 — Gate 3 | S9–S11 | `Backlog` | 7 | 34 | 0 / 34 |
| **`E5`** | Phase 4 — Gate 4 | S12–S14 | `Backlog` | 12 | 61 | 0 / 61 |
| **`E6`** | Phase 5 — Gate 5 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **`E7`** | Phase 5B — Gate 5B | S15 | `Backlog` | 1 | 6 | 0 / 6 |
| **`E8`** | Phase 6 — Gate 6 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **Total** | **8 Gates** | **16 Sprints** | — | **61** | **315** | **100 / 315** |

---

## Sprint 4 Board (`E2` — Isolated Control Arbiter & Closed-Loop Follow-Me · Gate 1)

| Key | Story | Status | Sub-tasks Done | Deliverable(s) & Verification |
|---|---|---|---:|---|
| **`S4-T1`** | Isolated Priority Multiplexer & Complete 11-State Machine (`packages/drone-control-arbiter`) | **`Done`** | **7 / 7** | `arbiter.py`, `ipc.py`, `audit.py` + `tests/unit/test_control_arbiter.py` (dedicated spawned OS process w/ optional CPU affinity & airborne GC pause, `<2 ms` UDS IPC + ring buffer + companion watchdog, 6-tier priority table 0–5, 11-state machine incl. fail-closed `BOOT` / `VIO_LOCAL_NAV` / dual-confirm latched `ESTOP`, monotonic heartbeat loss → `HOVER` → `RTH`, SHA-256 hash-chained `AuditRecord` ledger, `<20 ms` p99 preemption) |
| **`S4-T2`** | Pluggable, Sport-Ready, Wind-Decoupled Follow-Me Controller (`apps/drone_reel_me/follow_controller.py`) | **`Done`** | **5 / 5** | `TargetPoseProvider`, `SimGroundTruthProvider` (ENU→NED via `transforms.py`), 6-state Kalman filter in `WORLD_NED`, `casual`/`sport_action` PD/PID + feedforward, braking clamp, wind-decoupled ground vs airspeed reserve; verified on `walk_loop` (`p95 <= 0.8 m`), `sprint_and_stop` (`sport <= 0.8 m`, `casual <= 1.8 m`), and `sprint_bike_15mps` w/ `10 m/s` crosswind |
| **`S4-T3`** | Gate 1 Automated End-to-End Test (`tests/scenarios/test_gate1_follow.py`) | `In Review` | **3 / 4** | 5-min (`300 s`, 9,000 samples) closed-loop follow + mid-flight `MANUAL` takeover + sign-convention regression + JSON KPI artifact (`radial_error_p95_m <= 0.8`, `loop_jitter_p99_ms < 5`, `internal_preemption_p99_ms < 20`, `simulated_e2e_override_ms < 150`, `0` collisions, `0` alt violations, `0` audit drops) *(live Gazebo/PX4 SITL `park.sdf` run `S4-T3-ST1` pending Docker/GPU host)* |

### Sprint 4 Verification Snapshot
- `ruff check packages apps/drone_reel_me infra/ci tests sim` → **All checks passed**
- `check_import_boundaries.py` & `check_zero_hardcoding.py` → **OK**
- `mypy --strict --explicit-package-bases` (5 packages + `apps/drone_reel_me` + `infra/ci`) → **Success: no issues found in 32 source files**
- `codegen_contracts.py --check` & `check_protocol_compat.py` → **OK (18 artifacts, v1.1.0)**
- `pytest --cov-branch --cov-fail-under=90` → **`42 passed in 3.19 s · 96.60%` branch coverage** (`1806 stmts, 43 miss, 338 branch, 22 brpart`)

---

## Completed Sprints (`E1` & `E2`)
- **Sprint 3 (`b8fcac4`):** `drone-fc-bridge` + `drone-failsafe-monitor` (`100.00%` branch cov) — **`20 / 21`** Sub-tasks `Done` (`S3-T2-ST5` live PX4 SITL `SIGKILL` pending host)
- **Sprint 2 (`a831692`):** Digital-twin sim harness (`sim/`) — **`19 / 22`** Sub-tasks `Done` (`S2-T1-ST5`, `S2-T1-ST6`, `S2-T2-ST6` live Docker/Gazebo pending host)
- **Sprint 1 (`3871896`):** Monorepo CI, `drone-contracts` v1.1.0, Ed25519 `dynamic-config-loader`, TS/Zod codegen — **`31 / 31`** Sub-tasks `Done`
- **Sprint 0 (`6d33179`):** Gate 0 ADRs, feasibility, STPA/FMEA, DPDP/DGCA docs — **`15 / 18`** Sub-tasks `Done` (`2 In Review`, `1 Blocked - Sign-Off`)

---

## Up Next
- **Sprint 5 (`E3` — Phase 2 / Gate 2, 3 Stories):** Deterministic Safety Guardrails (`packages/drone-safety-guardrails/`): projected ENU/UTM 3D geofence & NFZs (`pyproj` + Shapely) + India DigitalSky/NOTAM/police-ban `AirspaceProvider`, kinematic/AGL/DEM + unified `energy_model.py` `GuardrailValidator`, and runtime manual clamper + A* NFZ-aware RTH planner!
- **Host Run Required to Close All 5 `E2` `In Review` Items:** Run `bash sim/scripts/launch_sim.sh --world park --profile micro_under_2kg --headless` on your WSL2/RTX 4070 machine to close `S2-T1-ST5`, `S2-T1-ST6`, `S2-T2-ST6`, `S3-T2-ST5`, and `S4-T3-ST1`.
