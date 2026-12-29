"""DoD #6 AST zero-hard-coding gate: blocks hardcoded URLs, secrets, LLM IDs & flight limits."""

import ast
import re
import sys
from pathlib import Path

_URL_RE = re.compile(r"^https?://(?!json-schema\.org)", re.I)
_MODEL_NAME_RE = re.compile(r"^(gpt-4|gpt-3\.5|gemini-|claude-|llama-?3|qwen2)", re.I)
_SECRET_KEY_RE = re.compile(r"^(sk-[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{20,})$")
_MAGIC_LIMIT_NAMES = {
    "MAX_SPEED_MPS",
    "MAX_ALT_M",
    "MAX_ALT_AGL_M",
    "MIN_SAFE_ALT_M",
    "RTH_BATTERY_PCT",
    "LOW_BATTERY_PCT",
    "CRITICAL_BATTERY_PCT",
    "MAX_WIND_MPS",
    "MANUAL_HEARTBEAT_TIMEOUT_MS",
}


def check_file(path: Path) -> list[str]:
    violations: list[str] = []
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Name)
                    and target.id in _MAGIC_LIMIT_NAMES
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, (int, float))
                ):
                    violations.append(
                        f"{path}:{node.lineno}: hard-coded flight limit constant '{target.id}'"
                    )
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value.strip()
            if _URL_RE.match(val):
                violations.append(f"{path}:{node.lineno}: hard-coded URL '{val}'")
            elif _MODEL_NAME_RE.match(val):
                violations.append(f"{path}:{node.lineno}: hard-coded LLM model name '{val}'")
            elif _SECRET_KEY_RE.match(val):
                violations.append(f"{path}:{node.lineno}: possible hard-coded secret detected")
    return violations


def scan_repo(repo_root: Path) -> list[str]:
    errors: list[str] = []
    pkgs_dir = repo_root / "packages"
    if not pkgs_dir.exists():
        return []
    for py_file in sorted(pkgs_dir.rglob("*.py")):
        if "/tests/" in py_file.as_posix():
            continue
        errors.extend(check_file(py_file))
    return errors


def main() -> int:
    errors = scan_repo(Path.cwd())
    if errors:
        print("Zero-hard-coding AST violations detected:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print("[check_zero_hardcoding] OK — zero hard-coded URLs, models, secrets, or flight limits.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
