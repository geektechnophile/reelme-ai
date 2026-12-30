# regulated-robotics-reliability-kit

Zero-domain-import primitives extracted from `drone-reel-me` so they can be reused by any
regulated robotics/autonomy service without dragging in flight, media or privacy vocabulary.

Every module in `src/reliability_kit/` may import **only** the standard library,
`fastapi`/`starlette`, `httpx`, and other `reliability_kit` modules. That rule is enforced in CI by
`infra/ci/check_kit_boundaries.py`, which fails the build on any import of `drone_*`, `services.*`,
`infra.*`, `apps.*` or a domain package such as `agentic_flight_director`.

## Inventory (extracted components)

| Module | Component | Responsibility |
|---|---|---|
| `bounded.py` | C52 | `TtlMap`, `BoundedSet`, `BoundedList`, `BoundedDict` — memory-capped containers with amortised eviction |
| `errors.py` | C54 | RFC 9457 `ProblemDetail` documents, exception taxonomy, FastAPI handlers that never leak internals |
| `logging.py` | C53 | JSON/text structured logging, correlation + trace context binding, secret/PII redaction filter |
| `telemetry.py` | C50 | W3C `traceparent`/`tracestate` parse & mint, span-id generation, PII scrubbers for log payloads |
| `metrics.py` | C55 | Prometheus registry (counter/gauge/histogram) with per-family cardinality caps and deterministic exposition |
| `middleware.py` | C56 | Pure-ASGI request context, timeout, body cap, CORS, access log — single owner of identity headers |
| `http.py` | C57 | `UpstreamClient` (pooled httpx, split timeouts, bounded retries, malformed-JSON guards) + the single canonical `CircuitBreaker` |
| `physics/energy.py` | C08 | Dynamic Wh RTH/climb/cruise feasibility with SoH, cold-battery and headwind penalties |

## Consumers in this repo

`services/platform/*.py`, `infra/observability/telemetry.py` and
`drone_failsafe_monitor/energy_model.py` are now one-line compatibility shims over this package, so
existing imports keep working while the implementations live here.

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
