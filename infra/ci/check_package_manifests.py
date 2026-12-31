#!/usr/bin/env python3
"""Every workspace package must declare what it imports (component C85).

In a uv workspace every package is installed together, so an undeclared dependency is
undetectable at home: the import works because *some other* package pulled the library in. It
breaks the moment someone installs a single package — a consumer of `drone-safety-guardrails`
would get `ModuleNotFoundError: shapely` and conclude the package is broken.

This is not hypothetical here: `reliability_kit` imported `pydantic` for a week without
declaring it, arriving transitively through `fastapi`.

The gate maps every third-party top-level import in each package's `src/` to the distribution
that provides it, and fails if that distribution is not in the package's `dependencies` (a
`[tool.uv.sources]` workspace entry counts, since it resolves to a declared local package).
"""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from pathlib import Path
from typing import Any, Final

ROOT: Final = Path(__file__).resolve().parents[2]

# import name -> PyPI distribution (only where the two differ)
DISTRIBUTION_OF: Final[dict[str, str]] = {
    "yaml": "pyyaml",
    "opentelemetry": "opentelemetry-sdk",
    "PIL": "pillow",
    "cv2": "opencv-python",
    "sklearn": "scikit-learn",
    "psycopg": "psycopg",
    "google": "protobuf",
    "Crypto": "pycryptodome",
    "jwt": "pyjwt",
    "zmq": "pyzmq",
    "serial": "pyserial",
    "mavsdk": "mavsdk",
    "dji": "dji-sdk",
}

_NAME = re.compile(r"[<>=!~\[; ,]")


def _normalise(name: str) -> str:
    return name.strip().lower().replace("_", "-").replace(".", "-")


def _declared(data: dict[str, Any]) -> set[str]:
    declared: set[str] = set()
    project: dict[str, Any] = data.get("project") or {}
    for dep in project.get("dependencies") or []:
        declared.add(_normalise(_NAME.split(dep)[0]))
    for extra in (project.get("optional-dependencies") or {}).values():
        for dep in extra:
            declared.add(_normalise(_NAME.split(dep)[0]))
    for group in (data.get("dependency-groups") or {}).values():
        for dep in group:
            if isinstance(dep, str):
                declared.add(_normalise(_NAME.split(dep)[0]))
    # In-workspace packages (uv sources) are declared via the root lock; treat as satisfied.
    sources: dict[str, Any] = (data.get("tool") or {}).get("uv", {}).get("sources", {}) or {}
    for source in sources:
        declared.add(_normalise(source))
    return declared


def _imports(src: Path) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in sorted(src.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:  # pragma: no cover - a syntax error fails ruff first
            continue
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules = [node.module]
            for module in modules:
                top = module.split(".")[0]
                if top in sys.stdlib_module_names:
                    continue
                found.setdefault(top, set()).add(path.name)
    return found


# Repo directories that are importable first-party namespaces, not distributions.
FIRST_PARTY_NAMESPACES: Final[frozenset[str]] = frozenset(
    {"apps", "infra", "services", "sim", "tests", "packages", "conftest"}
)

ROOT_RUNTIME_DIRS: Final[tuple[str, ...]] = (
    "services",
    "apps/drone_reel_me",
    "infra/observability",
    "sim",
)


def _workspace_available() -> tuple[set[str], set[str]]:
    """Distributions available in the workspace, plus first-party module names."""
    available: set[str] = set()
    manifests = [ROOT / "pyproject.toml", *sorted(ROOT.glob("packages/*/pyproject.toml"))]
    for manifest in manifests:
        available |= _declared(tomllib.loads(manifest.read_text()))
    modules = {path.parent.name for path in ROOT.glob("packages/*/src/*/__init__.py")}
    return available, modules


def _check_root_runtime() -> list[str]:
    """The workspace root has no per-directory manifests, so check it as one unit."""
    problems: list[str] = []
    available, local_modules = _workspace_available()
    imports: dict[str, set[str]] = {}
    for directory in ROOT_RUNTIME_DIRS:
        base = ROOT / directory
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            try:
                tree = ast.parse(path.read_text())
            except SyntaxError:  # pragma: no cover
                continue
            for node in ast.walk(tree):
                modules: list[str] = []
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    modules = [node.module]
                for module in modules:
                    top = module.split(".")[0]
                    if (
                        top in sys.stdlib_module_names
                        or top in local_modules
                        or top in FIRST_PARTY_NAMESPACES
                    ):
                        continue
                    imports.setdefault(top, set()).add(str(path.relative_to(ROOT)))
    for module, files in sorted(imports.items()):
        distribution = DISTRIBUTION_OF.get(module, module)
        if _normalise(distribution) not in available and _normalise(module) not in available:
            problems.append(
                f"workspace root: '{module}' is imported (in {', '.join(sorted(files)[:3])}) but no "
                f"workspace manifest provides '{distribution}'"
            )
    return problems


def main() -> int:
    problems: list[str] = []
    local_packages: set[str] = set()
    local_modules: set[str] = set()
    manifests: list[tuple[Path, dict[str, Any]]] = []
    for manifest in sorted(ROOT.glob("packages/*/pyproject.toml")):
        data = tomllib.loads(manifest.read_text())
        name = (data.get("project") or {}).get("name", "")
        local_packages.add(_normalise(str(name)))
        # A workspace package is imported by its *module* name, which need not match its
        # distribution name (regulated-robotics-reliability-kit -> reliability_kit).
        for src_dir in (manifest.parent / "src").glob("*/__init__.py"):
            local_modules.add(src_dir.parent.name)
        manifests.append((manifest, data))

    for manifest, data in manifests:
        package_root = manifest.parent
        src = package_root / "src"
        if not src.exists():
            continue
        package_name = str((data.get("project") or {}).get("name", package_root.name))
        declared = _declared(data)
        for module, files in sorted(_imports(src).items()):
            if module in local_modules or _normalise(module) in local_packages:
                continue  # another workspace package: declared via [tool.uv.sources]
            distribution = DISTRIBUTION_OF.get(module, module)
            if _normalise(distribution) not in declared and _normalise(module) not in declared:
                problems.append(
                    f"{package_name}: imports '{module}' (in {', '.join(sorted(files))}) but does "
                    f"not declare '{distribution}' in its dependencies"
                )

    problems.extend(_check_root_runtime())

    if problems:
        print("[check_package_manifests] FAIL")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(
        f"[check_package_manifests] OK — {len(manifests)} package manifests and the workspace root "
        "declare every third-party import"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
