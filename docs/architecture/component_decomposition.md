# ReelMe — 88-component decomposition

**Status:** authoritative. This table used to exist only in review chat; it now lives in the
repository so the extraction roadmap (which components are reusable, which are domain-coupled)
is reviewable in a pull request and gated by CI.

**How to read it**

| Column | Meaning |
| --- | --- |
| `C##` | Stable component id. Never renumbered; a retired component stays and is marked retired. |
| Layer/Type | `PKG` = installable Python package · `SVC` = deployable service · `PWA` = browser module · `INF` = infrastructure/CI · `SIM` = simulation harness · `DOC` = documentation/process artefact. |
| Feature & Responsibility | The behaviour it owns, in one line. |
| Reusable | `Yes` = zero domain imports, candidate/current member of `regulated-robotics-reliability-kit` (or another generic package). `No` = domain-coupled by design. |
| Rationale & Dependencies | Why it sits where it sits, and what it may import. |

**Extraction state (v0.1.0 of the kit):** `regulated-robotics-reliability-kit` currently ships
**32 of the 33 `Reusable = Yes` components are in the kit**, plus C85's boundary gate (the
repo-specific CI gates stay in the repo). The 32: C06, C07, C08, C15, C18, C24, C27, C28, C29,
C30, C31, C33, C34, C36, C37, C40, C41, C45, C46, C47, C48, C49, C50, C51, C52–C57, C83, C86
(`packages/reliability-kit/`, module→component map in its README). C05 contributes its
arbitration core. Rows marked *In kit* carry the module path.

Thirteen rows moved `Yes → Partial` across batches 2–5 (C01, C02, C03, C04, C05, C10, C14, C19,
C20, C39, C43, C44, C80). Each was counted as an extraction target but *is* this product's schema, its
generated artifacts, its bundle format, its config document, its FC double, or (C05) a mode state
machine whose transitions encode this aircraft's safety argument. Reclassifying them is the
correction, not the shortcut: the "reusable backlog" number now means something.

**C05 was extracted the slow way, and the slowness paid.** The plan was: characterise tier
precedence with order-permutation tests against the *current* code, then move the mechanism, then
require the same tests to pass unchanged. The characterisation run failed — `SKILL_RUNNER` and
`AGENT_CHOREOGRAPHY` both map to tier 4, so two commands differing only in source, priority and
seq fell back to `min()` over an unordered list, i.e. **the selected command depended on the order
the input tuple happened to be built in**. A nondeterministic winner in the command path is not a
refactor risk, it is a defect, so the extraction added an explicit source-name tie-break
(`select_highest_priority(..., tie_break_of=...)`) making selection a total order, and the
permutation test now asserts one winner across every ordering. Everything else — TTL/future/frame
admissibility, tier order, dual-confirmation — moved unchanged.
The boundary gate (`infra/ci/check_kit_boundaries.py`) keeps the kit clean as each row lands, and
compatibility shims keep in-repo imports working during every move.

**Batch log**

| Batch | Components | Landed as |
| --- | --- | --- |
| 1 | C34, C36, C37, C40, C41, C45, C46, C47, C48, C51 | `kit/media/*`, `kit/privacy/*`, `kit/storage/uploader.py`, `kit/settings.py` + shims in `video_360_stitcher`, `privacy_compliance`, `ai_reframe_engine`, `mission_bundle_sdk` |
| 2 | C15, C24, C33, C49, C86 + Ed25519 verifier | `kit/geometry/frames.py`, `kit/plugins.py`, `kit/media/actions.py`, `kit/audit.py`, `kit/ota.py`, `kit/crypto/signing.py` + enum adapters left in `drone_fc_bridge`, `flight_skill_library`, `vision_subject_tracker`, `drone_control_arbiter` and `infra/ota` |
| 2 (reclassified) | C01, C02, C43, C44, C80 | `Yes → Partial`: domain schema / generated artifacts, not kit material |
| 3 | C18, C28, C29, C30, C31 | `kit/conformance.py`, `kit/navigation/vio.py`, `kit/classification/scene_env.py`, `kit/tracking/{tracker360,reid}.py` + adapters in `drone_fc_bridge`, `drone_obstacle_avoid`, `scene_env_classifier`, `vision_subject_tracker` |
| 3 (reclassified) | C14, C19, C20, C39 | `Yes → Partial`: FC double, bundle format, preset data |
| 3 (deferred) | C27 | Replanner is ~400 lines of pure geometry and *is* extractable; it needs the same config/command seam C28 just got, and rushing a 400-line control-path move in the same batch as four other moves is how regressions ship. Batch 4, alone. |
| 4 | C06, C07, C27, C83 | `kit/ipc.py`, `kit/safety/hysteresis.py`, `kit/planning/replanner.py`, `kit/chaos/netem.py` + adapters in `drone_control_arbiter`, `drone_failsafe_monitor`, `drone_obstacle_avoid`, `sim` |
| 4 (reclassified) | C03, C04 | `Yes → Partial`: policy/config *document* schemas (the crypto is already in the kit) |
| 5 | C05 (mechanism) | `kit/arbitration/priority.py` — freshness, total-order selection, dual confirmation. Characterising first found an order-dependent selection bug, now fixed and regression-tested. The 11-state machine deliberately stays in `drone_control_arbiter`. |
| 5 (reclassified) | C10 | `Yes → Partial`: `DroneAdapter` is a 70-line ABC whose every signature is contract-typed; the reusable seam (conformance + boundary gates) is already in the kit |
| done | — | Kit extraction complete: every `Reusable = Yes` row is resolved (in kit, or reclassified with a stated reason). |

---

| ID | Component | Layer/Type | Feature & Responsibility | Reusable | Rationale & Dependencies |
| --- | --- | --- | --- | --- | --- |
| C01 | contracts-schema-sdk | PKG | Frozen Pydantic contracts + JSON Schema for every cross-process payload (bundle, telemetry, skills, preflight, audit) | Partial | Root of the dependency graph; must never import a service. `drone_contracts` (Domain schema by definition — the *pattern* (frozen pydantic contracts + JSON Schema) is reusable, the payloads are not)
| C02 | contract-codegen | INF | Emits TS types + Zod validators from the JSON Schemas; `--check` fails on drift | Partial | Keeps PWA and Python on one contract. Depends on C01 only (Codegen pipeline is reusable; it emits this repo's contracts)
| C03 | config-signing | PKG | Signed dynamic config: signature verify, staged rollout, kill-switch | Partial | Generic "signed config" primitive. `dynamic_config_loader` (The Ed25519 verifier **is** in the kit (C86 row); what remains is the config *document* — `SafetyProfile`/`SafetyProfilePatch`/`ConfigBundle` schemas plus staged rollout. Those are this platform's policy schema)
| C04 | policy-merge-engine | PKG | Three-layer safety policy merge with hard Layer-1 ceilings | Partial | Pure set logic over typed policy; no drone IO. `drone_safety_guardrails` (The merge is 'pure set logic' only because `SafetyProfile` is a fixed field set; a generic merge would just be `dict.update` with a redundant abstraction)
| C05 | control-arbiter | PKG | 6-tier priority multiplexer + 11-state control machine | Partial | Deterministic, IO-free state machine; runs inside C06 — **In kit** (`arbitration.priority`: freshness, total-order tier selection, dual confirmation) as `_pick_highest_priority_cmd`/`_dual_estop_confirmed`; the 11-state machine stays in `drone_control_arbiter` because each transition encodes this aircraft's mode semantics and safety argument) |
| C06 | arbiter-ipc | PKG | UDS command channel, ring buffers, companion watchdog | Yes | The transport the kernel and companion share; no domain types — **In kit** (`ipc`) |
| C07 | failsafe-monitor | PKG | Battery/GPS/link/VIO threshold evaluation & RTH triggers | Yes | Threshold logic on telemetry contracts only — **In kit** (`safety.hysteresis`); telemetry thresholds stay in `drone_failsafe_monitor` |
| C08 | energy-model | PKG | RTH energy budget with wind + cold-temperature penalties | Yes | **In kit** (`reliability_kit.physics.energy`) |
| C09 | geofence-rth | PKG | PostGIS-backed geofence, NFZ-aware RTH planning | No | Encodes Indian airspace/NFZ policy and geometry conventions |
| C10 | fc-bridge-core | PKG | `DroneAdapter` protocol, frame checks, adapter conformance harness hooks | Partial | Vendor-neutral seam; adapters C11–C14 plug in — the *seam* is real and now realised by C18's harness in the kit; but every method signature is typed with this repo's `VelocityCommand`/`TelemetryFrame`/`CoordinateFrame`, so generic-ising a 70-line ABC with no second consumer would be an abstraction, not a reuse |
| C11 | mavsdk-live-adapter | PKG | MAVSDK transport for real ArduPilot/PX4 links | No | Vendor SDK surface + link specifics |
| C12 | ardupilot-adapter | PKG | ArduCopter dialect/mode mapping, RC override state | No | Vendor dialect table |
| C13 | dji-adapter | PKG | DJI PSDK adapter (ENU control frame) | No | Vendor dialect table |
| C14 | mock-adapter | PKG | Deterministic in-memory adapter for sim/CI | Partial | Used by every scenario test; no hardware (This repo's in-memory FC double: it fabricates `TelemetryFrame`/`VelocityCommand`, so it is contract-shaped by definition)
| C15 | fc-frame-transforms | PKG | NED/ENU conversion, unit and yaw-rate normalisation | Yes | Pure math over contracts — **In kit** (`geometry.frames`) + enum adapter in `drone_fc_bridge` |
| C16 | manual-clamp | PKG | Joystick input clamping to policy envelope | No | Coupled to cockpit stick semantics |
| C17 | nfz-aware-rth | PKG | RTH path that avoids notified zones | No | Depends on C09 airspace data |
| C18 | adapter-conformance-harness | INF | Runs every adapter against the same behaviour contract | Yes | The reason a vendor adapter cannot silently regress — **In kit** (`conformance.ConformanceHarness`); repo suite now runs through it |
| C19 | mission-bundle-sdk | PKG | Bundle record/load/sign/verify and manifest validation | Partial | Bundle is a data format, not a drone behaviour. `mission_bundle_sdk` (Bundle record/load is the *format* (C43/C44) plus signing (already in the kit); the schema itself is domain data)
| C20 | bundle-manifest | PKG | Manifest schema, segment index, integrity digests | Partial | Contract-level artefact; used by C43–C45 (Manifest schema + segment index describe this bundle format, not a reusable primitive)
| C21 | mission-planner | PKG | Waypoint/segment planning for a capture session | No | Encodes shot grammar |
| C22 | guardrail-negotiator | PKG | Negotiates requested manoeuvres down to the allowed envelope | No | Policy language is domain policy |
| C23 | adaptive-director | PKG | Closed-loop scene evaluation → replan decisions | No | Depends on C29/C30 and shot grammar |
| C24 | skill-registry | PKG | Signed-allowlist registry + entry-point discovery for skills | Yes | Generic plugin registry with allowlist security model — **In kit** (`plugins`) + `skill_id` adapter in `flight_skill_library` |
| C25 | cinematic-skill-pack | PKG | Six MVP manoeuvres (orbit, follow, climb, dolly, hold, RTH) | No | Shot grammar is the product |
| C26 | enterprise-skill-constructs | PKG | Grid scan + helical inspect skills (feature-flagged) | No | Enterprise manoeuvre semantics; still generic execution via C24 |
| C27 | obstacle-replanner | PKG | Depth/point-cloud obstacle avoidance and replanning | Yes | Geometry + control only; no scene semantics — **In kit** (`planning.replanner`); `AvoidanceConfig`/`CommandSource` adapter in `drone_obstacle_avoid` |
| C28 | vio-nav | PKG | Visual-inertial local navigation with confidence gating | Yes | Navigation primitive; consumes telemetry contracts — **In kit** (`navigation.vio`) + `AvoidanceConfig`/`ArbiterMode` adapter in `drone_obstacle_avoid` |
| C29 | scene-env-classifier | PKG | Scene/environment classification with pluggable backends | Yes | Protocol-based; domain thresholds live in config — **In kit** (`classification.scene_env` + `scene_tightening`); patch builder stays with the profile |
| C30 | tracker-360 | PKG | Subject tracking across 360 frames | Yes | Tracking maths; subject identity is C31 — **In kit** (`tracking.tracker360`) + `SubjectClass` adapter in `vision_subject_tracker` |
| C31 | ephemeral-reid | PKG | Short-lived re-identification without persistent biometrics | Yes | Generic privacy-preserving similarity; no DPDP policy — **In kit** (`tracking.reid`) |
| C32 | vision-subject-selection | PKG | Operator subject selection + hysteresis | No | Product interaction semantics |
| C33 | action-event-detector | PKG | Detects action peaks used for cut points | Yes | Signal processing over pose/telemetry — **In kit** (`media.actions`) + enum adapter in `vision_subject_tracker` |
| C34 | cubemap-compositor | PKG | Cubemap → equirect compositing primitives | Yes | Pure image maths — **In kit** (`media.cubemap`) |
| C35 | fisheye-adapter | PKG | Fisheye lens model / dewarp for specific optics | No | Hardware-specific calibration |
| C36 | encoder-adapters | PKG | NVENC / x264 / cloud-offload encoder selection | Yes | Capability-based selection, no product logic — **In kit** (`media.encoders`) |
| C37 | ffmpeg-media-pipeline | PKG | Exact ffmpeg/ffprobe command construction and verification | Yes | Media engineering; no product presets — **In kit** (`media.ffmpeg`) |
| C38 | reframer | PKG | Subject-aware reframing decisions (crop/keyframe choice) | No | Product framing taste |
| C39 | preset-library | PKG | Versioned export presets (speed, safe zones, audio bed rules) | Partial | Data-driven presets; no code coupling (Preset YAML **is** the product's shot grammar; the kit already owns the loader/models it feeds (C40))
| C40 | export-spec-exporter | PKG | Platform export specs (codec, bitrate ladder, aspect) | Yes | Spec tables change independently of product logic — **In kit** (`media.export_specs`); preset/matrix data stays in `ai_reframe_engine` |
| C41 | polish-engine | PKG | Colour/LUT, loudness-normalisation and stabilisation polish | Yes | Media maths — **In kit** (`media.polish`) |
| C42 | beat-director | PKG | Beat detection → cut timing | No | Music/edit taste is product |
| C43 | bundle-recorder | PKG | Streams capture into a signed bundle while recording | Partial | Format writer; no product grammar (Bundle **format** is domain data; the streaming/checksum mechanics sit in C45)
| C44 | bundle-loader | PKG | Verified streaming read of a bundle | Partial | Format reader (Same format as C43 — reader cannot be domain-free)
| C45 | bundle-uploader | PKG | Resumable, checksum-verified bundle upload | Yes | Transport only; storage policy stays in services — **In kit** (`storage.uploader`) |
| C46 | frame-redactor | PKG | Face/plate redaction with pluggable detector + recall harness | Yes | Detector is a Protocol; DPDP policy lives in C47 — **In kit** (`media.redact` + `media.detector`) |
| C47 | consent-ledger | PKG | Consent capture, versioning and revocation state | Yes | Generic consent state machine; jurisdiction rules externalised — **In kit** (`privacy.consent`) |
| C48 | cascading-erasure | PKG | Erasure fan-out across bundle, derived reels and caches | Yes | Generic cascade with pluggable targets — **In kit** (`privacy.erasure`) |
| C49 | black-box-ledger | PKG | Append-only hash-chained audit ledger | Yes | Cryptographic audit primitive — **In kit** (`audit.HashChainLedger`) + record adapter in `drone_control_arbiter` |
| C50 | telemetry-bridge (OTel) | PKG | Native OpenTelemetry SDK bridge, W3C propagation, RED metrics | Yes | **In kit** (`reliability_kit.otel`) |
| C51 | settings-validator | PKG | Typed startup configuration validation with actionable errors | Yes | **In kit** (`settings.EnvReader`); services keep their own field set |
| C52 | bounded-containers | PKG | Bounded dict/list/set + TTL map (no unbounded growth) | Yes | **In kit** (`reliability_kit.bounded`) |
| C53 | structured-logging | PKG | JSON logs with PII/secret redaction and correlation ids | Yes | **In kit** (`reliability_kit.logging`) |
| C54 | problem-details-errors | PKG | RFC 9457 problem documents, sanitised 5xx, exception handlers | Yes | **In kit** (`reliability_kit.errors`) |
| C55 | metrics-registry | PKG | Prometheus-family registry with fixed metric names | Yes | **In kit** (`reliability_kit.metrics`) |
| C56 | request-middleware | PKG | Correlation ids, timeouts, rate limiting, access logs | Yes | **In kit** (`reliability_kit.middleware`) |
| C57 | upstream-http-client | PKG | Pooled HTTP client with retries, jitter and circuit breaker | Yes | **In kit** (`reliability_kit.http`) |
| C58 | gateway-metrics | SVC | Gateway-specific metric families (leases, preflight, arm) | No | Product counters |
| C59 | gateway-control-routes | SVC | `/v1/arm`, `/v1/control`, lease and replay enforcement | No | Product API surface |
| C60 | gateway-agent-routes | SVC | `/v1/agent/*`, plan control, prompt budgets | No | Product API surface |
| C61 | gateway-capture-routes | SVC | `/v1/preflight/*`, `/v1/subject/*`, telemetry stream | No | Product API surface |
| C62 | webrtc-signaling-hub | SVC | Session-scoped offer/answer/ICE relay with auth | No | Ties signalling to control leases |
| C63 | pwa-preflight-gate | PWA | Blocking-item summary card and arm gating | No | Operator UX |
| C64 | pwa-manual-pad | PWA | Mode-2 joystick, guarded E-STOP, heartbeat | No | Operator UX |
| C65 | companion-runtime | SVC | Wires planner, skills, tracker and telemetry into one runtime | No | Composition root for the aircraft side |
| C66 | companion-telemetry | SVC | Telemetry fan-out, staleness tracking, HUD snapshots | No | Product state |
| C67 | companion-config | SVC | Signed-config application and hot reload | No | Product config surface |
| C68 | planner-integration | SVC | Prompt → plan → guardrail negotiation loop | No | LLM product behaviour |
| C69 | stt-client | SVC | Speech-to-text upstream client with timeout/circuit breaker | No | Vendor + product grammar |
| C70 | voice-pipeline | PWA | Wake word, STT engine choice, TTS reply handling | No | Browser/UX semantics |
| C71 | agent-chat-ui | PWA | Chat transcript, message states, guardrail surfacing | No | Operator UX |
| C72 | fleet-ops-service | SVC | Drone lifecycle, maintenance blockers, refund/credit ops | No | Operational policy |
| C73 | policy-studio-service | SVC | Layer-1 ceilings diff, Ed25519 signing of org policies | No | Governance product |
| C74 | db-migrations | SVC | Postgres/PostGIS schema + enforced RLS policies | No | Schema is product data model |
| C75 | pwa-shell | PWA | App shell, routing, service-worker registration | No | Product UX |
| C76 | pwa-review-export | PWA | Draft review, edit-and-publish, platform hand-off | No | Product UX |
| C77 | pwa-hud | PWA | Telemetry HUD badges, colour-blind safe palette | No | Product UX |
| C78 | pwa-service-worker | PWA | Offline cache + background sync policy | No | Product UX |
| C79 | policy-studio-ui | PWA | Policy editor, diff view, approval flow | No | Governance UX |
| C80 | pwa-contracts-client | PWA | Generated Zod validators shared with the gateway | Partial | Generated from C01/C02; no product logic (Generated artifact of C01/C02, published to the PWA — nothing generic to move)
| C81 | observability-stack | INF | Prometheus/Grafana provisioning and dashboards | No | Deployment-specific |
| C82 | dev-compose-stack | INF | Local sim + services compose topology | No | Developer convenience |
| C83 | chaos-fault-injector | SIM | Deterministic netem/fault injection for safety scenarios | Yes | Generic fault injection harness — **In kit** (`chaos.netem`); `sim/netem.py` is a shim |
| C84 | sim-rig-assets | SIM | Gazebo worlds, models, ros_gz bridge config | No | Environment-specific assets |
| C85 | ci-quality-gates | INF | Boundary, kit, RLS, IaC, codegen, compose-digest, soak gates | Yes | **Partial in kit** (kit boundary gate); rest is repo CI |
| C86 | ota-ab-updater | PKG | Signed OTA update with staged A/B rollout and rollback | Yes | Update mechanics with signature verification — **In kit** (`ota` + `crypto.signing`) + key-provider wiring in `infra/ota` |
| C87 | docs-set | DOC | BRD/HLD/LLD, ADRs, safety case, setup guide | No | Product/regulatory narrative |
| C88 | sprint-artefacts | DOC | Backlog CSVs, sprint board, traceability matrix | No | Process artefacts |

---

## Extraction note: contract-typed components

The next batch is not mechanical. C01/C02/C15/C43/C44/C49/C80 legitimately speak
`drone_contracts` types, and the kit may not depend on that package. Each therefore extracts as
**mechanism + adapter**: the kit gets the generic engine (e.g. a hash-chain ledger over opaque
payloads, a signed-manifest verifier over bytes), and the owning package keeps a thin
contract-typed wrapper. That keeps the kit domain-free without forking behaviour.

## Cross-cutting rules this table encodes

1. **`Reusable = Yes` may not import `Reusable = No`.** Enforced by
   `infra/ci/check_import_boundaries.py` (package level) and
   `infra/ci/check_kit_boundaries.py` (kit purity).
2. **Contracts point down only.** C01/C02 have no dependencies on the rest of the graph; every
   service and package may depend on them.
3. **Domain policy lives in services, mechanics live in packages.** A package that needs a
   jurisdiction rule takes it as configuration or a Protocol implementation (C46 detector,
   C47 consent rules, C39 presets).
4. **A component marked `Reusable = Yes` that is still in-repo must be importable without the
   service tree**, which is why the extraction ships compatibility shims rather than moving
   import sites in one commit.