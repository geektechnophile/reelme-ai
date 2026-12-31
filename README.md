# drone-reel-me

Autonomous 360° AI cinematography drone platform: flight-safety arbitration, agentic shot
direction, obstacle avoidance, DPDP-compliant privacy redaction, 9:16 social reel rendering,
multi-tenant cloud ops, and signed A/B OTA updates — as one production-hardened monorepo.

> **Production hardening:** the service layer was audited and refactored to enterprise
> standards (typed configuration, RFC 9457 error contract, structured logs with correlation
> IDs, bounded memory, atomic audit chain, pool/retry/circuit-breaker HTTP, non-root
> multi-stage container, reproducible lockfile). Findings, priorities and the mapping to
> the applied changes live in
> [`docs/architecture/production_hardening_audit.md`](docs/architecture/production_hardening_audit.md).
>
> **Architecture remediation:** all 17 misalignments from the 88-component review are closed —
> real 50 Hz safety-kernel process, cloud-api HTTP surface, render pipeline, OpenTelemetry SDK
> bridge, Remote ID/NPNT seams, forced-RLS tenant policies, face/plate detector with a
> measured ≥98% recall gate, Terraform + Helm, aligned Caddy upstreams. Per-item evidence:
> [`docs/architecture/misalignment_remediation.md`](docs/architecture/misalignment_remediation.md);
> component map: [`docs/architecture/component_decomposition.md`](docs/architecture/component_decomposition.md).

---

## 1. Architecture

```
                       ┌──────────────────────────────────────────────────────────┐
  Operator PWA ──────► │  Edge (Caddy TLS)  :8443                                  │
  (cockpit, joystick,  └───────────────┬──────────────────────────────────────────┘
   voice, review)                      │  HTTPS / WSS  (Bearer JWT, per-caller rate limit)
                                       ▼
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ services/gateway  (FastAPI, /v1/)                                                     │
│  routes/{health,auth,preflight,control,agent,ws}.py   ← thin HTTP/WS adapters          │
│  deps.py  (JWT + RBAC + rate limit)   auth.py (HS256 verify, lease mutex, replay guard)│
│  middleware: request-context → timeout → body-limit → CORS                             │
│  handlers: RFC 9457 problem documents, catch-all 500 (no internals)                    │
└───────────┬──────────────────────────────────────────────────────────────────────────┘
            │ in-process call (async)
            ▼
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ services/companion  CompanionRuntime                                                  │
│  planner (LLM | deterministic template) → PII scrub → guardrail negotiator            │
│  → control arbiter (priority/failsafe) → FC adapter (mock | MAVSDK) → black-box ledger │
└───────────┬──────────────────────────────────────────────────────────────────────────┘
            │ safety kernel (pure, import-boundary enforced)
            ▼
  packages/: drone-contracts · dynamic-config-loader · drone-safety-guardrails
             drone-control-arbiter · drone-failsafe-monitor · drone-fc-bridge
             flight-skill-library · agentic-flight-director · drone-obstacle-avoid
             scene-env-classifier · video-360-stitcher · mission-bundle-sdk
             vision-subject-tracker · media-beat-director · privacy-compliance
             ai-reframe-engine
            │
            ▼
  services/cloud_api (Postgres/PostGIS RLS + SQLite WAL twin, S3/KMS presign,
  Policy Studio)  ·  services/render_worker (idempotent GPU queue, DLQ + auto-refund)
  ·  infra/{ci,observability,ota,k8s}  ·  sim/ (Gazebo + PX4 digital twin)
```

**Layering rules** (enforced by `infra/ci/check_import_boundaries.py` in CI):

* `packages/*` never import `apps/` or `services/`;
* safety packages (`drone-safety-guardrails`, `drone-control-arbiter`,
  `drone-failsafe-monitor`, `drone-fc-bridge`, `drone-contracts`,
  `dynamic-config-loader`) never import ML/web frameworks;
* vendor FC SDKs (`mavsdk`, `pymavlink`, `dji_psdk`, `px4`) live only in `drone-fc-bridge`;
* `services/**` owns HTTP/WS adapters, configuration and cross-cutting concerns
  (`services/platform/` = settings, errors, logging, metrics, middleware, HTTP client,
  bounded containers).

### Service responsibilities

| Component | Responsibility |
|---|---|
| `services/platform/` | Typed settings, RFC 9457 errors, JSON logging + redaction, Prometheus registry, pure-ASGI middleware, pooled HTTP client (retry + circuit breaker), bounded containers |
| `services/gateway/` | `/v1/` HTTP + WebSocket surface, auth/RBAC, pilot lease mutex, replay guard, preflight gate, WebRTC signaling, health/readiness/metrics |
| `services/companion/` | Wired runtime: planner → guardrails → arbiter → FC → hash-chained black box |
| `services/cloud_api/` | Multi-tenant persistence (Postgres RLS / SQLite WAL), object-storage isolation, Policy Studio, fleet ops |
| `services/render_worker/` | Idempotent render queue with backoff, DLQ and single-charge refunds |
| `infra/observability/` | PII-scrubbed telemetry, tamper-evident ledger, Grafana/Prometheus assets |
| `infra/ota/` | Signed A/B updates with airborne lock, digest/version guards, auto-rollback |

---

## 2. Quickstart

```bash
# 1. Configuration — every variable is validated at startup (see .env.example)
cp .env.example .env
sed -i "s|^REELME_JWT_SECRET=.*|REELME_JWT_SECRET=$(openssl rand -hex 32)|" .env

# 2. Reproducible install from the lockfile
uv sync --frozen --all-packages --dev --extra capture   # or: make install

# 3. Run the gateway (config errors abort here, not on first request)
set -a && . ./.env && set +a
python -m services.gateway.main           # or: make run
# → http://127.0.0.1:8080/healthz  /readyz  /v1/healthz  /v1/metrics  /docs

# 4. Reel Studio — phone capture → vertical reel (see docs/architecture/reel_studio.md)
./start.sh                                 # background start: builds .venv/UI/cert, waits for /healthz
./start.sh --status ; ./stop.sh             # check / stop ; `make ui && make studio` = foreground
#    /capture on the phone (HTTPS or localhost) · / is the studio: cut, render, download
#    Phone on Wi-Fi: `make cert && make studio-lan` — step-by-step in
#    docs/operations/deploy_step_by_step.md

# 5. Container (multi-stage, non-root, healthchecked)
make docker-smoke
```

### Docker

```bash
docker build -t reelme-companion:0.2.0 .
docker run --rm -p 8080:8080 --env-file .env reelme-companion:0.2.0
```

The image runs as **UID 10001**, uses `tini` as PID 1 (SIGTERM → uvicorn graceful drain
bounded by `REELME_SHUTDOWN_GRACE_S`), and exposes a `HEALTHCHECK` against `/readyz`.
For an immutable deploy, pin the base by digest:

```bash
docker build \
  --build-arg PYTHON_IMAGE=python:3.11.10-slim-bookworm@sha256:<digest> \
  --build-arg UV_VERSION=0.14.0 -t reelme-companion:0.2.0 .
```

---

## 3. Configuration

Complete annotated template: [`.env.example`](.env.example). Validation lives in
`services/platform/settings.py`; an invalid value aborts startup with the **variable name
and the rule** (values are never echoed, so a typo cannot leak a secret into logs).

| Group | Variables | Notes |
|---|---|---|
| Process | `REELME_ENV`, `REELME_SERVICE_NAME`, `REELME_LOG_LEVEL`, `REELME_LOG_FORMAT`, `REELME_HOST`, `PORT`, `REELME_SHUTDOWN_GRACE_S` | `staging`/`production` disable `/docs` and enforce stronger secrets |
| Auth | `REELME_JWT_SECRET`, `REELME_JWT_TTL_S`, `REELME_JWT_MAX_TTL_S`, `REELME_JWT_LEEWAY_S`, `REELME_JWT_MAX_TOKEN_BYTES` | ≥16 bytes locally, **≥32 bytes in staging/production** |
| Edge | `REELME_ALLOWED_ORIGINS`, `REELME_RATE_LIMIT_PER_S`, `REELME_RATE_LIMIT_MAX_KEYS`, `REELME_MAX_PAYLOAD_BYTES`, `REELME_REQUEST_TIMEOUT_S`, `REELME_WS_*` | Wildcard CORS is rejected (credentialed requests) |
| Upstreams | `REELME_LLM_*`, `REELME_STT_*`, `REELME_HTTP_*`, `REELME_UPSTREAM_*`, `REELME_CIRCUIT_*` | Pooled client, split timeouts, bounded retries, circuit breaker |
| WebRTC | `REELME_STUN_URL`, `REELME_TURN_URL`, `REELME_TURN_USER`, `REELME_TURN_PASSWORD`, `REELME_SIGNALING_*` | TURN required in staging/production |
| Flight | `REELME_FC_BACKEND`, `REELME_MAVSDK_URL`, `REELME_MAVLINK_KEY_HEX`, `REELME_HOME_LAT_DEG`, `REELME_HOME_LON_DEG`, `REELME_HOME_AMSL_M`, `REELME_LEDGER_MAX_ENTRIES` | Home datum is **deployment data** — never committed to source |
| Data | `REELME_DB_*`, `REELME_PG_*`, `REELME_S3_*`, `REELME_RENDER_*`, `REELME_POLICY_*` | Bounded queries, statement/connect timeouts, signed presign |

---

## 4. API surface (`/v1/` contract is stable)

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/healthz` | none | **Liveness** — constant time, no I/O |
| `GET` | `/readyz` | none | **Readiness** — ledger integrity + shutdown state (503 when not ready) |
| `GET` | `/v1/healthz` | none | Deep health (unchanged contract) |
| `GET` | `/v1/metrics` | none | Prometheus text exposition (`REELME_METRICS_ENABLED`) |
| `POST` | `/v1/auth/lease` | Bearer | Acquire the exclusive pilot control lease |
| `POST` | `/v1/preflight/submit` | Bearer | Evaluate + attest pre-flight checks |
| `POST` | `/v1/arm` | Bearer + role | Arm, only after a *passing* attestation (412 otherwise) |
| `POST` | `/v1/subject/select` | Bearer | Subject selection |
| `POST` | `/v1/agent/prompt` | Bearer | Prompt → PII scrub → planner → guardrails |
| `POST` | `/v1/stt/transcribe` | Bearer | Speech-to-text (honest `available=false` when unset) |
| `POST` | `/v1/plan/control` | Bearer | pause / resume / skip_step / retry_shot / stop_recording / abort_salvage |
| `WS` | `/v1/ws/control` | Bearer | Leased manual control (monotonic `seq_num` + nonce replay guard) |
| `WS` | `/v1/ws/telemetry` | Bearer | Telemetry snapshot |
| `WS` | `/v1/ws/signaling` | Bearer | WebRTC SDP/ICE exchange |

**Error contract.** Every HTTP error is `application/problem+json` (RFC 9457):

```json
{
  "type": "urn:reelme:error:unauthorized",
  "title": "Unauthorized",
  "status": 401,
  "detail": "Missing Bearer token",
  "instance": "/v1/arm",
  "code": "unauthorized",
  "correlation_id": "6f1d…",
  "trace_id": "b8b0…",
  "errors": [{"loc": ["body", "prompt"], "msg": "Field required", "type": "missing"}]
}
```

`detail` is retained for existing clients. A 5xx never contains an exception message,
traceback or file path — only the correlation ID to quote to support. Every response
carries `X-Request-ID`, `X-Correlation-ID` and a W3C `traceparent`.

WebSocket credentials are accepted from `Authorization: Bearer …`,
`Sec-WebSocket-Protocol: bearer.<jwt>`, or the legacy `?token=` query parameter (query
values are redacted from logs). Frames are capped by `REELME_WS_MAX_MESSAGE_BYTES`
(close 1009) with an idle timeout (close 1001) and policy violations close 1008.

---

## 5. Observability & operations

* **Logs** — one JSON object per line with `service`, `level`, `request_id`,
  `correlation_id`, `trace_id`, `span_id`, `route`, `duration_ms`. Messages and fields pass
  through PII scrubbing; keys matching `secret|token|password|api_key|authorization` are
  replaced by `[REDACTED]`. Exception logs record only the exception *type*.
* **Metrics** (`/v1/metrics`) — `reelme_gateway_requests_total`,
  `reelme_gateway_request_duration_seconds`, `reelme_gateway_control_rtt_ms`,
  `reelme_gateway_inflight_requests`, `reelme_gateway_ws_connections`,
  `reelme_gateway_auth_failures_total`, `reelme_gateway_rate_limited_total`,
  `reelme_black_box_integrity_ok`, `reelme_prompts_processed_total`,
  `reelme_prompts_blocked_total`, `reelme_webrtc_packet_loss_pct`, `reelme_render_dlq_size`.
  Label cardinality is capped per family (overflow collapses to `__other__`).
* **Probes** — liveness `/healthz`, readiness `/readyz`. Wire `readinessProbe` to
  `/readyz` and `livenessProbe` to `/healthz`; do **not** use `/v1/healthz` for liveness
  (it scans the ledger).
* **Shutdown** — `SIGTERM`/`SIGINT` → lifespan shutdown closes the shared HTTP pool and the
  FC adapter; `REELME_SHUTDOWN_GRACE_S` bounds the drain. Compose sets
  `stop_grace_period: 25s`.
* **Alerts** — see `infra/observability/prometheus_alerts.yml` (all referenced metrics are
  now actually exported) and `infra/observability/grafana_dashboard.json`.
* **Audit trail** — the black-box ledger hash chain is bounded (`REELME_LEDGER_MAX_ENTRIES`)
  but stays verifiable across truncation (retention window + baseline hash); SQLite cloud
  audit appends are single-transaction and fork-safe.

---

## 6. Verification

```bash
make lint        # ruff + import boundaries + zero-hardcoding + compose hardening + PWA eslint
make typecheck   # mypy --strict (118 files) + tsc --noEmit
make test        # 243 tests, branch coverage ≥90%, contract gates, gateway soak, PWA vitest
make audit       # pip-audit on the exported locked dependency set
make docker-smoke
```

Recorded on the hardened tree (Python 3.11, `uv sync --frozen --all-packages --dev`):

| Gate | Result |
|---|---|
| `uv lock --check` | **in sync** (was drifted: `fastapi`/`httpx`/`uvicorn` were missing from the lock) |
| `ruff check` | **All checks passed** |
| `check_import_boundaries` / `check_zero_hardcoding` / `verify_compose_digests` | **OK** |
| `mypy --strict --explicit-package-bases` | **0 errors in 118 source files** |
| `pytest` | **243 passed**, 0 failed |
| Branch coverage (16 packages) | **93%** (gate: 90%) |
| Gateway soak (`--mode gateway`) | **passed**: 0 errors, p99 ≈ 13 ms, RSS drift ≈ 1%, bounded state verified |
| Clean-venv reproducibility | full suite passes against a venv built only from `uv.lock` (`types-shapely` is now a declared dev dependency, so `make typecheck` is machine-independent) |
| Operator PWA | `eslint` clean, `tsc --noEmit` clean, `vitest` **10 passed** |
| Runtime check | `python -m services.gateway.main` serves `200` on `/healthz`, `/readyz`, `/v1/healthz`, `/docs`, `/v1/metrics`; authenticated lease → preflight (`GREEN`) → arm → prompt → plan-control round trip verified |

Environment-restricted gates (need hardware/GPU/SITL/cloud): Docker/PX4/Gazebo hosts,
physical phones/BT earbuds, GPU/`ffmpeg` staging, Orin/Pixhawk HIL, 24 h soak — tracked in
`docs/jira_board_tracker.md`.

---

## 7. Repository layout

| Layer | Path | Purpose |
|---|---|---|
| Contracts & config | `packages/drone-contracts/`, `packages/dynamic-config-loader/` | Frozen Pydantic v2 contracts, generated JSON/TS/Zod artifacts, Ed25519-signed 6-layer tightest-wins config |
| Flight control & safety | `packages/drone-fc-bridge/`, `-failsafe-monitor/`, `-control-arbiter/`, `-safety-guardrails/` | 4 FC adapters, energy/failsafe watchdogs, 11-state arbiter, 3D geofence + A\* RTH |
| Autonomy & skills | `packages/drone-obstacle-avoid/`, `-scene-env-classifier/`, `-flight-skill-library/`, `-agentic-flight-director/` | VFH/VO avoidance, scene classifier, 6 MVP + enterprise skills, PII-scrubbed LLM planner |
| Capture & media | `packages/video-360-stitcher/`, `-mission-bundle-sdk/`, `-vision-subject-tracker/`, `-media-beat-director/`, `-privacy-compliance/`, `-ai-reframe-engine/` | Cubemap stitching, crash-safe recorder, ByteTrack + Re-ID, beat sync, DPDP blur/erasure, 9:16 reframe presets |
| Services & infra | `services/`, `infra/` | Gateway + companion + cloud API + render worker, CI gates, observability, OTA, KEDA |
| Operator & admin web | `apps/operator-pwa/`, `apps/policy-studio/` | Cockpit (joystick, E-STOP, Go/No-Go gate, voice), Policy Studio |
| Simulation & docs | `sim/`, `docs/` | 4 ENU worlds, `x500_360cam` rig, chaos injector, design/safety/compliance docs |

---

## 8. Further reading

* [`docs/architecture/misalignment_remediation.md`](docs/architecture/misalignment_remediation.md) — the 17 misalignments, what changed, and the evidence
* [`docs/architecture/component_decomposition.md`](docs/architecture/component_decomposition.md) — 88-component map with the reusable/domain split
* [`docs/architecture/production_hardening_audit.md`](docs/architecture/production_hardening_audit.md) — prioritized findings + fixes
* [`docs/setup_build_run_guide.md`](docs/setup_build_run_guide.md) — long-form build/run guide
* [`docs/architecture/adr-001-safety-kernel-isolation.md`](docs/architecture/adr-001-safety-kernel-isolation.md) — safety-kernel boundary
* [`docs/safety_case/`](docs/safety_case/) — STPA/FMEA, HIL and field-test protocols
* [`docs/compliance/`](docs/compliance/) — DGCA/DPDP launch checklists, DPIA, unit economics
