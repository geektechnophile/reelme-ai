"""Validate /v1/ API & JSON Schema backward compatibility against committed schemas."""

import json
import sys
from pathlib import Path

# Standalone-friendly: works whether the workspace packages are installed
# (`uv sync --all-packages`) or the script is run straight from a checkout.
for _src in sorted((Path(__file__).resolve().parents[2] / "packages").glob("*/src")):
    if str(_src) not in sys.path:
        sys.path.insert(0, str(_src))

from drone_contracts import CONTRACT_SCHEMA_VERSION  # noqa: E402

SCHEMA_DIR = Path("packages/drone-contracts/schemas")
MANIFEST_FILE = SCHEMA_DIR / "manifest.json"
API_PROTOCOL_PREFIX = "/v1/"


def check_compat(schema_dir: Path = SCHEMA_DIR) -> list[str]:
    errors: list[str] = []
    if not API_PROTOCOL_PREFIX.startswith("/v1/"):
        errors.append(f"Unexpected protocol prefix: {API_PROTOCOL_PREFIX}")
    schema_files = sorted(p for p in schema_dir.glob("*.schema.json"))
    if not schema_files:
        errors.append(f"No JSON schemas found in {schema_dir}")
        return errors

    for path in schema_files:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("type") != "object":
            errors.append(f"{path.name}: root schema type must be 'object'")
        if "schema_version" not in data.get("properties", {}):
            errors.append(f"{path.name}: missing root 'schema_version' property")

    if MANIFEST_FILE.is_file():
        baseline = json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))
        prev_models: dict[str, list[str]] = baseline.get("required_fields", {})
        for name, reqs in prev_models.items():
            cur_path = schema_dir / f"{name}.schema.json"
            if not cur_path.is_file():
                errors.append(f"Breaking change: schema '{name}' removed without /v2/ bump")
                continue
            cur = json.loads(cur_path.read_text(encoding="utf-8"))
            cur_props = set(cur.get("properties", {}).keys())
            missing = [f for f in reqs if f not in cur_props]
            if missing:
                errors.append(
                    f"Breaking change in {name} (v{CONTRACT_SCHEMA_VERSION}): removed fields {missing}"
                )
    return errors


def main() -> int:
    errors = check_compat()
    if errors:
        print("Protocol compatibility gate failed:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print(f"[check_protocol_compat] OK — /v1/ schemas valid & backward compatible (v{CONTRACT_SCHEMA_VERSION}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
