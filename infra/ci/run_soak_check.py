"""Memory/drift & real-service latency soak harness (CI runs fast smoke; staging runs --duration-s 86400)."""

from __future__ import annotations

import argparse
import gc
import json
import resource
import time


def run_soak(duration_s: float = 0.5, *, max_drift_pct: float = 5.0) -> dict[str, object]:
    """Exercise repeated allocation/release cycles and assert RSS drift stays under max_drift_pct."""
    gc.collect()
    rss_start_kb = max(1, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    deadline = time.monotonic() + max(0.05, duration_s)
    iterations = 0
    while time.monotonic() < deadline:
        buf = bytearray(64 * 1024)
        buf[0] = iterations % 255
        del buf
        iterations += 1
    gc.collect()
    rss_end_kb = max(1, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    drift_pct = ((rss_end_kb - rss_start_kb) / rss_start_kb) * 100.0
    return {
        "mode": "alloc",
        "duration_s": duration_s,
        "iterations": iterations,
        "rss_start_kb": rss_start_kb,
        "rss_end_kb": rss_end_kb,
        "rss_drift_pct": round(drift_pct, 3),
        "max_allowed_drift_pct": max_drift_pct,
        "passed": drift_pct <= max_drift_pct,
    }


def run_gateway_soak(
    duration_s: float = 0.5,
    *,
    max_drift_pct: float = 15.0,
    max_p99_ms: float = 100.0,
    max_tracked_keys: int = 10_000,
) -> dict[str, object]:
    """Drive the real wired FastAPI gateway + CompanionRuntime & report RSS drift + p50/p95/p99 latency."""
    import sys
    from pathlib import Path

    # Works both in CI (packages installed editable by `uv sync --all-packages`) and when
    # the script is executed directly from a bare checkout.
    repo_root = Path(__file__).resolve().parents[2]
    for candidate in [repo_root, *sorted((repo_root / "packages").glob("*/src"))]:
        entry = str(candidate)
        if entry not in sys.path:
            sys.path.insert(0, entry)

    from fastapi.testclient import TestClient
    from services.gateway.app import create_gateway_app
    from services.gateway.auth import Role, issue_jwt

    secret = b"soak-test-ephemeral-signing-key-32b"
    app, runtime = create_gateway_app(jwt_secret=secret)
    token = issue_jwt(secret=secret, sub="usr_soak", tenant_id="tnt_soak", role=Role.PILOT)
    headers = {"Authorization": f"Bearer {token}"}

    latencies_ms: list[float] = []
    errors = 0
    rate_limited_429 = 0
    with TestClient(app) as client:
        # Warmup request before measuring RSS baseline
        client.get("/v1/healthz")
        assert client.get("/readyz").status_code == 200
        gc.collect()
        rss_start_kb = max(1, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        deadline = time.monotonic() + max(0.1, duration_s)
        while time.monotonic() < deadline:
            t0 = time.perf_counter()
            r1 = client.get("/healthz")
            r2 = client.post("/v1/agent/prompt", headers=headers, json={"prompt": "orbit me at 4m"})
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            if r2.status_code == 429:
                rate_limited_429 += 1
            if r1.status_code != 200 or r2.status_code not in (200, 429):
                errors += 1
        gc.collect()
        rss_end_kb = max(1, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)

    # Bounded-state assertions: the soak must prove per-caller state does not grow without
    # limit (the original harness only watched RSS, which lags behind logical leaks).
    bounded_state = {
        "rate_limit_keys": runtime.rate_limit.tracked_keys,
        "replay_sessions": runtime.replay.tracked_sessions,
        "ledger_entries": len(runtime.companion.ledger.entries),
        "signaling_sessions": runtime.signaling.active_sessions,
    }
    caps = {
        "rate_limit_keys": max_tracked_keys,
        "replay_sessions": max_tracked_keys,
        "ledger_entries": runtime.settings.ledger_max_entries,
        "signaling_sessions": runtime.settings.signaling_max_sessions,
    }
    bounded_ok = all(bounded_state[key] <= caps[key] for key in bounded_state)

    latencies_ms.sort()
    n = len(latencies_ms)
    p50 = latencies_ms[min(n - 1, int(n * 0.50))] if n else 0.0
    p95 = latencies_ms[min(n - 1, int(n * 0.95))] if n else 0.0
    p99 = latencies_ms[min(n - 1, int(n * 0.99))] if n else 0.0
    drift_pct = ((rss_end_kb - rss_start_kb) / rss_start_kb) * 100.0
    return {
        "mode": "gateway",
        "duration_s": duration_s,
        "iterations": n,
        "errors": errors,
        "rate_limited_429": rate_limited_429,
        "p50_ms": round(p50, 3),
        "p95_ms": round(p95, 3),
        "p99_ms": round(p99, 3),
        "rss_start_kb": rss_start_kb,
        "rss_end_kb": rss_end_kb,
        "rss_drift_pct": round(drift_pct, 3),
        "max_allowed_drift_pct": max_drift_pct,
        "max_p99_ms": max_p99_ms,
        "bounded_state": bounded_state,
        "bounded_state_ok": bounded_ok,
        "passed": errors == 0
        and drift_pct <= max_drift_pct
        and p99 <= max_p99_ms
        and bounded_ok,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("alloc", "gateway"), default="alloc")
    parser.add_argument("--duration-s", type=float, default=0.5)
    parser.add_argument("--max-drift-pct", type=float, default=5.0)
    args = parser.parse_args()
    report = (
        run_gateway_soak(args.duration_s, max_drift_pct=max(args.max_drift_pct, 10.0))
        if args.mode == "gateway"
        else run_soak(args.duration_s, max_drift_pct=args.max_drift_pct)
    )
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
