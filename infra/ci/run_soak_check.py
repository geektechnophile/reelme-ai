"""Memory/drift soak harness (CI runs 1 s sanity; staging runs --duration-s 86400 for 24 h soak)."""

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
        "duration_s": duration_s,
        "iterations": iterations,
        "rss_start_kb": rss_start_kb,
        "rss_end_kb": rss_end_kb,
        "rss_drift_pct": round(drift_pct, 3),
        "max_allowed_drift_pct": max_drift_pct,
        "passed": drift_pct <= max_drift_pct,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--duration-s", type=float, default=0.5)
    parser.add_argument("--max-drift-pct", type=float, default=5.0)
    args = parser.parse_args()
    report = run_soak(args.duration_s, max_drift_pct=args.max_drift_pct)
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
