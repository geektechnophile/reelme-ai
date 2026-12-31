"""Enforce that the reliability kit stays free of domain and service imports.

The kit is extracted from drone-reel-me so other regulated-robotics projects can depend on it
without inheriting flight, media or privacy vocabulary. This gate parses every module with
``ast`` and fails on any import of a domain package, a service, ``infra.*``/``apps.*`` or a
repo-relative module. Only the standard library, a small allow-list of third-party
primitives, and ``reliability_kit`` itself are permitted.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import Final

KIT_SRC: Final = Path("packages/reliability-kit/src/reliability_kit")

# Third-party primitives the kit is allowed to depend on (documented in its README).
ALLOWED_THIRD_PARTY: Final[frozenset[str]] = frozenset(
    {
        "fastapi",
        "starlette",
        "httpx",
        "pydantic",
        "anyio",
        # Vendor-neutral standards, not domain packages: OTel (C50) and Ed25519 (C86).
        "cryptography",
        "opentelemetry",
        # Numeric/array maths (media + tracking components) and YAML preset data.
        "numpy",
        "yaml",
    }
)

# Repo namespaces that must never leak into the kit.
FORBIDDEN_PREFIXES: Final[tuple[str, ...]] = (
    "services",
    "infra",
    "apps",
    "tests",
    "sim",
    "drone_contracts",
    "drone_fc_bridge",
    "drone_failsafe_monitor",
    "drone_control_arbiter",
    "drone_safety_guardrails",
    "flight_skill_library",
    "agentic_flight_director",
    "drone_obstacle_avoid",
    "scene_env_classifier",
    "video_360_stitcher",
    "mission_bundle_sdk",
    "vision_subject_tracker",
    "media_beat_director",
    "privacy_compliance",
    "ai_reframe_engine",
    "dynamic_config_loader",
    "operator_pwa",
)


def _module_roots(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        if node.level:  # relative import inside the kit is fine
            return []
        return [node.module or ""]
    return []


def _is_stdlib(name: str) -> bool:
    root = name.split(".", 1)[0]
    return root in sys.stdlib_module_names


def check_kit(path: Path = KIT_SRC) -> list[str]:
    errors: list[str] = []
    if not path.is_dir():
        return [f"kit source directory not found: {path}"]
    for module in sorted(path.rglob("*.py")):
        tree = ast.parse(module.read_text(encoding="utf-8"), filename=str(module))
        for node in ast.walk(tree):
            for name in _module_roots(node):
                if not name:
                    continue
                root = name.split(".", 1)[0]
                if root == "reliability_kit" or _is_stdlib(root):
                    continue
                if any(root == p or root.startswith(f"{p}.") for p in FORBIDDEN_PREFIXES):
                    errors.append(f"{module}: forbidden domain/service import '{name}'")
                    continue
                if root not in ALLOWED_THIRD_PARTY:
                    errors.append(
                        f"{module}: import '{name}' is outside the kit allow-list "
                        f"({', '.join(sorted(ALLOWED_THIRD_PARTY))})"
                    )
    return errors


def main() -> int:
    errs = check_kit()
    if errs:
        for err in errs:
            print(f"[check_kit_boundaries] ERROR: {err}", file=sys.stderr)
        return 1
    print("[check_kit_boundaries] OK — kit has zero domain/service imports")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
