# Production Hardening Audit — drone-reel-me

Principal Architect / Staff Security Engineer audit of the `services/`, `infra/`, and
packaging layers. Scope: the network-facing runtime (FastAPI `/v1/` gateway, companion
runtime, cloud persistence, render worker, observability/OTA/CI tooling) and the
container/CI supply chain. The 16 domain packages under `packages/` were already
`mypy --strict` clean with the safety-kernel import boundary enforced and were only
touched where they are directly reachable from a service (black-box ledger bounds).

Baseline measured **before** any change (commands in §Verification):

| Gate | Baseline |
|---|---|
| `ruff check` | clean |
| `mypy --strict --explicit-package-bases` (97 files) | clean (`shapely` stubs missing locally) |
| `pytest` | 177 passed, 1 env-restricted failure (`subprocess` could not import workspace packages) |
| branch coverage (`packages/*` only) | ~95% |
| `services/*` coverage | **not measured at all** |

---

## 1. Prioritized findings

Severity = blast radius × likelihood for a production deployment. `Fix` column maps to
the stage that landed the change (A: config/security, B: errors/observability,
C: architecture/modularity, D: tests/containers/CI).

### Critical

| # | Severity | File / Area | Issue | Planned fix (stage) |
|---|---|---|---|---|
| C1 | Critical | `services/gateway/app.py` | God module: 370-line factory holding middleware, auth, preflight, arming, prompt routing, STT, plan control, three WebSocket endpoints and metrics. Untestable in isolation, no dependency injection, no routing layer. | Split into `routes/{health,auth,preflight,control,agent,ws}.py` (APIRouter), `deps.py` (DI + auth dependency), `state.py` (runtime container). `app.py` becomes composition root only. (C) |
| C2 | Critical | `services/gateway/app.py` `_cap_payload_size` | Raises `HTTPException` **inside** `BaseHTTPMiddleware`, i.e. outside Starlette's exception middleware: an intended 413 is emitted as an opaque 500, and the `int()` cast on `Content-Length` raises `ValueError` on a hostile header (another 500). Body size is never actually enforced. | Real ASGI middleware returning a 413 problem document, tolerant header parsing, streaming byte counter that aborts oversized bodies. (A/B) |
| C3 | Critical | `services/companion/runtime.py` (PIIScrubber wiring) | Pilot **home GPS coordinates hardcoded in source** (`home_lat_deg=13.6288, home_lon_deg=79.4192`), plus hardcoded `home_amsl_m`, aircraft mass, DEM altitude. Private location data committed to git and baked into the image. | Home datum comes from validated settings (`REELME_HOME_LAT_DEG`/`LON`/`AMSL_M`); absent values fall back to a documented neutral datum and are logged once. (A) |
| C4 | Critical | `services/render_worker/worker.py` | `except Exception` captures **all** failures into a billing artifact: the raw exception string is written into the customer-visible refund reason (`TERMINAL_WORKER_FAILURE:{exc}`), leaking stack-adjacent internals; retries have no backoff, no attempt deadline, and DLQ/billed sets grow without bound. | Typed transient/permanent classification, redacted error codes, capped exponential backoff with jitter, per-attempt deadline, bounded queue/DLQ/billed sets. (A/B/C) |
| C5 | Critical | `services/cloud_api/persistence.py` | Load-then-insert audit chain append is **not atomic** (two statements, no transaction) → concurrent appends fork the hash chain and the tamper-evidence guarantee silently fails. `mark_dead_letter_with_refund` has the same read/modify/write race. SQLite opened without `busy_timeout`, `check_same_thread`, or a connection lifecycle. | `BEGIN IMMEDIATE` single-transaction append with `prev_hash` read inside the txn, atomic refund transition, `busy_timeout`, thread-safe connection, context-manager + `close()` idempotency, statement timeouts for Postgres. (A/B) |
| C6 | Critical | `uv.lock` vs `pyproject.toml` | **The lockfile was stale**: `fastapi`, `httpx` and `uvicorn` were absent from `uv.lock`, so `uv sync --frozen` (Dockerfile *and* CI) installed an environment without the web stack and `uv lock --check` failed. The container would not have started and CI could not have been green from a clean checkout. | Regenerated the lock, added `uv lock --check` as a blocking CI gate, verified a from-scratch `uv sync --frozen --all-packages --dev` and the full test suite in that clean venv. (A/D) |

### High

| # | Severity | File / Area | Issue | Planned fix (stage) |
|---|---|---|---|---|
| H1 | High | repository root | **No `.env.example`** and no single source of truth for the ~20 env vars. Variables are read ad-hoc with `os.getenv` at import time in 4 modules, silently defaulting (e.g. CORS origins, STUN URL, FC backend). Nothing validates values at startup. | Typed `Settings` (Pydantic v2 model, fail-fast, aggregated error listing field names only — never values), `services/platform/settings.py`, complete `.env.example`. (A) |
| H2 | High | `services/gateway/auth.py` | Hand-rolled HS256 JWT: JOSE header (`alg`/`typ`) never validated, no clock-skew leeway, no `iat`/`nbf` sanity check, no max token length, no max-claims age; payload width unbounded. A future `alg` change or clock drift is a silent auth failure. | Validate header (`alg=HS256`, `typ=JWT`), leeway, `iat`/`nbf`, token length cap, `exp - iat <= max_ttl`. Contract-preserving (same claims, same `issue_jwt` API). (A) |
| H3 | High | `services/gateway/clients.py` | New `httpx.AsyncClient` per request (no pooling/TLS reuse, socket churn), single flat timeout, no retries, no circuit breaker, no semaphore. Upstream `httpx.HTTPStatusError`/`JSONDecodeError` propagate as 500 with internal detail. | Shared pooled client (`limits`, split connect/read/write/pool timeouts), bounded retry with jitter on idempotent GET/POST-safe failures, circuit breaker, typed `UpstreamUnavailable` → 502/504 problem documents. (A/B) |
| H4 | High | `infra/observability/black_box.py`, `services/gateway/auth.py` (`RateLimiter`, `ReplayGuard`, `ControlLeaseManager`), `webrtc/signaling.py` | **Unbounded in-memory growth** in long-lived processes: ledger `_entries` (never trimmed), `RateLimiter._hits` (one deque per caller key, forever), `ReplayGuard._last_seq`, lease `_audit_log`, signaling `_sessions` (never expired), render-queue `_jobs`/`billed_keys`/`dlq`, policy-studio history. A soak or a hostile client map grows the heap until OOM. | `services/platform/bounded.py` (`TtlMap`, `BoundedList`, `BoundedSet`) + per-service caps from settings; ledger keeps a retention window with a baseline hash so tamper verification stays correct after truncation. (A/C) |
| H5 | High | `Dockerfile`, no `.dockerignore` | Single-stage image, runs as **root**, base image and `uv`/`pip` unpinned, no build/test stage, no `.dockerignore` (build context ships `.venv`, `node_modules`, `.git`), HEALTHCHECK hits a deep ledger-scanning endpoint. | Multi-stage (builder → runtime), digest-pinned base, non-root UID/GID 10001, `tini` as PID 1 for SIGTERM forwarding, `--no-cache-dir`, HEALTHCHECK against `/readyz`, `.dockerignore`. (D) |
| H6 | High | `services/render_worker`, `services/cloud_api`, `services/gateway` | No graceful shutdown: FC adapter, shared HTTP client, SQLite connection and in-flight WebSockets are never closed on `SIGTERM`; counters are process-local so a restart is indistinguishable from a crash. | FastAPI lifespan with SIGTERM/SIGINT idempotent shutdown, resource registry, close-on-shutdown for HTTP pool/FC adapter/DB, graceful-stop timeout documented and wired in compose/k8s. (B) |
| H7 | High | `services/gateway/app.py` | Zero structured logging: no JSON logs, no correlation/request IDs, no W3C `traceparent` propagation, no access logging with route templates, and the existing PII scrubbing module (`infra/observability/telemetry.py`) is **never called** by any service. JWTs are passed in WebSocket query strings, which default access logs record verbatim. | `services/platform/logging.py` (JSON formatter, contextvar request/correlation/trace IDs, secret+PII redaction reusing `telemetry.scrub_pii_value`, query-string redaction), `RequestContextMiddleware`, `X-Request-ID`/`X-Correlation-ID`/`traceparent` response headers. (B) |
| H8 | High | `services/gateway/app.py` error paths | Inconsistent error bodies: `HTTPException(detail=str)`, FastAPI's default 422 `{detail:[...]}`, WS `{error: str}`, and unhandled exceptions rendered by Starlette. No machine-readable code/type, no correlation ID, status codes overlap (401 vs 403 vs 412) without a contract. | RFC 9457 `application/problem+json` for every HTTP error (`type`, `title`, `status`, `detail`, `instance`, `code`, `correlation_id`, `trace_id`, `errors[]`), catch-all 500 that never leaks `str(exc)`/traceback, `detail` retained for backward compatibility. (B) |

### Medium

| # | Severity | File / Area | Issue | Planned fix (stage) |
|---|---|---|---|---|
| M1 | Medium | `services/gateway/app.py` | Health/readiness conflated: `/v1/healthz` is an O(ledger) deep check used as a liveness probe (a slow/large ledger restarts the pod); no `/readyz` for dependency readiness. | Cheap `/healthz` + `/readyz` (ledger integrity, FC adapter, upstream breaker state) alongside the unchanged `/v1/healthz` contract. (B) |
| M2 | Medium | `services/gateway/app.py` | Hand-rolled metric strings, request counter emits only a total; no latency histogram, no inflight gauge, and three metrics referenced by `infra/observability/prometheus_alerts.yml` (`reelme_gateway_control_rtt_ms_bucket`, `reelme_render_dlq_size`, `reelme_webrtc_packet_loss_pct`) are never produced, so those alerts can never fire. | `services/platform/metrics.py` registry (counters/gauges/histograms, bounded label cardinality), existing metric names preserved byte-for-byte, missing alert-critical metrics implemented. (B) |
| M3 | Medium | WebSocket endpoints | No message size cap, no idle timeout, no per-connection rate limit; a single client can pin a worker thread forever. Token accepted only via query string. | `max_msg_bytes`, idle timeout from settings, `Authorization`/subprotocol token support, close codes 1008/1009/1001, redacted logging. (A) |
| M4 | Medium | `services/gateway/webrtc/signaling.py` | `float(str(msg.get(...)))` raises uncaught `ValueError` → 500; `assert isinstance(...)` used for type narrowing (vanishes under `python -O`); TURN credentials re-read from env on every call; sessions never expire. | Typed message parsing with validation errors, explicit type checks, settings-sourced ICE config, TTL/max-session caps. (A/C) |
| M5 | Medium | `services/cloud_api/storage.py` | Presigned URL is a string-concatenated fake (`?X-Amz-Expires=`), `expires_in_s` unbounded, tenant/object name validation misses `..` in `tenant_id`, absolute paths, control chars and backslashes. | Validated identifiers (allowlist regex), traversal-proof key builder, HMAC-SHA256 signed presign with bounded TTL (`REELME_S3_PRESIGN_MAX_TTL_S`), documented as a compatible-with-S3-V4-query subset. (A) |
| M6 | Medium | `services/cloud_api/persistence.py` | List queries are unbounded (`list_refunds`, `fetch_tenant_reels`) → N+1-style full-table growth into memory; `state` read back from SQLite is unvalidated; `PostgresCloudStore` has no connect/statement timeouts or pooling. | Pagination (`limit`/`offset`, `REELME_DB_PAGE_SIZE`), row → typed state validation, `connect_timeout`/`statement_timeout`, pool guidance. (C) |
| M7 | Medium | `services/cloud_api/admin/policies/service.py` | `yaml.safe_load` on unbounded input, `float(parsed[field])` raises bare `TypeError`/`ValueError` (inconsistent API surface), unbounded revision history, no audit trail bound. | Byte cap, YAML duplicate-key rejection, typed `ValueError` messages, bounded history/audit. (A/C) |
| M8 | Medium | `sim/docker-compose.yml` | Companion ships a **default JWT signing secret** (`${REELME_JWT_SECRET:-dev-only...}`) and default DB/S3 passwords; containers run with default docker caps and no `no-new-privileges`. A copy-paste deploy boots with a known secret. | Compose fails fast when secrets are unset, `no-new-privileges`, `cap_drop`, read-only rootfs where possible, healthchecks on `/readyz`. (D) |
| M9 | Medium | `.github/workflows/ci.yml`, `Makefile` | No container build gate, no verification that the image runs non-root, no `pip-audit`/Trivy/Syft enforcement (stub only), no job timeouts/concurrency, no `services/` coverage gate. | CI: container build + non-root assertion, dependency audit (`pip-audit` on the locked set), job timeouts, concurrency cancellation, `services/` coverage floor. Makefile: `audit`, `check`, `docker-build`, `run`. (D) |
| M10 | Medium | `infra/ci/run_soak_check.py` | Soak harness has no assertion on leak-prone structures (only RSS drift, which lags logical leaks), and the script cannot run from a bare checkout (it only put the repo root on `sys.path`). | Soak gate asserts bounded cardinality (rate-limit keys, replay sessions, ledger window, signaling sessions) and puts `packages/*/src` on `sys.path` so it runs standalone as well as under `uv run`. (D) |

### Low

| # | Severity | File / Area | Issue | Planned fix (stage) |
|---|---|---|---|---|
| L1 | Low | `services/gateway/preflight.py` | Safety thresholds are constructor defaults with no config path (fine for defaults, but impossible to tune per airframe profile). | Defaults kept (safety invariants), values overridable via settings and echoed in the attestation digest only when non-default. (A) |
| L2 | Low | Duplication | `_compute_hash` chain logic exists twice (`infra/observability/black_box.py`, `services/cloud_api/persistence.py`); `_b64url` helpers duplicated nowhere else but JWT/OTP logic sits beside HTTP concerns. | Shared `services/platform/hashing.py` for canonical hash chaining used by both. (C) |
| L3 | Low | Naming/typing drift | `JobState` Literal duplicated in `persistence.py` and `worker.py`; `Any` used in several service signatures; dataclasses without `slots` in services. | Single `JobState` in `services/platform/jobs.py` (re-exported), `slots=True`, precise annotations. (C) |
| L4 | Low | `tests/scenarios/test_gate3_mission_bundle.py` | `subprocess` child cannot import workspace packages unless the venv is installed as editable → false failure in any non-`uv sync` environment. | Child process gets an explicit `PYTHONPATH` of the workspace package sources; test becomes environment-independent. (D) |
| L5 | Low | `infra/ota/updater.py` | Digest length validated as "== 64" without hex charset check; no monotonic version guard. | Hex validation, downgrade guard against `semver` ordering. (A) |
| L6 | Low | `packages/drone-safety-guardrails/src/…/geofence.py` | `orient()` was called on a `Polygon | MultiPolygon` without narrowing; with Shapely stubs installed this is a type error, and at runtime a degenerate buffer could produce a multi-part geometry that silently entered an airspace zone. | Explicit `MultiPolygon`/non-polygonal rejection with a `GeofenceGeometryError` before orientation; `mypy --strict` is now clean *with* `types-shapely` installed. (A) |
| L7 | Low | Docs | `README.md` documents gates only; setup/env/architecture/run/test/ops live in one 600-line doc; no architecture summary for services. | README rewritten with architecture diagram, env table, run/test/ops commands, audit link. (D) |

### Explicitly accepted (documented, not changed)

* `/v1/metrics` and `/v1/healthz` stay unauthenticated: they expose only aggregate counters
  and integrity booleans (no tenant data, no PII), Prometheus/K8s probes scrape them, and
  `check_protocol_compat`/`/v1/` contract stability forbids changing the surface. They are
  rate-limited and return `Cache-Control: no-store`. Gate them behind a network policy or
  mTLS ingress in production.
* Policy Studio and the render worker keep in-memory queues: their production backends
  (SQS/Redis/Postgres) are a deployment concern tracked by the KEDA manifest; the queue now
  enforces caps so the in-memory path cannot grow without bound.
* `psycopg` stays an optional runtime dependency (Profile C hosts only); the Postgres store
  fails with an actionable error instead of an `ImportError` traceback.

---

## 2. Refactoring stages (as applied)

1. **Config & Security** — typed settings, `.env.example`, JWT hardening, payload cap,
   bounded rate limiter/replay guard, WebSocket limits, presign/path-traversal hardening,
   OTA digest validation, removal of hardcoded home coordinates.
2. **Error handling & Observability** — RFC 9457 problem documents, catch-all 500 with no
   internals, structured JSON logging with correlation IDs and redaction, request metrics
   and latency histograms, `/healthz` + `/readyz`, lifespan shutdown.
3. **Architecture & Modularity** — gateway routers + DI + runtime container, companion
   config builders and telemetry source, shared HTTP client with retry/circuit breaker,
   bounded-memory primitives, atomic audit chain, paginated persistence, render worker
   state machine.
4. **Tests, Containers & CI** — new unit/integration tests for each hardening above,
   multi-stage non-root Dockerfile, `.dockerignore`, hardened compose, CI gates, README.

Every change preserves external behaviour: all `/v1/` paths, request/response field names,
status codes, CLI flags, and domain logic are unchanged. The only intentional additions are
new endpoints (`/healthz`, `/readyz`), new response headers (`X-Request-ID`,
`X-Correlation-ID`, `traceparent`, `Retry-After`), and an error body that gains RFC 9457
fields while **retaining `detail`**.

## 3. Verification

```bash
make lint          # ruff + import boundaries + zero-hardcoding + PWA eslint
make typecheck     # mypy --strict + tsc
make test          # pytest (branch coverage >= 90% on packages, services covered too)
make audit         # pip-audit on the locked dependency set
make docker-build  # multi-stage image, asserts non-root runtime user
```

See `README.md` §Verification for the recorded output of the final run:

| Gate | Baseline | After |
|---|---|---|
| `uv lock --check` | **failed** (lock drifted) | in sync |
| `ruff check` | clean | clean |
| `mypy --strict` (118 files) | clean *without* Shapely stubs | clean *with* `types-shapely` |
| `pytest` | 177 passed / 1 env-restricted failure | **243 passed**, 0 failures |
| `pytest` in a clean `uv.lock` venv | n/a (lock broken) | **243 passed** |
| branch coverage (16 packages) | ~95% (services not measured) | **93%** (gate 90%), services covered by 66 new tests |
| gateway soak | RSS drift only | 0 errors, p99 ≈ 13 ms, bounded state verified |

Behaviour preservation: all `/v1/` paths, request/response fields, status codes (401/403/400/
412/429/413), CLI flags and domain logic are unchanged. Additive surface only: `/healthz`,
`/readyz`, `X-Request-ID`/`X-Correlation-ID`/`traceparent`, `Retry-After` on 429,
`Cache-Control: no-store` on errors, and RFC 9457 fields alongside `detail`. The only
intentional tightening is that `POST /v1/agent/prompt` now rejects an empty prompt with a
422 (previously accepted and sent to the planner), and `/docs` and `/redoc` are disabled when
`REELME_ENV=production`.
