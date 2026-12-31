#!/usr/bin/env python3
"""GitHub Actions workflow lint (component C85).

A workflow with a YAML syntax error does not fail a job — it prevents the workflow from ever
being scheduled. GitHub reports "This run likely failed because of a workflow file issue" and
every job inside it is silently absent, so a branch can look "CI green" (no runs, no failures)
while nothing has been verified.

That is not hypothetical: an unquoted ``: `` inside a step name in this repo's ``ci.yml`` kept
the entire workflow from parsing. This gate parses every workflow locally and in CI, and checks
the invariants that matter for a regulated pipeline:

* the file parses as YAML and has at least one job;
* every job has a runner and a timeout;
* every ``uses:`` is pinned to a major version (floating ``@main`` is a supply-chain risk);
* no workflow-wide write permissions (least privilege defaults to read).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Final

import yaml

ROOT: Final = Path(__file__).resolve().parents[2]
WORKFLOWS: Final = ROOT / ".github" / "workflows"
ALLOWED_PERMISSIONS: Final = frozenset({"read", "none"})
FLOATING_REFS: Final = frozenset({"main", "master", "HEAD"})


def _check_uses(value: str) -> str | None:
    if value.startswith("./"):
        return None  # local action
    _, _, ref = value.partition("@")
    if not ref:
        return "has no version pin"
    if ref in FLOATING_REFS:
        return f"is pinned to floating ref '{ref}'"
    return None


def main() -> int:
    problems: list[str] = []
    files = sorted(WORKFLOWS.glob("*.y*ml"))
    if not files:
        print("[check_workflows] SKIP — no workflow files found")
        return 0

    for path in files:
        label = path.relative_to(ROOT)
        try:
            document: Any = yaml.safe_load(path.read_text())
        except yaml.YAMLError as exc:
            first = str(exc).strip().splitlines()[0]
            problems.append(f"{label}: does not parse as YAML ({first}) — the whole workflow is unschedulable")
            continue
        if not isinstance(document, dict):
            problems.append(f"{label}: top level is not a mapping")
            continue

        jobs = document.get("jobs")
        if not isinstance(jobs, dict) or not jobs:
            problems.append(f"{label}: declares no jobs")
            continue

        permissions = document.get("permissions")
        if isinstance(permissions, dict):
            for scope, level in permissions.items():
                if str(level) not in ALLOWED_PERMISSIONS:
                    problems.append(f"{label}: workflow permission '{scope}: {level}' exceeds least privilege")

        for job_name, job in jobs.items():
            if not isinstance(job, dict):
                problems.append(f"{label}:{job_name}: job is not a mapping")
                continue
            if "runs-on" not in job and "uses" not in job:
                problems.append(f"{label}:{job_name}: has no runner")
            if "timeout-minutes" not in job:
                problems.append(f"{label}:{job_name}: has no timeout-minutes (a hung job holds a runner)")
            steps = job.get("steps") or []
            if not isinstance(steps, list):
                problems.append(f"{label}:{job_name}: steps is not a list")
                continue
            for index, step in enumerate(steps):
                if not isinstance(step, dict):
                    continue
                uses = step.get("uses")
                if isinstance(uses, str):
                    issue = _check_uses(uses)
                    if issue is not None:
                        problems.append(f"{label}:{job_name}: step {index} uses '{uses}' which {issue}")
                if "run" not in step and "uses" not in step:
                    problems.append(f"{label}:{job_name}: step {index} has neither run nor uses")

    if problems:
        print("[check_workflows] FAIL")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"[check_workflows] OK — {len(files)} workflow file(s) parse and hold their invariants")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
