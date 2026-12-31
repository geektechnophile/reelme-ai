#!/usr/bin/env python3
"""Local-vs-CI parity gate (component C85).

`make check` claims to be "everything CI runs". That claim was false in both directions on this
branch: `ci.yml` had a YAML error that stopped the workflow from ever being scheduled (so CI ran
nothing), and the gate list is maintained by hand in two places. Hand-maintained duplicates drift,
and the drift is invisible from either side.

This gate compares what the two actually execute:

* every `infra/ci/*.py` gate invoked by `make lint` / `make test` must also be invoked by the
  workflow, and vice versa;
* the coverage `--cov=` package list must match exactly (a package missing from either side is a
  silently unmeasured area of the codebase);
* ruff's target paths and mypy's path list must match, so "green locally" means the same set of
  files that CI checks.

Docker/terraform/helm steps are excluded: they need binaries this sandbox does not have, and the
structural gates (`check_iac`, compose digests) cover their invariants everywhere.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

import yaml

ROOT: Final = Path(__file__).resolve().parents[2]
MAKEFILE: Final = ROOT / "Makefile"
WORKFLOW: Final = ROOT / ".github" / "workflows" / "ci.yml"

_GATE_SCRIPT = re.compile(r"infra/ci/([a-z_]+\.py)")
_COV = re.compile(r"--cov=([A-Za-z_][A-Za-z0-9_]*)")
_RUFF_TARGETS = re.compile(r"ruff check (.+)")


_NPM = re.compile(r"npm --prefix apps/([a-z0-9-]+) run ([a-z:]+)")


def _makefile_commands() -> list[str]:
    text = MAKEFILE.read_text()
    commands: list[str] = []
    current: str | None = None
    for line in text.splitlines():
        if re.match(r"^[a-z][a-z-]*:", line):
            current = line.split(":", 1)[0]
            continue
        if current in {"lint", "typecheck", "test"} and line.startswith("\t"):
            commands.append(line.strip())
    return commands


def _workflow_commands() -> list[str]:
    document = yaml.safe_load(WORKFLOW.read_text()) or {}
    commands: list[str] = []
    for job in (document.get("jobs") or {}).values():
        for step in (job or {}).get("steps") or []:
            script = step.get("run")
            if isinstance(script, str):
                commands.extend(line.strip() for line in script.splitlines() if line.strip())
    return commands


def _gates(commands: list[str]) -> set[str]:
    return {match for line in commands for match in _GATE_SCRIPT.findall(line)}


def _coverage_targets(commands: list[str]) -> set[str]:
    return {match for line in commands if "pytest" in line for match in _COV.findall(line)}


def _npm_scripts(commands: list[str]) -> set[str]:
    """`app:script` pairs, so a new npm app cannot be gated on one side only."""
    return {f"{app}:{script}" for line in commands for app, script in _NPM.findall(line)}


def _npm_installs(commands: list[str]) -> set[str]:
    installs: set[str] = set()
    for line in commands:
        match = re.search(r"npm --prefix apps/([a-z0-9-]+) ci", line)
        if match:
            installs.add(match.group(1))
    return installs


def _npm_apps(commands: list[str]) -> set[str]:
    return {app for line in commands for app, _script in _NPM.findall(line)}


def _ruff_targets(commands: list[str]) -> set[str] | None:
    for line in commands:
        found = _RUFF_TARGETS.search(line)
        if found:
            return set(found.group(1).split())
    return None


def _mypy_targets(commands: list[str]) -> set[str] | None:
    for line in commands:
        if "mypy --explicit-package-bases" in line:
            tail = line.split("mypy --explicit-package-bases", 1)[1]
            return set(tail.split())
    return None


def main() -> int:
    make_commands = _makefile_commands()
    ci_commands = _workflow_commands()
    problems: list[str] = []

    make_gates, ci_gates = _gates(make_commands), _gates(ci_commands)
    for script in sorted(make_gates - ci_gates):
        problems.append(f"infra/ci/{script} runs in `make` but not in CI — CI would not catch it")
    for script in sorted(ci_gates - make_gates):
        problems.append(f"infra/ci/{script} runs in CI but not in `make` — CI-only gates cannot be reproduced locally")

    # Coverage packages live in a Makefile variable, so scan the whole file for them.
    make_cov = _coverage_targets([MAKEFILE.read_text()])
    ci_cov = _coverage_targets(ci_commands)
    for package in sorted(make_cov - ci_cov):
        problems.append(f"coverage measures '{package}' locally but not in CI")
    for package in sorted(ci_cov - make_cov):
        problems.append(f"coverage measures '{package}' in CI but not locally")

    make_ruff, ci_ruff = _ruff_targets(make_commands), _ruff_targets(ci_commands)
    if make_ruff is not None and ci_ruff is not None and make_ruff != ci_ruff:
        problems.append(f"ruff target paths differ: make={sorted(make_ruff)} ci={sorted(ci_ruff)}")

    make_npm, ci_npm = _npm_scripts(make_commands), _npm_scripts(ci_commands)
    for script in sorted(make_npm - ci_npm):
        problems.append(f"npm script '{script}' runs locally but not in CI")
    for script in sorted(ci_npm - make_npm):
        problems.append(f"npm script '{script}' runs in CI but not locally (`make` cannot reproduce it)")

    ci_apps = _npm_apps(ci_commands)
    missing_installs = ci_apps - _npm_installs(ci_commands)
    if missing_installs:
        problems.append(
            "CI runs npm scripts for "
            + ", ".join(sorted(missing_installs))
            + " but never installs their node_modules (`npm --prefix apps/<app> ci`) — "
            "the step would fail on a clean runner"
        )

    make_mypy, ci_mypy = _mypy_targets(make_commands), _mypy_targets(ci_commands)
    if make_mypy is not None and ci_mypy is not None and make_mypy != ci_mypy:
        only_make = sorted(make_mypy - ci_mypy)
        only_ci = sorted(ci_mypy - make_mypy)
        problems.append(f"mypy path lists differ: only-in-make={only_make} only-in-ci={only_ci}")

    if problems:
        print("[check_ci_parity] FAIL")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(
        f"[check_ci_parity] OK — {len(make_gates)} gates, {len(make_cov)} coverage packages, "
        f"{len(make_npm)} npm scripts across {len(_npm_apps(make_commands))} apps, "
        "ruff and mypy path lists match between `make check` and CI"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
