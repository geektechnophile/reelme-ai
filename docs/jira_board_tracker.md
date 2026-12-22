# Live Project Board Tracker (Synced with Jira & Linear CSVs)

> **Connector Note:** Arena does not offer a live Jira Cloud connector (`jira` = unsupported), so this file + the `Status` column in `docs/drone_reel_me_jira_backlog.csv` and `docs/drone_reel_me_linear_backlog.csv` serve as the **single source of truth in Git**, updated on every development commit and ready for CSV import/sync.

**Last Updated:** December 22, 2026  
**Active Branch:** `arena/6979dc52-reelme-ai`  
**Latest Sprint:** **Sprint 5 (`E3` — 15/15 Sub-tasks `Done`!)**  
**Overall Progress:** **115 / 315 Sub-tasks `Done`** · 7 `In Review` · 1 `Blocked - Sign-Off` · 192 `Backlog` *(Global 384 issues: 131 `Done`, 14 `In Review`, 4 `In Progress`, 1 `Blocked - Sign-Off`, 234 `Backlog`)*

---

## Global Epic Rollup (`E1`–`E8` · 384 Issues)

| Epic | Phase / Gate | Sprints | Status | Stories | Sub-tasks | Progress (Done / Total Sub-tasks) |
|---|---|---|---|---:|---:|---:|
| **`E1`** | Phase 0 — Gate 0 | S0 | `In Progress` | 4 | 18 | **15 / 18** *(human sign-off pending)* |
| **`E2`** | Phase 1 — Gate 1 | S1–S4 | `In Progress` | 17 | 90 | **85 / 90** *(0 Backlog! 5 In Review awaiting Docker/PX4 host)* |
| **`E3`** | Phase 2 — Gate 2 | S5–S8 | **`In Progress`** | 16 | 84 | **15 / 84** *(S5: 15/15 Done!)* |
| **`E4`** | Phase 3 — Gate 3 | S9–S11 | `Backlog` | 7 | 34 | 0 / 34 |
| **`E5`** | Phase 4 — Gate 4 | S12–S14 | `Backlog` | 12 | 61 | 0 / 61 |
| **`E6`** | Phase 5 — Gate 5 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **`E7`** | Phase 5B — Gate 5B | S15 | `Backlog` | 1 | 6 | 0 / 6 |
| **`E8`** | Phase 6 — Gate 6 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **Total** | **8 Gates** | **16 Sprints** | — | **61** | **315** | **115 / 315** |

---

## Sprint 5 Board (`E3` — Deterministic Safety Guardrails, 3D Geofence & Live Airspace Engine)

| Key | Story | Status | Sub-tasks Done | Deliverable(s) & Verification |
|---|---|---|---:|---|
| **`S5-T1`** | Projected 3D Geofence, NFZ & Live Airspace Adapter (`geofence.py`) | **`Done`** | **6 / 6** | `EnuProjector` (`pyproj` AEQD `<0.05 m` over 5 km vs WGS84 geodesic), `validate_and_repair_polygon` (CCW winding, holes, self-intersection repair), 3D prisms & cylinders (`<1 ms`/check), `DigitalSkyProvider` / `TfrNotamProvider` / `LocalPoliceBanProvider`, signed TTL + grace `AirspaceCache` (fail-closed stale/unsigned), VLOS & `CROWD_DENSE` waiver check |
| **`S5-T2`** | Kinematic Envelope, AGL Terrain & Unified Energy Validator (`validator.py`) | **`Done`** | **5 / 5** | `DemProvider` (`ConstantDem`, `SlopedPlaneDem`) + rangefinder fusion, wind-/mass-adjusted `braking_distance_m` + exact quadratic `solve_max_safe_speed_mps`, shared Sprint 3 `energy_model.py` (`rth_reserve_wh` exact parity), `GuardrailDecision` + `Violation` list + `user_message`; **44 deterministic boundary cases** (`100.00%` branch cov on `validator.py`!) |
| **`S5-T3`** | Runtime Manual Clamper & NFZ-Aware RTH Planner (`manual_clamp.py`) | **`Done`** | **4 / 4** | Smooth velocity-component deceleration into concave/hole/3D NFZ walls (retreat/parallel preserved), AGL floor & ceiling clamp (`WORLD_NED` & `WORLD_ENU`), dual-confirmed `ESTOP` bypass invariant, deterministic 2D grid A\* NFZ detour + vertical climb-over bypass |

### Sprint 5 Verification Snapshot
- `ruff check packages apps/drone_reel_me infra/ci tests sim` → **All checks passed**
- `check_import_boundaries.py` & `check_zero_hardcoding.py` → **OK**
- `mypy --strict --explicit-package-bases` (6 packages + `apps/drone_reel_me` + `infra/ci`) → **Success: no issues found in 36 source files**
- `codegen_contracts.py --check` & `check_protocol_compat.py` → **OK (18 artifacts, v1.1.0)**
- `pytest --cov-branch --cov-fail-under=90` → **`80 passed in 3.45 s · 96.78%` branch coverage** (`2323 stmts, 54 miss, 474 branch, 28 brpart`; `validator.py` `100.00%`, `drone-contracts` `100.00%`, `drone-failsafe-monitor` `100.00%`, `geofence.py` `96%`, `manual_clamp.py` `96%`)

---

## Completed Sprints (`E1` & `E2`)
- **Sprint 4 (`c544fca`):** Isolated `drone-control-arbiter`, 6-state Kalman `FollowController`, Gate 1 KPI scenario — **`15 / 16`** Sub-tasks `Done` (`S4-T3-ST1` live SITL pending host)
- **Sprint 3 (`b8fcac4`):** `drone-fc-bridge` + `drone-failsafe-monitor` (`100.00%` branch cov) — **`20 / 21`** Sub-tasks `Done` (`S3-T2-ST5` live SITL pending host)
- **Sprint 2 (`a831692`):** Digital-twin sim harness (`sim/`) — **`19 / 22`** Sub-tasks `Done` (`S2-T1-ST5/ST6`, `S2-T2-ST6` pending host)
- **Sprint 1 (`3871896`):** Monorepo CI, `drone-contracts` v1.1.0, Ed25519 `dynamic-config-loader`, TS/Zod codegen — **`31 / 31`** Sub-tasks `Done`
- **Sprint 0 (`6d33179`):** Gate 0 ADRs, feasibility, STPA/FMEA, DPDP/DGCA docs — **`15 / 18`** Sub-tasks `Done` (`2 In Review`, `1 Blocked - Sign-Off`)

---

## Up Next
- **Sprint 6 (`E3` — Parameterized Flight Skill Library, 3 Stories):** `packages/flight-skill-library/` (`BaseSkill[ParamsT]`, signed-allowlist `SkillRegistry`, 6 jerk-bounded MVP cinematic reel skills incl. `return_to_home` calling Sprint 5's `NfzAwareRthPlanner`, and feature-flagged enterprise `grid_scan` / `helical_inspect` / `SwarmDeconflictionService` 4D `AirspaceSlotReservation` pack!).
- **Host Run Required to Close All 5 `E2` `In Review` Items:** `bash sim/scripts/launch_sim.sh --world park --profile micro_under_2kg --headless` on your WSL2/RTX 4070 machine.
