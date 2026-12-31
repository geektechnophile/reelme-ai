# drone-reel-me — Complete From-Scratch Setup, Build & Run Guide

This document provides step-by-step instructions to set up **drone-reel-me** from a clean machine, generate contracts, run every verification gate, launch the gateway, UI shells, database, simulation twin, containers, observability, and prepare the physical hardware HIL bench.

Every path, command, port, environment variable, and known limitation below is verified against the repository at branch `arena/6979dc52-reelme-ai` (`0f6cd6d`).

---

## Table of Contents
1. [Host Profiles & Prerequisites](#1-host-profiles--prerequisites)
2. [Clone & Repository Layout](#2-clone--repository-layout)
3. [Install Python & Node.js Dependencies](#3-install-python--nodejs-dependencies)
4. [Contract Code Generation](#4-contract-code-generation)
5. [Verify Everything (Lint, Types, Tests, Coverage, Soak)](#5-verify-everything-lint-types-tests-coverage-soak)
6. [Environment Variables & Local Secrets](#6-environment-variables--local-secrets)
7. [Run the FastAPI `/v1/` Real-Time Gateway](#7-run-the-fastapi-v1-real-time-gateway)
8. [Run the Operator Cockpit PWA & Policy Studio UI Shells](#8-run-the-operator-cockpit-pwa--policy-studio-ui-shells)
9. [Run Core Sim, Chaos, Telemetry, Storage, Worker & OTA Modules (No Docker)](#9-run-core-sim-chaos-telemetry-storage-worker--ota-modules-no-docker)
10. [Run the Full Digital Twin Stack (Docker + PX4 + Gazebo + ROS 2 + TLS + TURN)](#10-run-the-full-digital-twin-stack-docker--px4--gazebo--ros-2--tls--turn)
11. [Set Up PostgreSQL + PostGIS Multi-Tenant Database](#11-set-up-postgresql--postgis-multi-tenant-database)
12. [Container Build, Kubernetes/KEDA, Observability & Release Security](#12-container-build-kuberneteskeda-observability--release-security)
13. [Hardware Handoff, HIL Bench & Field-Test Protocol (Gate 5B / 6)](#13-hardware-handoff-hil-bench--field-test-protocol-gate-5b--6)
14. [Known Gotchas & Troubleshooting](#14-known-gotchas--troubleshooting)

---

## 1. Host Profiles & Prerequisites

### 1.1 Compute / Deployment Profiles
| Profile | Target Hardware | OS / Arch | Hardware NVENC | Role |
|---|---|---|---|---|
| **Local CI / Software Dev** | Any laptop / VM | Linux / macOS / WSL2 | Optional | All 16 packages, unit/scenario tests, gateway, PWA tests |
| **Profile A (Digital Twin)** | Workstation + RTX 4070 (8 GB+) | WSL2 Ubuntu 24.04 / `amd64` | **Yes** (`h264_nvenc` / `hevc_nvenc`) | Gazebo Harmonic + PX4 SITL + ROS 2 Jazzy + local stitch/reframe |
| **Profile B1 (Backpack Edge)** | Raspberry Pi 5 (8 GB) / Jetson Orin Nano Super | Linux / `arm64` | **NO (Excluded!)** | Telemetry/control/beacon relay + `CloudOffloadEncoderAdapter` only |
| **Profile B2 (Pro Edge)** | Jetson Orin NX (16 GB) / AGX Orin | JetPack / Ubuntu `arm64` | **Yes** (`hevc_nvenc`) | Onboard real-time encode, perception, LiDAR avoidance, A/B OTA |
| **Profile C (Cloud GPU)** | Cloud GPU cluster (K8s + KEDA) | Linux + CUDA / `amd64` | **Yes** | Async 360° stitching, privacy blur, 9:16 reel rendering |

> **Hardware Exclusion Rule (`docs/hardware_handoff/arm64_deployment_manifests.yaml`):** Never assign `h264_nvenc` or `hevc_nvenc` to a **Jetson Orin Nano** or **Raspberry Pi 5** — neither has hardware NVENC silicon.

### 1.2 Required & Optional Tooling
| Tool | Version | Required For |
|---|---|---|
| Git | 2.40+ | Cloning and version control |
| Python | `>= 3.11` (CI/Docker uses `3.11`) | All 16 packages, services, CI scripts, pytest |
| `uv` | Latest (`astral.sh/uv`) | Locked workspace virtual environment (`.venv/`) |
| Node.js + npm | Node `22` (matches `.github/workflows/ci.yml`) | `apps/operator-pwa` & `apps/policy-studio` TS checks/tests |
| `make` | GNU Make | Convenience targets (`lint`, `typecheck`, `test`, `sim-up`) |
| Docker Engine + Compose v2 | Latest | Digital Twin (`sim/docker-compose.yml`), Postgres/PostGIS, `Dockerfile` |
| NVIDIA Container Toolkit | Latest (Profile A/C) | GPU reservation for Gazebo & cloud render workers |
| `mkcert` | Latest | Local TLS 1.3 certs for smartphone PWA/Mic/WebRTC Secure Context |
| `psql` | 15+ | Applying PostGIS schema migration |
| `ffmpeg` / `ffprobe` | 6+ (with NVENC on Profile A/B2/C) | Real video stitch/encode/`ffprobe` validation |
| `syft`, `trivy`, `cosign` | Latest | Local SBOM, CVE scanning, and container image signing |
| `kubectl` + KEDA | Latest (Profile C) | Applying `infra/k8s/render-worker-scaledobject.yaml` |
| QGroundControl | Latest (Profile B1/B2) | Loading `docs/hardware_handoff/drone_reel_me.params` onto Pixhawk |

### 1.3 Quick Install on Fresh Ubuntu 24.04 (or WSL2)
```bash
sudo apt-get update
sudo apt-get install -y git make curl ca-certificates build-essential python3.11 python3.11-venv jq postgresql-client ffmpeg

# Install uv (Python package & workspace manager)
curl -LsSf https://astral.sh/uv/install.sh | sh
source "$HOME/.local/bin/env"

# Install Node.js 22 (via NodeSource or nvm)
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
sudo apt-get install -y nodejs

# Optional: mkcert (for local HTTPS dev certs on phone)
sudo apt-get install -y libnss3-tools mkcert
```

---

## 2. Clone & Repository Layout

```bash
git clone https://github.com/geektechnophile/reelme-ai.git
cd reelme-ai
git status
```

Key directories:
```text
.
├── packages/                  # 16 editable Python workspace packages (contracts → reframe)
├── apps/
│   ├── drone_reel_me/         # Follow controller pose provider ABC
│   ├── operator-pwa/          # Cockpit PWA (TS/Zod/Vitest, offline SW, index.html shell)
│   └── policy-studio/         # Policy governance UI shell & preview logic
├── services/
│   ├── gateway/               # Hardened FastAPI /v1/ gateway, JWT/RBAC, lease mutex, WebRTC signaling
│   ├── cloud_api/             # PostGIS RLS SQL migration, KMS S3 isolation, policy & fleet ops
│   └── render_worker/         # Async render queue, idempotency, DLQ & auto-refund credits
├── infra/
│   ├── ci/                    # Boundary check, zero-hardcoding check, codegen, compat, soak runner
│   ├── cicd/                  # release_promotion.yml (Syft/Trivy/Cosign -> staging -> canary -> prod)
│   ├── k8s/                   # KEDA SQS ScaledObject for render workers
│   ├── observability/         # Black-box ledger, PII-scrubbed OTel logger, Prometheus alerts, Grafana JSON
│   └── ota/                   # Signed A/B OTA updater with airborne lockout & rollback
├── sim/                       # Docker Compose twin, 4 ENU worlds, x500_360cam, 20-fault chaos injector
├── tests/                     # Unit, scenario (Gate 1/3/5, 56 red-team prompts), Gate 4 metrics
├── docs/                      # v2.1 BRD/HLD/LLD, ADRs, Jira/Linear CSVs, BOM/PX4/ARM64/DGCA/DPDP pack
├── Dockerfile                 # Multi-stage python:3.11-slim container for gateway
├── Makefile                   # lint, typecheck, test, codegen-contracts, check-codegen, security-scan, sim-up
├── pyproject.toml             # uv workspace + ruff + strict mypy + pytest/coverage config
└── uv.lock                    # Locked Python dependencies
```

---

## 3. Install Python & Node.js Dependencies

### 3.1 Python Workspace (`.venv/`)
```bash
# Create .venv and install all 16 workspace packages (editable) + the gateway web stack
# (fastapi, uvicorn, httpx are declared in pyproject.toml and pinned in uv.lock) + dev tooling.
uv lock --check          # proves pyproject.toml and uv.lock agree (CI gate)
uv sync --frozen --all-packages --dev

# Sanity-check installed versions
.venv/bin/python -c "import drone_contracts, fastapi, uvicorn, pydantic, yaml, cryptography, jsonschema; print('Python env OK')"
```

### 3.2 Operator PWA Node Dependencies
```bash
npm --prefix apps/operator-pwa ci
```
*(No separate `package.json` exists in `apps/policy-studio/`; its TypeScript file is checked using the `tsc` binary installed under `apps/operator-pwa/node_modules/.bin/tsc`.)*

---

## 4. Contract Code Generation

`packages/drone-contracts` (`v1.1.0`) is the single source of truth for all schemas. It generates **18 artifacts** (JSON Schemas under `packages/drone-contracts/schemas/` and TypeScript/Zod validators under `apps/operator-pwa/src/contracts/generated/`).

```bash
# Regenerate all 18 JSON Schema + TypeScript/Zod artifacts (run whenever contracts change)
make codegen-contracts

# Verify generated artifacts are fresh (used in CI)
make check-codegen

# Verify /v1/ schema backward compatibility
.venv/bin/python infra/ci/check_protocol_compat.py
```

Expected output:
```text
[codegen_contracts] OK — verified 18 contract artifacts (v1.1.0).
[check_protocol_compat] OK — /v1/ schemas valid & backward compatible (v1.1.0).
```

---

## 5. Verify Everything (Lint, Types, Tests, Coverage, Soak)

Run the exact CI suite locally using `Makefile` targets:

```bash
# 1. Ruff + import boundaries + zero-hardcoding + ESLint
make lint

# 2. Strict MyPy (86 source files) + Operator PWA tsc --noEmit
make typecheck

# 3. Pytest (branch coverage >= 90% enforced) + protocol compat + Vitest
make test

# 4. Strict TypeScript check on Policy Studio entry module
apps/operator-pwa/node_modules/.bin/tsc --noEmit --strict \
  --target ES2022 --module ESNext --moduleResolution bundler \
  apps/policy-studio/src/index.ts

# 5. Quick RSS-drift soak smoke check
.venv/bin/python infra/ci/run_soak_check.py --duration-s 0.25

# 6. Validate all YAML and JSON configs across the repository
.venv/bin/python -c "
import json, pathlib, yaml
for p in sorted(pathlib.Path('.').rglob('*.y*ml')):
    if 'node_modules' not in p.parts and '.venv' not in p.parts:
        yaml.safe_load(p.read_text(encoding='utf-8'))
for jp in [
    'infra/observability/grafana_dashboard.json',
    'sim/models/x500_360cam/cubemap_rig.json',
    'apps/operator-pwa/manifest.webmanifest',
]:
    json.loads(pathlib.Path(jp).read_text(encoding='utf-8'))
print('[config-validation] OK — all YAML & JSON configs valid')
"

# 7. Validate sim launch script without Docker
bash sim/scripts/launch_sim.sh --world park --profile micro_under_2kg --dry-run
```

### Expected Baseline Results
- `ruff check` — **All checks passed**
- `check_import_boundaries.py` — **OK**
- `check_kit_boundaries.py` — **OK (kit has zero domain/service imports)**
- `check_zero_hardcoding.py` — **OK**
- `check_rls_coverage.py` — **OK (16 tenant tables forced-RLS guarded)**
- `check_iac.py` — **OK (terraform modules + helm chart hardening invariants hold)**
- `mypy --strict --explicit-package-bases` — **Success: no issues found in 137 source files**
- `codegen_contracts.py --check` — **OK (19 artifacts, v1.1.0)**
- `check_protocol_compat.py` — **OK (v1.1.0)**
- `pytest --cov-branch --cov-fail-under=90` — **311 passed, 1 skipped · ≥90% branch coverage** *(the skip is the live-Postgres RLS test; set `REELME_TEST_DATABASE_URL` to run it)*
- `apps/operator-pwa` (`eslint`, `tsc --noEmit`, `vitest run`) — **3 test files, 16 tests passed**
- `apps/policy-studio/src/index.ts` strict `tsc` — **0 errors**
- `run_soak_check.py --duration-s 0.25` — **`rss_drift_pct <= 5.0%`, `"passed": true`**

---

## 6. Environment Variables & Local Secrets

**[`.env.example`](../.env.example) is the single source of truth** — it is annotated, grouped
and complete; `services/platform/settings.py` validates every value at startup and aborts with
the variable name plus the rule that failed (values are never echoed).

```bash
cp .env.example .env
sed -i "s|^REELME_JWT_SECRET=.*|REELME_JWT_SECRET=$(openssl rand -hex 32)|" .env
set -a && . ./.env && set +a
```

Never commit secrets to Git. `.env` is git-ignored; `.env.example` contains names and safe
local defaults only.

| Variable | Read By | Default / Requirement | Example (Dev Only) |
|---|---|---|---|
| `REELME_JWT_SECRET` | `services/gateway/app.py` | **Required (`>= 16` bytes)** when calling `create_gateway_app()` without passing `jwt_secret=` | `$(openssl rand -hex 32)` |
| `REELME_STUN_URL` | `services/gateway/webrtc/signaling.py` | `stun:stun.local:3478` | `stun:localhost:3478` |
| `REELME_TURN_URL` | `services/gateway/webrtc/signaling.py` | Optional (`None`) | `turn:localhost:3478` |
| `REELME_TURN_USER` | `services/gateway/webrtc/signaling.py` | Optional (`None`) | `devuser` |
| `REELME_TURN_PASSWORD` | `services/gateway/webrtc/signaling.py` | Optional (`None`) | `$(openssl rand -hex 16)` |
| `COTURN_SHARED_SECRET` | `sim/configs/coturn/turnserver.conf` | Required by `coturn` in staging/prod | `$(openssl rand -hex 24)` |
| `DRM_WORLD` | `sim/docker-compose.yml` / `launch_sim.sh` | `park` (`park\|alley\|beach\|obstacle_course`) | `park` |
| `DRM_AIRFRAME_PROFILE` | `sim/docker-compose.yml` / `launch_sim.sh` | `micro_under_2kg` (`nano_lite\|micro_under_2kg\|small_over_2kg\|sport_action`) | `micro_under_2kg` |
| `DRM_GZ_HEADLESS` | `sim/docker-compose.yml` / `launch_sim.sh` | Empty (GUI) or `-s --headless-rendering` | `-s --headless-rendering` |
| `PX4_SIM_MODEL` | `sim/docker-compose.yml` (`px4_sitl`) | Follows `DRM_AIRFRAME_PROFILE` | `micro_under_2kg` |
| `PX4_GZ_WORLD` | `sim/docker-compose.yml` (`px4_sitl`) | Follows `DRM_WORLD` | `park` |
| `PX4_SYS_AUTOSTART` | `sim/docker-compose.yml` (`px4_sitl`) | `"4001"` | `"4001"` |
| `MAVLINK_SIGNING_REQUIRED` | `sim/docker-compose.yml` (`px4_sitl`) | `"1"` | `"1"` |
| `REELME_RENDER_QUEUE_URL` | `infra/k8s/render-worker-scaledobject.yaml` | Required at `kubectl apply` time | `https://sqs.<region>.amazonaws.com/<acct>/reelme-render` |
| `REELME_AWS_REGION` | `infra/k8s/render-worker-scaledobject.yaml` | Required at `kubectl apply` time | `ap-south-1` |

```bash
export REELME_JWT_SECRET="$(openssl rand -hex 32)"
export REELME_STUN_URL="stun:localhost:3478"
export REELME_TURN_URL="turn:localhost:3478"
export REELME_TURN_USER="devuser"
export REELME_TURN_PASSWORD="$(openssl rand -hex 16)"
export COTURN_SHARED_SECRET="$(openssl rand -hex 24)"
```

---

## 7. Run the FastAPI `/v1/` Real-Time Gateway

> **Important Factory Note:** `services/gateway/app.py` defines a factory function `create_gateway_app() -> tuple[FastAPI, GatewayRuntime]`, **not** a module-level `app` variable. Start `uvicorn` with a tiny inline Python wrapper (below), and bind to `0.0.0.0` if accessing from another device on the LAN or a live preview proxy.

### 7.1 Start the Gateway
```bash
export REELME_JWT_SECRET="$(openssl rand -hex 32)"

# Start on port 8000 (matches Caddyfile /v1/* proxy) — bind 0.0.0.0 for LAN/preview access
.venv/bin/python -c '
import os, uvicorn
from services.gateway.app import create_gateway_app
app, _runtime = create_gateway_app(
    allowed_origins=("https://localhost:8443", "http://localhost:5173"),
)
uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
'
```
*(Interactive OpenAPI docs are available at `http://localhost:8000/docs` while running.)*

### 7.2 Mint a Test JWT & Exercise Endpoints
Open a second terminal with the **same** `REELME_JWT_SECRET`:
```bash
TOKEN=$(.venv/bin/python -c '
import os
from services.gateway.auth import Role, issue_jwt
print(issue_jwt(
    secret=os.environ["REELME_JWT_SECRET"].encode(),
    sub="pilot_01",
    tenant_id="tnt_dev",
    role=Role.PILOT,
    ttl_s=3600,
))
')

# Acquire exclusive single-pilot control lease
curl -s -X POST http://localhost:8000/v1/auth/lease \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"force_takeover": false}' | jq .

# Send a guarded prompt to the AI Flight Director stub
curl -s -X POST http://localhost:8000/v1/agent/prompt \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Orbit me smoothly at 4 meters"}' | jq .
```

### 7.3 Complete Gateway API Surface
- **REST (`POST`, Bearer JWT required):**
  - `/v1/auth/lease` — single-pilot mutex + epoch fencing token
  - `/v1/preflight/submit` — evaluates Go/No-Go checklist & stores attestation digest
  - `/v1/arm` — requires `PILOT` / `SAFETY_SUPERVISOR` / `ADMIN` + cleared preflight (`412` otherwise)
  - `/v1/subject/select` — selects `SubjectSelection` track
  - `/v1/agent/prompt` — queues sanitized prompt with policy SHA-256 hash
  - `/v1/stt/transcribe` — STT transcription fallback endpoint (`en-IN` default)
  - `/v1/plan/control` — `pause | resume | skip_step | retry_shot | stop_recording | abort_salvage`
- **WebSockets (`?token=<JWT>` required):**
  - `/v1/ws/control` — heartbeat + lease/epoch + replay/nonce guard
  - `/v1/ws/telemetry` — returns latest `TelemetryFrame` JSON
  - `/v1/ws/signaling` — WebRTC SDP/ICE signaling via `WebRtcSignalingHub`

---

## 8. Run the Operator Cockpit PWA & Policy Studio UI Shells

> **Current UI Status:** `apps/operator-pwa/index.html` and `apps/policy-studio/index.html` are **static HTML UI shells**, and `apps/operator-pwa/src/index.ts` (`CockpitController`) + `apps/policy-studio/src/index.ts` (`evaluatePolicyDraft`) are **headless TypeScript modules** tested with Vitest and `tsc --noEmit`. **No Vite/esbuild bundler script is configured yet** in `apps/operator-pwa/package.json`.

### 8.1 Preview the Static UI Shells Locally
```bash
# Serve Operator Cockpit PWA on :5173 (matches Caddyfile fallback proxy)
.venv/bin/python -m http.server 5173 --bind 0.0.0.0 --directory apps/operator-pwa

# In another terminal, serve Policy Studio on :5174
.venv/bin/python -m http.server 5174 --bind 0.0.0.0 --directory apps/policy-studio
```

Open:
- Operator Cockpit PWA: `http://localhost:5173/` (or `https://localhost:8443/` behind Caddy TLS — **HTTPS is required on physical phones** for Microphone, Wake Lock, Service Worker, and WebRTC!)
- Policy Studio: `http://localhost:5174/`

### 8.2 Service Worker Offline Cache Rules (`apps/operator-pwa/src/sw.ts`)
- Caches static shell assets only (`/`, `/index.html`, `/manifest.webmanifest`).
- Strictly **excludes** live/safety endpoints: `/v1/ws/`, `/v1/arm`, `/v1/telemetry`, `/v1/plan/`, `/v1/preflight/`, `/v1/agent/`, and `/v1/stt/`.

### 8.3 Next Step to Wire Interactive DOM Bundling (Optional)
If you want live browser DOM bindings calling the running gateway, install Vite in `apps/operator-pwa` (`npm --prefix apps/operator-pwa install -D vite`), add a `src/main.ts` that attaches DOM listeners to `CockpitController`, add `"dev": "vite --host 0.0.0.0 --port 5173"` with a `/v1` proxy to `http://localhost:8000`, and reference `<script type="module" src="/src/main.ts"></script>` in `index.html`.

---

## 9. Run Core Sim, Chaos, Telemetry, Storage, Worker & OTA Modules (No Docker)

All of these run immediately inside `.venv/` with zero external hardware or Docker:

### 9.1 Run Gate 5 Chaos Trial & Generate Ed25519-Signed Scorecard
```bash
.venv/bin/python -c '
import importlib.util, sys
spec = importlib.util.spec_from_file_location("injector", "sim/chaos-fault-injector/injector.py")
assert spec is not None and spec.loader is not None
mod = importlib.util.module_from_spec(spec)
sys.modules["injector"] = mod
spec.loader.exec_module(mod)
print("Loaded chaos injector:", [k for k in dir(mod) if k.startswith(("Fault", "Trial", "simulate", "build_signed"))])
'
```
*(Because `sim/chaos-fault-injector` contains hyphens, load it via `importlib.util.spec_from_file_location` — the exact pattern used in `tests/scenarios/test_gate5_certification.py`.)*

To run the full Gate 5 Monte Carlo Rule-of-Three certification test directly:
```bash
.venv/bin/pytest tests/scenarios/test_gate5_certification.py -v
```

### 9.2 Run Individual Phase/Gate Test Suites
```bash
.venv/bin/pytest tests/scenarios/test_gate1_follow.py -v          # Gate 1: Kalman follow KPIs
.venv/bin/pytest tests/scenarios/test_adversarial_prompts.py -v   # 56/56 prompt-injection red-team suite
.venv/bin/pytest tests/scenarios/test_gate3_mission_bundle.py -v  # Gate 3: 40/40 SIGKILL WAL recovery
.venv/bin/pytest tests/metrics/test_gate4_reels.py -v             # Gate 4: 9:16 reels & privacy metrics
.venv/bin/pytest tests/unit/test_ota_and_fleet_ops.py -v          # Signed A/B OTA + fleet lifecycle
.venv/bin/pytest tests/unit/test_observability_and_soak.py -v     # PII-scrubbed OTel + soak runner
```

### 9.3 Run PII-Scrubbed Structured Logger & Memory Soak Runner
```bash
# 0.5 s local sanity check (CI runs 5 s; staging 24 h soak uses --duration-s 86400)
.venv/bin/python infra/ci/run_soak_check.py --duration-s 0.5 --max-drift-pct 5.0

# Demo PII-scrubbed JSON log formatting
.venv/bin/python -c '
from infra.observability.telemetry import TraceContext, format_structured_log
ctx = TraceContext.new(correlation_id="cor_demo_01", mission_id="msn_demo_01")
print(format_structured_log(
    service="gateway",
    level="INFO",
    message="pilot contact user@example.com at 13.6288,79.4192",
    ctx=ctx,
))
'
```

---

## 10. Run the Full Digital Twin Stack (Docker + PX4 + Gazebo + ROS 2 + TLS + TURN)

Requires **Profile A** host (Docker Engine, Compose v2, NVIDIA GPU + NVIDIA Container Toolkit, `mkcert`).

### 10.1 Generate Local TLS 1.3 Certificates (Required for Phone PWA / Mic / WebRTC)
```bash
# Pass your host LAN IP so a physical smartphone on the same Wi-Fi can connect over HTTPS
bash sim/scripts/gen_local_tls.sh 192.168.1.50
```
Certs are written to `infra/tls/dev.pem` and `infra/tls/dev-key.pem`. On each test smartphone, trust `mkcert`'s `rootCA.pem` once (`mkcert -CAROOT` prints its location).

### 10.2 Set `COTURN_SHARED_SECRET` & Launch the Stack
```bash
export COTURN_SHARED_SECRET="$(openssl rand -hex 24)"

# Option A: via Makefile (defaults: WORLD=park, PROFILE=micro_under_2kg)
make sim-up WORLD=park PROFILE=micro_under_2kg

# Option B: headless rendering (CI / GPU server without display)
make sim-up WORLD=obstacle_course PROFILE=sport_action HEADLESS=1

# Option C: direct script invocation
bash sim/scripts/launch_sim.sh --world alley --profile nano_lite --headless
```

Available options:
- **Worlds (`sim/worlds/*.sdf`):** `park`, `alley`, `beach`, `obstacle_course`
- **Airframe Profiles (`sim/models/x500_360cam/profiles/*.yaml`):** `nano_lite`, `micro_under_2kg`, `small_over_2kg`, `sport_action`

### 10.3 Services & Ports Started by `sim/docker-compose.yml`
| Container | Pinned Image Tag | Ports | Healthcheck |
|---|---|---|---|
| `drm_px4_sitl` | `px4io/px4-dev-simulation-noble:2024-11-15` | `127.0.0.1:14540, 14550, 14580/udp` | `/proc/1/status` |
| `drm_gazebo` | `ghcr.io/osrf/gazebo:harmonic-8.8.0` | Internal (`sim_net`) | `gz topic -l \| grep /clock` |
| `drm_ros_gz_bridge` | `osrf/ros:jazzy-desktop-full-20241101` | Internal (`sim_net`) | `ros2 topic list \| grep /clock` |
| `drm_caddy_tls` | `caddy:2.9.1-alpine` | `8443/tcp` (HTTPS TLS 1.3) | `https://localhost:8443/healthz` |
| `drm_coturn` | `coturn/coturn:4.6.3-r0` | `3478/tcp+udp`, `49152-49200/udp` | `pgrep turnserver` |

> **Security Note (`BR-26`):** After your first authenticated pull on the build host, pin exact `@sha256:...` digests in `sim/docker-compose.yml` before using in CI/staging.

### 10.4 Inspect & Stop the Twin Stack
```bash
docker compose -f sim/docker-compose.yml ps
docker compose -f sim/docker-compose.yml logs -f gazebo px4_sitl
curl -k https://localhost:8443/healthz

# Stop and remove containers
docker compose -f sim/docker-compose.yml down
```

---

## 11. Set Up PostgreSQL + PostGIS Multi-Tenant Database

```bash
# Start a local PostGIS instance
docker run -d --name reelme-postgis \
  -e POSTGRES_DB=reelme \
  -e POSTGRES_USER=reelme \
  -e POSTGRES_PASSWORD=change_me_local_only \
  -p 127.0.0.1:5432:5432 \
  postgis/postgis:16-3.4

# Wait until ready, then apply the initial schema migration
until pg_isready -h 127.0.0.1 -p 5432 -U reelme; do sleep 1; done
PGPASSWORD=change_me_local_only psql -h 127.0.0.1 -p 5432 -U reelme -d reelme \
  -f services/cloud_api/db/migrations/0001_initial_schema.sql

# Verify all 18 tables exist
PGPASSWORD=change_me_local_only psql -h 127.0.0.1 -p 5432 -U reelme -d reelme -c '\dt'
```

Tables created (`18` total): `tenants`, `orgs`, `roles`, `users`, `drones`, `creator_style_profiles`, `missions`, `bundles`, `segments`, `reels`, `consent_ledger`, `audit_ledger`, `entitlements`, `usage_events`, `billing_invoices`, `refund_credits`, `fleet_assignments`, `airspace_slot_reservations`.
- **Row-Level Security (RLS)** is enabled on `missions`, `bundles`, `segments`, and `reels`.
- Enterprise fleet tables (`fleet_assignments`, `airspace_slot_reservations`) are gated by feature flag `enterprise_fleet`.

---

## 12. Container Build, Kubernetes/KEDA, Observability & Release Security

### 12.1 Build & Run the Gateway Container (`Dockerfile`)

The image is a **multi-stage, non-root, healthchecked** build:

| Property | Implementation |
|---|---|
| Reproducible deps | `uv sync --frozen --all-packages --no-install-project` against the committed `uv.lock`; the build fails if the lock drifts |
| Pinned toolchain | `ARG PYTHON_IMAGE=python:3.11-slim-bookworm` + `ARG UV_VERSION=0.14.0` (pass a digest for immutable deploys) |
| Small runtime | builders/wheels stay in stage 1; stage 2 has no compiler and no pip cache |
| Non-root | `USER 10001:10001`, files owned by root and read-only to the app |
| Signal handling | `tini` as PID 1 → SIGTERM reaches uvicorn, graceful drain bounded by `REELME_SHUTDOWN_GRACE_S` |
| Health | `HEALTHCHECK` polls `/readyz` (readiness, not the ledger-scanning `/v1/healthz`) |
| Entrypoint | `python -m services.gateway.main` → configuration is validated before the socket opens |

```bash
docker build -t reelme-gateway:dev .            # or: make docker-build
docker run --rm -p 8080:8080 --env-file .env reelme-gateway:dev
# non-root + probes verified automatically by:  make docker-smoke   (also a CI job)

# Immutable deploy (digest-pinned base, digest-pinned image tag recommended):
docker build \
  --build-arg PYTHON_IMAGE=python:3.11.10-slim-bookworm@sha256:<digest> \
  --build-arg UV_VERSION=0.14.0 -t reelme-gateway:0.2.0 .
```

### 12.2 Kubernetes + KEDA GPU Render-Worker Autoscaler
```bash
export REELME_RENDER_QUEUE_URL="https://sqs.ap-south-1.amazonaws.com/<account-id>/reelme-render"
export REELME_AWS_REGION="ap-south-1"

envsubst < infra/k8s/render-worker-scaledobject.yaml | kubectl apply -f -
kubectl get scaledobject -n reelme-prod reelme-render-worker-scaler
```
Scales `reelme-render-worker` from `1` to `16` replicas on SQS queue length (`3` messages/replica, `pollingInterval: 15s`, `cooldownPeriod: 300s`).

### 12.3 Observability (Prometheus Alerts + Grafana Dashboard)
- **Prometheus alert rules:** load `infra/observability/prometheus_alerts.yml` (alerts: `BlackBoxLedgerTampered`, `GatewayControlLatencyHigh`, `RenderQueueDlqNonEmpty`, `WebRtcPacketLossHigh`).
- **Grafana dashboard:** import `infra/observability/grafana_dashboard.json` directly into Grafana (**Dashboards → Import → Upload JSON file**).
- **24 h staging soak test:**
  ```bash
  .venv/bin/python infra/ci/run_soak_check.py --duration-s 86400 --max-drift-pct 5.0
  ```

### 12.4 Supply-Chain Security & Release Promotion
- Local scan (uses `trivy` and `syft` if installed):
  ```bash
  make security-scan
  ```
- Automated CI/CD promotion: `.github/workflows/ci.yml` runs on every PR/push, and `infra/cicd/release_promotion.yml` defines tag-triggered promotion (`v*`) using:
  - `anchore/sbom-action@v0` (CycloneDX SBOM)
  - `aquasecurity/trivy-action@0.28.0` (`exit-code: "1"` on `HIGH,CRITICAL`)
  - `sigstore/cosign-installer@v3.7.0` (keyless OIDC image signing)
  - Promotion order: `sbom_trivy_cosign` → `staging` → `prod-canary` (5%) → `production`.
  - Requires GitHub repository variable `vars.REGISTRY_IMAGE` configured for tagged builds.

---

## 13. Hardware Handoff, HIL Bench & Field-Test Protocol (Gate 5B / 6)

> **Safety Gate:** Do **NOT** create the `v1.0-prod-launch-ready` Git tag until all physical HIL tests and all 4 human sign-offs in `docs/safety_case/gate6_release_readiness.md` are complete.

1. **Assemble Airframe & Dual-Kill-Switch (`docs/hardware_handoff/wiring_and_bom.md`):**
   - Quad X 500 mm (`IP54+`), Pixhawk 6C/6X, **Jetson Orin NX (16 GB) / AGX Orin** *(never Orin Nano for NVENC)*, ELRS 900 MHz / Herelink RF TX/RX, dedicated ESC power/PWM hardware motor-cut relay wired to RF **CH8** (bypasses companion OS).
2. **Flash Frozen PX4 Parameters (`docs/hardware_handoff/drone_reel_me.params`):**
   - Connect Pixhawk via USB to **QGroundControl → Vehicle Setup → Parameters → Tools → Load from file**, select `docs/hardware_handoff/drone_reel_me.params`, reboot, and verify `GF_ACTION=2`, `GF_MAX_HOR_DIST=300.0`, `GF_MAX_VER_DIST=100.0`, `COM_KILL_SWITCH=1`, `BAT_LOW_THR=0.25`, `BAT_CRIT_THR=0.18`, `BAT_EMERGEN_THR=0.12`.
3. **Execute Gate 5B Bench & Progressive Flight Protocol (`docs/safety_case/gate5b_hil_and_field_test_protocol.md`):**
   - **HIL Bench:** ≥50 Hz MAVLink2 SHA-256 signed commands, 30 min thermal soak `<85 °C`, oscilloscope-verified hardware kill-switch latency **`<50 ms`**.
   - **Stage 1:** Tethered rig bench test (thrust/PID/kill-switch).
   - **Stage 2:** Net-enclosed indoor/cage flight (`AUTO_FOLLOW`, `OBSTACLE_BRAKE`, Wi-Fi blackout RTH).
   - **Stage 3:** Open-field Green Zone VLOS trial (licensed PIC + visual observer + DigitalSky check).
   - **Stage 4:** Beta entry criteria + hull/liability insurance bound.
4. **Complete Regulatory & Executive Sign-Offs:**
   - `docs/compliance/dgca_launch_checklist.md` (DGCA Drone Rules 2021)
   - `docs/compliance/dpdp_launch_checklist.md` (DPDP Act 72 h playbook, consent & erasure)
   - `docs/safety_case/gate6_release_readiness.md` (CEO, General Counsel/DPO, CISO, Chief Safety Officer/PIC)

---

## 14. Known Gotchas & Troubleshooting

| Symptom / Gotcha | Cause | Resolution |
|---|---|---|
| `ModuleNotFoundError: No module named 'fastapi'` or `'uvicorn'` after `uv sync` | A stale `.venv` predating the lockfile fix (the pre-hardening `uv.lock` omitted `fastapi`/`uvicorn`/`httpx`) | `uv lock --check && uv sync --frozen --all-packages --dev` — the lock now pins the web stack |
| `Error loading ASGI app. Attribute "app" not found in module "services.gateway.app"` | `services/gateway/app.py` exports the factory `create_gateway_app()` returning `(app, runtime)`; the ASGI module is `services/gateway/main.py` | Run `python -m services.gateway.main`, or point uvicorn at `services.gateway.main:app` |
| `ValueError: Gateway jwt_secret must be >= 16 bytes` | `REELME_JWT_SECRET` unset or too short | `export REELME_JWT_SECRET="$(openssl rand -hex 32)"` |
| Caddy returns `502` on `/v1/*` or `/ws/*` | Resolved (misalignment #16): the `Caddyfile` now routes every hop to the env-templated `COMPANION_UPSTREAM` (default `companion:8000`), matching the port the gateway actually binds (`PORT`, default `8080` locally, `8000` in compose) | If you override `PORT`, set `COMPANION_UPSTREAM=<service>:<port>` too — one value drives both |
| Phone browser blocks Mic / WebRTC / Service Worker | Non-HTTPS origin breaks Secure Context requirement | Generate certs via `bash sim/scripts/gen_local_tls.sh <LAN_IP>`, trust `rootCA.pem` on the phone, and access `https://<LAN_IP>:8443` |
| Clicking buttons on `apps/operator-pwa/index.html` or `apps/policy-studio/index.html` does nothing | Both are currently static UI shells; logic lives in headless TS modules (`src/index.ts`) with no Vite bundler yet | Add Vite + DOM event binding entry script per [Section 8.3](#83-next-step-to-wire-interactive-dom-bundling-optional) |
| `OTA rejected: unsigned bundle` | `allow_unsigned=False` enforced in `infra/ota/updater.py` | Always sign OTA bundles with the authorized Ed25519 key (`PublicKeyProvider`) |
| `h264_nvenc` / `hevc_nvenc` fails on Jetson Orin Nano or RPi 5 | Those boards lack hardware NVENC silicon | Use `CloudOffloadEncoderAdapter` (`Profile B1`) or upgrade to Jetson Orin NX / AGX (`Profile B2`) |
| `StarletteDeprecationWarning: Using httpx with starlette.testclient` during `pytest` | Upstream Starlette warning | Non-blocking; ignore until upgrading test client dependency |
| `docker compose` fails with GPU reservation error | Host lacks NVIDIA GPU or Container Toolkit | Run without GPU via unit/scenario tests (`make test`), or install `nvidia-container-toolkit` on Profile A host |
| `sim/chaos-fault-injector/injector.py` fails to import directly | Directory name contains hyphens | Load via `importlib.util.spec_from_file_location` (see [Section 9.1](#91-run-gate-5-chaos-trial--generate-ed25519-signed-scorecard)) |
