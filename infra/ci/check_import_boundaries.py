"""Enforce §3.4 monorepo import boundaries & pure safety-kernel isolation (CI gate)."""

import ast
import sys
from pathlib import Path

SAFETY_PACKAGES = {
    "drone-control-arbiter",
    "drone-safety-guardrails",
    "drone-failsafe-monitor",
    "drone-fc-bridge",
    "dynamic-config-loader",
    "drone-contracts",
}

BANNED_IN_SAFETY = {
    "torch",
    "ultralytics",
    "cv2",
    "fastapi",
    "uvicorn",
    "starlette",
    "react",
    "openai",
    "google",
    "ollama",
    "vllm",
    "librosa",
}

BANNED_FROM_ALL_PACKAGES = {"apps", "services"}

VENDOR_SDK_MODULES = {"mavsdk", "pymavlink", "dji_psdk", "px4"}
VENDOR_ALLOWED_PACKAGES = {"drone-fc-bridge"}


def check_file(path: Path, package_name: str) -> list[str]:
    violations: list[str] = []
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
            lineno = node.lineno
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules = [node.module]
            lineno = node.lineno
        else:
            continue
        for mod in modules:
            top = mod.split(".")[0]
            if top in BANNED_FROM_ALL_PACKAGES:
                violations.append(f"{path}:{lineno}: package imports forbidden layer '{mod}'")
            if "._private" in mod:
                violations.append(f"{path}:{lineno}: cross-package private import '{mod}'")
            if package_name in SAFETY_PACKAGES and top in BANNED_IN_SAFETY:
                violations.append(
                    f"{path}:{lineno}: safety package '{package_name}' imports banned ML/Web module '{mod}'"
                )
            if top in VENDOR_SDK_MODULES and package_name not in VENDOR_ALLOWED_PACKAGES:
                violations.append(
                    f"{path}:{lineno}: package '{package_name}' leaks vendor FC module '{mod}' outside drone-fc-bridge"
                )
    return violations


def scan_repo(repo_root: Path) -> list[str]:
    pkgs_dir = repo_root / "packages"
    if not pkgs_dir.exists():
        return []
    errors: list[str] = []
    for pkg in sorted(pkgs_dir.iterdir()):
        src = pkg / "src"
        if not src.is_dir():
            continue
        for py_file in sorted(src.rglob("*.py")):
            errors.extend(check_file(py_file, pkg.name))
    return errors


def main() -> int:
    errors = scan_repo(Path.cwd())
    if errors:
        print("Import boundary violations detected:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print("[check_import_boundaries] OK — all package boundaries respected.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
