# Architectural misalignment remediation — record of execution

Scope: the 17 misalignments identified in the architecture review of the 88-component
decomposition (`docs/architecture/component_decomposition.md`). This is an **execution
record**: each row states what changed, where the code is, and the evidence that it holds.

Verification baseline after remediation: `pytest` **311 passed, 1 skipped** (the skip is the
live-Postgres RLS test, which runs when `REELME_TEST_DATABASE_URL` is set), ruff clean,
mypy strict over 137 files, contract codegen `--check` over 19 artefacts, import + kit + RLS +
IaC boundary gates green, PWA typecheck/lint clean with 16 vitest cases.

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

1. Finish the kit extraction for the remaining `Reusable = Yes` rows (C01–C07, C18, C24,
   C27–C31, C33–C37, C39–C47, C49, C51, C86), one component per pull request, keeping the
   compatibility shims until every in-repo import is repointed.
2. Replace the spectral reference detector with a trained model behind the unchanged
   `RegionDetector` protocol and re-run the recall harness on real domain footage.
3. Run the live RLS test in CI against a PostGIS service container.
4. `terraform validate` / `helm lint` in CI where the binaries are available (the structural
   gate runs everywhere).
