#!/usr/bin/env python3
"""Kit packaging gate (component C85).

`check_kit_boundaries.py` proves the kit imports nothing from this repo. That is necessary but
not sufficient for a package that is supposed to be *installed elsewhere*: it says nothing about
whether the wheel declares what it imports, or whether typed consumers can see the types.

This gate enforces three things the kit's own tests cannot:

1. **Every third-party import is a declared dependency.** The kit imports `pydantic`, which
   happened to arrive transitively through `fastapi`. Relying on another package's transitive
   dependency is how a kit breaks for a consumer who pins `fastapi` differently.
2. **`py.typed` ships.** Without the marker every downstream mypy run treats the kit as
   untyped (`import-untyped`), so the annotations are decorative.
3. **The wheel actually builds** and contains the marked package — a build failure is otherwise
   only discovered at release time.

Distribution-name mapping is explicit rather than guessed: import name and PyPI name differ for
several of our dependencies (`yaml` -> `pyyaml`, `opentelemetry` -> the SDK).
"""

from __future__ import annotations

import ast
import importlib.util
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path
from typing import Final

ROOT: Final = Path(__file__).resolve().parents[2]
KIT: Final = ROOT / "packages" / "reliability-kit"
SRC: Final = KIT / "src" / "reliability_kit"

# import name -> distribution that provides it
DISTRIBUTION_OF: Final[dict[str, str]] = {
    "yaml": "pyyaml",
    "opentelemetry": "opentelemetry-sdk",
    "PIL": "pillow",
    "cv2": "opencv-python",
}


def _declared_dependencies() -> set[str]:
    data = tomllib.loads((KIT / "pyproject.toml").read_text())
    declared: set[str] = set()
    for dep in data["project"]["dependencies"]:
        name = re.split(r"[<>=!~\[; ]", dep)[0].strip().lower().replace("_", "-")
        if name:
            declared.add(name)
    for extra in data["project"].get("optional-dependencies", {}).values():
        for dep in extra:
            name = re.split(r"[<>=!~\[; ]", dep)[0].strip().lower().replace("_", "-")
            if name:
                declared.add(name)
    return declared


def _third_party_imports() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules = [node.module]
            for module in modules:
                top = module.split(".")[0]
                if top in sys.stdlib_module_names or top == "reliability_kit":
                    continue
                found.setdefault(top, set()).add(str(path.relative_to(ROOT)))
    return found


def _normalise(distribution: str) -> str:
    return distribution.lower().replace("_", "-").replace(".", "-")


def main() -> int:
    problems: list[str] = []
    declared = _declared_dependencies()

    imports = _third_party_imports()
    for module, files in sorted(imports.items()):
        distribution = DISTRIBUTION_OF.get(module, module)
        if _normalise(distribution) not in declared:
            problems.append(
                f"reliability_kit imports '{module}' but '{distribution}' is not a declared "
                f"dependency (used in: {', '.join(sorted(files))})"
            )

    if not (SRC / "py.typed").exists():
        problems.append(
            "src/reliability_kit/py.typed is missing: downstream mypy would treat the kit as "
            "untyped and every annotation in it becomes decoration"
        )

    # Prefer the uv executable on PATH; fall back to the module form used by some CI images.
    uv_cmd: list[str] | None = None
    if (uv_binary := shutil.which("uv")) is not None:
        uv_cmd = [uv_binary]
    elif importlib.util.find_spec("uv") is not None:
        uv_cmd = [sys.executable, "-m", "uv"]
    if uv_cmd is None:
        print("[check_kit_packaging] SKIP — uv not available, cannot build the wheel here")
        return 0 if not problems else 1

    with tempfile.TemporaryDirectory() as tmp:
        build = subprocess.run(
            [*uv_cmd, "build", "--package",
             "regulated-robotics-reliability-kit", "--out-dir", tmp],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        wheels = sorted(Path(tmp).glob("*.whl"))
        if build.returncode != 0 or not wheels:
            detail = (build.stderr or build.stdout).strip().splitlines()
            problems.append(
                "kit wheel does not build: " + (detail[-1] if detail else "unknown error")
            )
        else:
            names = zipfile.ZipFile(wheels[-1]).namelist()
            if not any(name.endswith("reliability_kit/py.typed") for name in names):
                problems.append("py.typed exists in source but is not included in the wheel")
            modules = sum(1 for name in names if name.startswith("reliability_kit/") and name.endswith(".py"))
            if modules < 20:
                problems.append(f"wheel contains only {modules} modules — did the build config drop packages?")

    if problems:
        print("[check_kit_packaging] FAIL")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print(
        f"[check_kit_packaging] OK — {len(imports)} third-party imports all declared, "
        "py.typed shipped, wheel builds"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
