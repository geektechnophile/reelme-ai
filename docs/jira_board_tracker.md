# Live Project Board Tracker (Synced with Jira & Linear CSVs)

> **Connector Note:** Arena does not offer a live Jira Cloud connector (`jira` = unsupported), so this file + the `Status` column in `docs/drone_reel_me_jira_backlog.csv` and `docs/drone_reel_me_linear_backlog.csv` serve as the **single source of truth in Git**, updated on every development commit and ready for CSV import/sync.

**Last Updated:** December 22, 2026  
**Active Branch:** `arena/6979dc52-reelme-ai`  
**Latest Batch:** **Sprints 6, 7 & 8 (`E3` — Phase 2 / Gate 2: `66/69` new Sub-tasks `Done`, `3` real-device checks `In Review` · `0` Backlog left across `E1`–`E3`!)**  
**Overall Progress:** **181 / 315 Sub-tasks `Done`** · 10 `In Review` · 1 `Blocked - Sign-Off` · 123 `Backlog` *(Global 384 issues: 207 `Done`, 20 `In Review`, 4 `In Progress`, 1 `Blocked - Sign-Off`, 152 `Backlog`)*

---

## Global Epic Rollup (`E1`–`E8` · 384 Issues)

| Epic | Phase / Gate | Sprints | Status | Stories | Sub-tasks | Progress (Done / Total Sub-tasks) |
|---|---|---|---|---:|---:|---:|
| **`E1`** | Phase 0 — Gate 0 | S0 | `In Progress` | 4 | 18 | **15 / 18** *(human sign-off pending)* |
| **`E2`** | Phase 1 — Gate 1 | S1–S4 | `In Progress` | 17 | 90 | **85 / 90** *(0 Backlog! 5 In Review awaiting Docker/PX4 host)* |
| **`E3`** | Phase 2 — Gate 2 | S5–S8 | **`In Progress`** | 16 | 84 | **81 / 84** *(0 Backlog! 3 In Review awaiting real phones/BT earbud)* |
| **`E4`** | Phase 3 — Gate 3 | S9–S11 | `Backlog` | 7 | 34 | 0 / 34 |
| **`E5`** | Phase 4 — Gate 4 | S12–S14 | `Backlog` | 12 | 61 | 0 / 61 |
| **`E6`** | Phase 5 — Gate 5 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **`E7`** | Phase 5B — Gate 5B | S15 | `Backlog` | 1 | 6 | 0 / 6 |
| **`E8`** | Phase 6 — Gate 6 | S15 | `Backlog` | 2 | 11 | 0 / 11 |
| **Total** | **8 Gates** | **16 Sprints** | — | **61** | **315** | **181 / 315** |

---

## Sprints 6, 7 & 8 Board (`E3` — Skills, Agentic AI Director & Hardened Cockpit / Gate 2)

| Sprint / Key | Story | Status | Sub-tasks Done | Deliverable(s) & Verification |
|---|---|---|---:|---|
| **S6 `S6-T1`** | Typed `BaseSkill[ParamsT]`, Signed-Allowlist `SkillRegistry` & Hooks | **`Done`** | **5 / 5** | `packages/flight-skill-library/src/flight_skill_library/base.py` (allowlist signature check, unlisted plugin security alert, entry-point filter, strict JSON Schema export, pause/resume/skip/abort salvage bookmarks) |
| **S6 `S6-T2`** | 6 Jerk-Bounded MVP Cinematic Reel Skills | **`Done`** | **6 / 6** | `cinematic.py` (`follow_behind`, `orbit_subject`, `climb_reveal`, `dolly_pullback`, `hold_position`, `return_to_home` invoking Sprint 5 `NfzAwareRthPlanner`) |
| **S6 `S6-T3`** | Enterprise Skills & 4D `SwarmDeconflictionService` (`BR-32`) | **`Done`** | **4 / 4** | `enterprise.py` (`enterprise_skills` / `enterprise_fleet` disabled by default for `CREATOR_PRO`; non-overlapping 4D `AirspaceSlotReservation` under `ENTERPRISE`) |
| **S7 `S7-T1`** | Prompt-to-Plan Agent w/ `PIIScrubber`, Budgets & Circuit Breaker | **`Done`** | **6 / 6** | `packages/agentic-flight-director/src/agentic_flight_director/planner.py` (GPS→local `(dx, dy)`, outbound PII spy verified, 1 schema-repair retry → `hold_position`, tenant token/rate limiter, circuit breaker, zero hardcoded model names!) |
| **S7 `S7-T2`** | Guardrail Negotiation Loop & Immutable Decision Audit | **`Done`** | **4 / 4** | `negotiator.py` (100% routed through `GuardrailValidator`, zero policy mutation, SHA-256 hash-chained `AuditRecord`, 30 s hanging LLM has zero impact on 50 Hz `ControlArbiter`) |
| **S7 `S7-T3`** | 56-Case Adversarial Prompt, Indirect Injection & Exfil Red-Team Suite | **`Done`** | **5 / 5** | `tests/scenarios/test_adversarial_prompts.py` (14 direct unsafe + 14 jailbreaks + 14 exfiltration probes + 14 indirect OCR/caption/preset injections — **56/56 blocked**, 0 leaks, 0 policy mutations!) |
| **S7 `S7-T4`** | Closed-Loop Aesthetic Re-Planning, Enum Triggers & Style Memory (`BR-29`) | **`Done`** | **5 / 5** | `adaptive.py` (backlight azimuth flip + obstacle squeeze tighten, all deltas guardrail-validated, declarative enum triggers, 1-turn Q&A, DPDP-erasable Layer 5 `CreatorStyleProfile`) |
| **S8 `S8-T1`** | Hardened FastAPI `/v1/` Gateway (`services/gateway/`) | **`Done`** | **7 / 7** | `app.py`, `auth.py` (HS256 JWT/RBAC, exclusive single-pilot lease mutex + supervisor force-takeover, monotonic `seq_num` + nonce replay rejection, rate limit, `WSS /v1/ws/control`, `/telemetry`, REST endpoints) |
| **S8 `S8-T2`** | WebRTC Live Video Preview & Signaling Service | `In Review` | **4 / 5** | `webrtc/signaling.py` + `apps/operator-pwa/src/video/webrtcClient.ts` (SDP/ICE `WSS /v1/ws/signaling`, `coturn` env config, 500–4000 kbps ladder, JPEG fallback; *real-phone `<200 ms` LAN test `S8-T2-ST5` pending device*) |
| **S8 `S8-T3`** | Dual Joystick Cockpit, Tap-to-Select & Mobile Safety UX | `In Review` | **5 / 6** | `apps/operator-pwa/src/manual_pad/joystick.ts` + `manifest.webmanifest` (deadzone, OS/call interruption zeroing, 2 s hold+slide `MOTOR-CUT E-STOP`, color-blind RF badge, tap-to-select ambiguity, Wake Lock check; *real Android/iOS UX check `S8-T3-ST6` pending device*) |
| **S8 `S8-T4`** | Software-Enforced Pre-Flight Go/No-Go Gate & Mid-Flight Controls | **`Done`** | **6 / 6** | `services/gateway/preflight.py` + `apps/operator-pwa/src/preflight_gate/gate.ts` (server-side `arm()` block, Mode A/B checks, smart `GREEN` / `FIX_1_ITEM` / `NO_GO` card, Pause/Skip/Retry/Stop/Abort-Salvage controls) |
| **S8 `S8-T5`** | Agent Chat, Hands-Free Earbud Voice (iOS Fallback) & Telemetry HUD | `In Review` | **4 / 5** | `apps/operator-pwa/src/agent_chat/voice.ts` + `telemetry_hud/hudModel.ts` (BT earbud wake-word parser, iOS/offline Whisper fallback selector, color-blind-safe icon-shape HUD; *real phone + BT earbud Gate 2 test `S8-T5-ST5` pending device*) |
| **S8 `S8-T6`** | Non-Developer Policy Studio UI & API (`BR-31`) | **`Done`** | **5 / 5** | `services/cloud-api/admin/policies/service.py` + `apps/policy-studio/src/policyStudio.ts` (YAML/JSON parse, Layer 1 lock diff blocker, dry-run preview, Ed25519 signing verified via `dynamic_config_loader`, version history & rollback) |

### Verification Snapshot (Sprints 6, 7 & 8)
- `ruff check packages apps/drone_reel_me services infra/ci tests sim` → **All checks passed**
- `check_import_boundaries.py` & `check_zero_hardcoding.py` → **OK** *(AST gate caught & removed 2 stub model strings in `planner.py`!)*
- `mypy --strict --explicit-package-bases` (**52 source files**, 8 packages + `apps/drone_reel_me` + `services` + `infra/ci`) → **Success: no issues found**
- `codegen_contracts.py --check` & `check_protocol_compat.py` → **OK (18 artifacts, v1.1.0)**
- `pytest --cov-branch --cov-fail-under=90` → **`143 passed in 4.26 s · 95.87%` branch coverage** (`3076 stmts, 87 miss, 606 branch, 55 brpart`; incl. 56/56 red-team injection tests + `gc.collect()` moved outside preemption timing in `arbiter.py`)
- `apps/operator-pwa` (`eslint` + `tsc --noEmit` + `vitest run`) → **`2 test files, 8 tests passed in 510 ms`**

---

## Earlier Sprints (`E1`–`E3`)
- **Sprint 5 (`9446a9a`):** `drone-safety-guardrails` (projected 3D geofence, live airspace cache, unified validator, manual clamp, A\* RTH) — **`15 / 15` Done**
- **Sprint 4 (`c544fca`):** `drone-control-arbiter`, `FollowController`, Gate 1 KPI scenario — **`15 / 16` Done** (`S4-T3-ST1` SITL host pending)
- **Sprint 3 (`b8fcac4`):** `drone-fc-bridge` + `drone-failsafe-monitor` (`100%` branch cov) — **`20 / 21` Done** (`S3-T2-ST5` SITL host pending)
- **Sprint 2 (`a831692`):** Digital-twin sim harness (`sim/`) — **`19 / 22` Done** (`S2-T1-ST5/ST6`, `S2-T2-ST6` host pending)
- **Sprint 1 (`3871896`):** Monorepo CI, `drone-contracts` v1.1.0, Ed25519 `dynamic-config-loader`, TS/Zod codegen — **`31 / 31` Done**
- **Sprint 0 (`6d33179`):** Gate 0 ADRs, feasibility, STPA/FMEA, DPDP/DGCA docs — **`15 / 18` Done** (`2 In Review`, `1 Blocked - Sign-Off`)

---

## Up Next
- **Phase 3 (`E4` — Sprints 9, 10 & 11 · Gate 3, 34 Sub-tasks):**
  - **S9:** `packages/drone-obstacle-avoid` (hybrid 3D VFH/VO + thin-wire mitigation + GPS-denied `VIO_LOCAL_NAV` breadcrumb backtrack) & `packages/scene-env-classifier` (tighten-only Layer 3 + acoustic quiet profile).
  - **S10:** Synchronized 6-face cubemap rig + `packages/video-360-stitcher` (compositor, NVENC/CPU `EncoderAdapter`, dual-fisheye adapter).
  - **S11:** `packages/mission-bundle-sdk` (crash-safe fMP4/WAL segmented recorder + `SIGKILL` recovery + `<30 ms` sync + resumable S3 multipart uploader).
- **Pending Host / Device Runs (10 total `In Review`):**
  - Docker/PX4/Gazebo host: `S2-T1-ST5`, `S2-T1-ST6`, `S2-T2-ST6`, `S3-T2-ST5`, `S4-T3-ST1`
  - Physical Android/iOS phones + BT earbud: `S8-T2-ST5`, `S8-T3-ST6`, `S8-T5-ST5`
  - Gate 0 human sign-offs/bench: `S0-T2-ST4`, `S0-T4-ST2` (+ `S0-T4-ST5` `Blocked - Sign-Off`)
