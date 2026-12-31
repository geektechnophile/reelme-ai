# Architectural misalignment remediation — record of execution

Scope: the 17 misalignments identified in the architecture review of the 88-component
decomposition (`docs/architecture/component_decomposition.md`). This is an **execution
record**: each row states what changed, where the code is, and the evidence that it holds.

Verification baseline after remediation and the full kit extraction: `pytest` **339 passed,
1 skipped** (the skip is the live-Postgres RLS test, which runs when `REELME_TEST_DATABASE_URL`
is set), **91.21%** branch coverage, ruff clean, mypy strict over **183** files, contract codegen
`--check` over 19 artefacts, import + kit + kit-packaging + workflow + CI-parity +
package-manifest + RLS + IaC + zero-hardcoding gates green, PWA typecheck/lint/build clean with
16 vitest cases. `make check` (exactly what CI runs, and now *verified* to be what CI runs) is
green.

| # | Misalignment | Resolution | Evidence |
| --- | --- | --- | --- |
| 1 | `services/cloud-api`, `services/render-worker` were not importable packages (hyphen dirs, no `__init__.py`) | Renamed to `services/cloud_api`, `services/render_worker`; import paths, docs, compose, manifests and test loaders repointed | `tests/unit/test_*` import them directly; `infra/ci/check_import_boundaries.py` |
| 2 | `services/cloud_api` had no HTTP surface at all | `services/cloud_api/app.py` (FastAPI factory: `/healthz`, `/readyz`, `/v1/jobs` POST/GET/by-key, `/v1/bundles/presign`, `/v1/policies/validate`, `/v1/fleet/drones/{id}/maintenance` GET/POST) + `main.py` uvicorn entrypoint with typed settings validation and SIGTERM/SIGINT handling | `tests/unit/test_cloud_api_http.py` (9 tests: idempotency, tenancy, cursor, presign isolation, policy diff, maintenance, 401 problem docs, legacy migration) |
| 3 | No Terraform, no Helm — production topology existed only in prose | `infra/terraform/` (network/database/media_bucket modules, remote state, PostGIS RDS, SSE-KMS bucket with DPDP retention, ECS cluster + task role) and `infra/helm/reelme/` (deployments, services, HPA, PDB, default-deny NetworkPolicy, hardening defaults) | `infra/ci/check_iac.py` (wired into `make lint` + CI) and `tests/unit/test_ci_gates.py::test_rls_and_iac_gates_pass` |
| 4 | `render-worker` had no execution surface: the queue accepted a `renderer` callable that nothing supplied | `services/render_worker/pipeline.py` — concrete renderer with `ObjectStorePort`/`CommandRunner` ports, sample-frame decode, detector-driven blur chain, `PermanentRenderError` classification, measured GPU seconds | `tests/unit/test_render_pipeline.py` (9 tests incl. queue integration and failure classification) |
| 5 | Bespoke logging/metrics/tracing; the project imported no `opentelemetry` anywhere | `reliability_kit.otel` — real `TracerProvider`/`MeterProvider`, OTLP/HTTP or console exporters, W3C `traceparent` from the active span, FastAPI instrumentation, RED metrics, explicit flush/shutdown; wired into gateway and cloud-api (no-op without an endpoint) | `packages/reliability-kit/tests/test_kit_contracts.py::test_otel_bridge_is_a_real_sdk_roundtrip` |
| 6 | The "isolated arbiter process" only answered `ping`; the control loop ran in the gateway process | `drone_control_arbiter.safety_kernel` — deterministic 50 Hz tick engine (bounded ring-buffer ingest, absolute-deadline schedule, jitter/deadline counters, companion watchdog that drives the failsafe path) plus `SafetyKernelProcess` (CPU-pinned, GC-disabled, arbiter-ipc UDS, status queries) | `tests/unit/test_safety_kernel.py` (8 tests incl. a real spawned process and clean exit) |
| 7 | PWA computed an ABR ladder but never created an `RTCPeerConnection`; the stage showed a placeholder string | `apps/operator-pwa/src/video/peerSession.ts` — real offer/answer/trickle-ICE session, ICE restart with bounded retries, `bye` teardown, injected peer/timer/socket; `main.ts` now negotiates a live preview when a session JWT exists | `apps/operator-pwa/src/video/peerSession.test.ts` (6 vitest cases) |
| 8 | `services/gateway/state.py` imported `CompanionRuntime`, so the HTTP layer could not be built without the companion stack | `services/gateway/ports.py` `CompanionPort` Protocol; the runtime container depends on the port, only the composition root (`app.py`) knows the class | `make typecheck` (mypy strict) + gateway test suite |
| 9 | ArduPilot/DJI adapters were stubs that hard-coded healthy telemetry | Adapters now accept an injected `RemoteIdService`, publish a broadcast identity and report the derived status; the rest of the stub surface is unchanged (pymavlink hookup remains the vendor seam) | `tests/unit/test_remote_id.py` (adapter parametrisation) |
| 10 | `PreflightAttestation` was a gateway-local dataclass, not a shared contract | Promoted to `drone_contracts.preflight` (`VersionedRootModel`, `SummaryCardStatus`, SHA-256 digest regex, `passed` gate semantics); gateway imports it; TS/Zod/JSON-Schema regenerated | 19 generated artefacts, `infra/ci/codegen_contracts.py --check`, `infra/ci/check_protocol_compat.py` |
| 11 | Two `CircuitBreaker` implementations (gateway client + LLM planner) | Single canonical `reliability_kit.http.CircuitBreaker`; planner re-exports it; the kit breaker's explicit-clock branch was fixed (it mixed monotonic refresh into caller-supplied timestamps) | `tests/unit/test_agentic_director.py`, kit contract tests |
| 12 | Enterprise "skills" were structs (waypoint builder + pass-through spec) | `GridScanSkill` and `HelicalInspectSkill` are real `BaseSkill` subclasses: feature-flag gated, policy-validated, jerk bounded, energy modelled, abort/bookmark semantics inherited | `tests/unit/test_enterprise_skills.py` (6 tests) |
| 13 | Remote ID was a telemetry field hard-coded to `OK`; NPNT was a nullable bool nothing produced | `drone_fc_bridge.remote_id` — `RemoteIdTransport` protocol (loopback + real UDP OpenDroneID frame), `RemoteIdService` watchdog deriving `OK`/`DEGRADED`/`OFFLINE`, `NpntPermission` + `evaluate_npnt` gate, and a deterministic conformance harness | `tests/unit/test_remote_id.py` (19 cases) |
| 14 | PostGIS RLS was enabled on four tables with **no policies**, and the app role (owner) bypasses RLS | `0002_rls_policies.sql` — `FORCE ROW LEVEL SECURITY` + `tenant_isolation` policies on all 16 tenant-scoped tables, `current_setting('reelme.tenant_id')` keying, write trigger that rejects a missing tenant, read-only platform-ops catalogue policy | `infra/ci/check_rls_coverage.py`, `tests/integration/test_rls_isolation.py` (static + live two-tenant test) |
| 15 | No detector existed behind `redact_frame`, so bystander redaction was unverifiable | `privacy_compliance.detector` — `RegionDetector` protocol, deterministic spectral reference detector, labelled synthetic corpus, recall/precision harness with a **≥98%** acceptance gate | `tests/unit/test_render_pipeline.py::test_detector_meets_the_98_percent_recall_gate` (100% recall, precision 1.0 on seeds 7/11/23) |
| 16 | Caddy proxied every hop to `host.docker.internal:8000` while the gateway binds `companion:8000` in-compose (and `:8080` by default) | `sim/configs/caddy/Caddyfile` routes each hop to an env-templated upstream (`COMPANION_UPSTREAM`, `CLOUD_API_UPSTREAM`, `PWA_UPSTREAM`); compose sets them, adds `extra_hosts` for the Linux PWA hop and `depends_on: companion` | `sim/docker-compose.yml`, `docs/setup_build_run_guide.md` troubleshooting row |
| 17 | Documentation drift (LLD renamed, paths stale, decomposition table chat-only) | LLD renamed to `docs/drone_reel_me_16_sprints_lld_plan.md` and path references fixed; the 88-row decomposition now lives in `docs/architecture/component_decomposition.md`; this record added | `rg` over docs/compose/manifests for stale names |

## Deliberate non-changes

* **HTTP contracts, metric family names, env var names and Make targets are preserved** except
  where a defect required a change; the changes are listed above and in each commit message.
* **`REELME_S3_SIGNING_SECRET` is new** (staging/production require it when an S3 bucket is
  configured): presigned URLs must verify across replicas, so an implicit per-process secret
  was a correctness bug, not a missing feature.
* **Cloud API tenancy fix is a data-model change**: `render_jobs`/`refund_credits` now use a
  composite `(tenant_id, idempotency_key)` primary key, with an idempotent in-place migration
  for existing SQLite dev databases.
* **Vendor adapters remain stubs at the link layer.** The Remote ID seam is real; pymavlink /
  DJI PSDK transport is still the documented hardware integration point (needs aircraft).

## Follow-up backlog

1. Replace the spectral reference detector with a trained model behind the unchanged
   `RegionDetector` protocol and re-run the recall harness on real domain footage.
2. Run the live RLS test in CI against a PostGIS service container.
3. `terraform validate` / `helm lint` in CI where the binaries are available (the structural
   gate runs everywhere).

## Kit extraction — completion record

`regulated-robotics-reliability-kit` went from **8 modules** (before this branch's extraction
work) to **32 components plus the arbitration core**, across five batches. Module → component
map lives in `packages/reliability-kit/README.md`; per-row state lives in
`component_decomposition.md`.

| Batch | Components | Kit surface |
| --- | --- | --- |
| 1 | C34, C36, C37, C40, C41, C45, C46, C47, C48, C51 | `media/*`, `privacy/*`, `storage/uploader.py`, `settings.py` |
| 2 | C15, C24, C33, C49, C86 + Ed25519 verifier | `geometry/frames.py`, `plugins.py`, `media/actions.py`, `audit.py`, `ota.py`, `crypto/signing.py` |
| 3 | C18, C28, C29, C30, C31 | `conformance.py`, `navigation/vio.py`, `classification/scene_env.py`, `tracking/*` |
| 4 | C06, C07, C27, C83 | `ipc.py`, `safety/hysteresis.py`, `planning/replanner.py`, `chaos/netem.py` |
| 5 | C05 (core) | `arbitration/priority.py` |

**13 rows moved `Reusable = Yes → Partial`**, each with the reason recorded in the table: C01,
C02, C03, C04, C05, C10, C14, C19, C20, C39, C43, C44, C80. They are this product's schema,
generated artefacts, config document, bundle format, FC double, mode state machine and adapter
ABC. A zero-domain kit cannot host them without becoming domain-specific; counting them as
backlog made the remaining-work number meaningless.

**One defect found by the extraction process itself.** Characterising C05's tier precedence
before moving it showed that `SKILL_RUNNER` and `AGENT_CHOREOGRAPHY` share tier 4, and with the
old key `(tier, priority, -seq)` two commands agreeing on all three were resolved by input-list
order — the selected velocity was non-deterministic. Selection is now a total order with an
explicit source tie-break, and a permutation test pins it. This is the one **behaviour change**
from the extraction: in the previously-ambiguous case `AGENT_CHOREOGRAPHY` now deterministically
beats `SKILL_RUNNER` (source-name order), where before the winner was whichever command happened
to appear first in the tuple. Worth a review from whoever owns arbiter semantics.

Compatibility shims remain in place (`video_360_stitcher/{encoder,pipeline,cubemap}.py`,
`privacy_compliance/{dpdp,detector}.py`, `ai_reframe_engine/{polish,exporter}.py`,
`mission_bundle_sdk/uploader.py`, `dynamic_config_loader/signing.py`, `infra/ota/updater.py`,
`sim/netem.py`, `drone_control_arbiter/ipc.py`, `drone_failsafe_monitor/monitor.py`), so no
in-repo import path broke. Removing them is a mechanical follow-up once downstream consumers
are repointed.

## Two defects found while closing out (both fixed)

**The reliability kit was never installable as advertised.** `reliability_kit` imports
`pydantic` without declaring it (it arrived transitively through `fastapi`), and the package
shipped no `py.typed` marker despite being fully annotated — downstream mypy reported
`import-untyped`, making every annotation in it decoration. Both fixed, and
`infra/ci/check_kit_packaging.py` now enforces: every third-party import maps to a declared
dependency, `py.typed` is present *and* present in the built wheel, and the wheel builds.

**CI had never run on this branch.** `.github/workflows/ci.yml` had an unquoted `": "` inside a
step name (`pip-audit (advisory: fails only ...)`), which is a YAML mapping error. GitHub does
not fail such a workflow — it refuses to schedule it, and every run reports "This run likely
failed because of a workflow file issue". So there were no CI runs *and* no CI failures while
local `make check` was green: the most dangerous possible state, since it looks like consent.
Fixed the scalar, and `infra/ci/check_workflows.py` (in `make lint` **and** CI) now checks that
every workflow parses, that jobs declare a runner and a timeout, that `uses:` refs are pinned,
and that workflow permissions stay at least privilege. A gate that lives only in CI cannot catch
a broken CI file, which is why this one also runs locally.

Open item: after the YAML fix the workflow schedules (four jobs appear) but the jobs sat
`queued` with no runner in this environment. Cloud execution therefore remains unverified from
here; the gates above are verified locally via `make check`.

Three more gates close the "two hand-maintained copies drift" class of defect that the dead
workflow exposed:

* `check_ci_parity.py` — compares what `make` and `ci.yml` actually execute: gate scripts,
  the 17-package coverage list, ruff target paths, mypy path list and PWA npm scripts. It found
  two real gaps on first run: `codegen_contracts.py --check` ran in CI but never locally, and
  CI's typecheck step also runs `npm run build`, so a PWA build break passed `make check`.
* `check_package_manifests.py` — every workspace package (17) and the workspace root must
  declare every third-party module it imports, mapped through an explicit import→distribution
  table. This is the repo-wide version of the `pydantic` bug: inside a uv workspace an
  undeclared dependency always works locally, because a sibling package pulled it in.
* `test_kit_shims.py` — a shim must expose the *same objects* as the kit (`is`, not `==`) and
  contain no functions, classes, conditionals or loops, so a shim cannot quietly become a fork
  of the logic it forwards.
