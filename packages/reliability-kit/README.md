# regulated-robotics-reliability-kit

Zero-domain-import primitives extracted from `drone-reel-me` so they can be reused by any
regulated robotics/autonomy service without dragging in flight, media or privacy vocabulary.

Every module in `src/reliability_kit/` may import **only** the standard library, a small
third-party allow-list (`fastapi`, `starlette`, `httpx`, `pydantic`, `anyio`, `opentelemetry`,
`numpy`, `yaml`, `pyyaml`, `cryptography`) and other `reliability_kit` modules. That rule is
enforced in CI by
`infra/ci/check_kit_boundaries.py`, which fails the build on any import of `drone_*`, `services.*`,
`infra.*`, `apps.*` or a domain package such as `agentic_flight_director`.

## Inventory (extracted components)

| Module | Component | What it owns |
| --- | --- | --- |
| `bounded` | C52 | Bounded dict/list/set + TTL map |
| `errors` | C54 | RFC 9457 problem documents, sanitised 5xx, exception handlers |
| `logging` | C53 | Structured JSON logs, PII/secret redaction |
| `telemetry` | C50 | Trace/correlation context and structured log formatting |
| `otel` | C50 | OpenTelemetry SDK bridge (traces, metrics, OTLP, W3C propagation) |
| `metrics` | C55 | Metric-family registry |
| `middleware` | C56 | Correlation, timeout and access-log middleware |
| `http` | C57 | Pooled upstream client with retries + canonical `CircuitBreaker` |
| `settings` | C51 | Typed env parsing with aggregated, actionable errors |
| `audit` | C49 | Hash-chained, tamper-evident audit ledger over opaque payloads |
| `plugins` | C24 | Signed-allowlist plugin registry + entry-point discovery |
| `crypto/signing` | C86 | Ed25519 detached-signature verification, pluggable key root |
| `ota` | C86 | Signed A/B update state machine with airborne lock and rollback |
| `geometry/frames` | C15 | NED/ENU/FRD/FLU transforms, yaw conventions, altitude datums |
| `conformance` | C18 | Behaviour-contract harness (fresh target per case, full failure report) |
| `tracking/tracker360` | C30 | Wrap-safe 360° association with seam padding |
| `tracking/reid` | C31 | Ephemeral, purgeable re-ID with kinematic gate + ambiguity refusal |
| `classification/scene_env` | C29 | Pluggable scene tagging + tighten-only policy factors |
| `navigation/vio` | C28 | GPS-denied navigation, breadcrumb backtrack, dual-failure escalation |
| `planning/replanner` | C27 | VFH sectors + velocity obstacles + escape A* (thin-wire fusion) |
| `ipc` | C06 | Drop-oldest ring buffer, UDS command channel, companion watchdog |
| `safety/hysteresis` | C07 | Debounce-on-breach / hysteresis-on-clear rule latching |
| `chaos/netem` | C83 | Seeded Gilbert-Elliott link faults + `tc netem` command generation |
| `arbitration/priority` | C05 | Command freshness, total-order tier selection, dual confirmation |
| `physics/energy` | C08 | RTH energy budget (wind + cold penalties) |
| `media/encoders` | C36 | NVENC / x264 / cloud-offload encoder selection |
| `media/ffmpeg` | C37 | Exact ffmpeg/ffprobe command construction + verification |
| `media/cubemap` | C34 | Cubemap compositing, seam blending, v360 command |
| `media/redact` | C46 | Frame redaction primitives (faces/plates/no-capture) |
| `media/detector` | C46 | Pluggable region detector + labelled-corpus recall harness |
| `media/polish` | C41 | LUT/transition/speed-ramp/caption/cover-frame polish |
| `media/export_specs` | C40 | Export-spec + C2PA models, probe verification |
| `media/actions` | C33 | Kinematic action-peak detection for cut points |
| `privacy/consent` | C47 | Purpose-limited consent ledger with guardian gate |
| `privacy/erasure` | C48 | Cascading erasure fan-out and receipt |
| `storage/uploader` | C45 | Resumable multipart upload + offline queue |

## Consumers in this repo

These repo modules are compatibility shims over this package (re-export only), so existing
imports keep working while the implementations live here:

* `services/platform/{bounded,errors,logging,metrics,middleware,http}.py`, `infra/observability/telemetry.py`
* `drone_failsafe_monitor/energy_model.py`
* `video_360_stitcher/{encoder,pipeline,cubemap}.py`
* `privacy_compliance/{dpdp,detector}.py`
* `ai_reframe_engine/{polish,exporter}.py`
* `mission_bundle_sdk/uploader.py`, `sim/netem.py`, `drone_control_arbiter/ipc.py`
* `dynamic_config_loader/signing.py`, `infra/ota/updater.py`
* `drone_fc_bridge/transforms.py` (enum adapter), `vision_subject_tracker/action_events.py`,
  `vision_subject_tracker/tracker360.py` (typed records), `vision_subject_tracker/reid.py`,
  `scene_env_classifier/classifier.py` (policy patch), `drone_obstacle_avoid/{vio_nav,replanner}.py`,
  `drone_failsafe_monitor/monitor.py` (telemetry thresholds),
  `drone_control_arbiter/arbiter.py` (mode machine; arbitration core in the kit),
  `flight_skill_library/base.py` (`SkillRegistry` adapter),
  `drone-control-arbiter/audit.py` (record adapter)

Product *data* deliberately stays with the consumer (preset YAML, export matrix, skin/anatomy
thresholds), so the kit never needs to know which presets or platforms exist.

## Usage

```python
from reliability_kit.errors import ProblemDetail, install_exception_handlers
from reliability_kit.http import CircuitBreaker, UpstreamClient
from reliability_kit.metrics import MetricsRegistry
from reliability_kit.physics.energy import EnergyModelParams, compute_rth_energy_wh
```

## Gates

* `infra/ci/check_kit_boundaries.py` — import purity (no domain modules, no service modules)
* `pytest packages/reliability-kit/tests` — behaviour contracts of every primitive
* `mypy --strict` and `ruff` run over this package in `make typecheck` / `make lint`
| `otel` | C50 | 

## OpenTelemetry

`reliability_kit.otel` is the only module that imports the SDK. It is optional (`pip install
regulated-robotics-reliability-kit[otel]` / the `otel` extra) and every call degrades to a
documented no-op, so a service can ship without an exporter configured.

```python
from reliability_kit.otel import OtelConfig, configure_otel, instrument_fastapi

runtime = configure_otel(OtelConfig.from_env())   # OTEL_EXPORTER_OTLP_ENDPOINT enables OTLP
instrument_fastapi(app, runtime)
...
runtime.shutdown()                                # flush on SIGTERM
```
