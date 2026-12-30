"""Export JSON Schemas from drone-contracts and generate TypeScript types + Zod validators."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Standalone-friendly: works whether the workspace packages are installed
# (`uv sync --all-packages`) or the script is run straight from a checkout.
for _src in sorted((Path(__file__).resolve().parents[2] / "packages").glob("*/src")):
    if str(_src) not in sys.path:
        sys.path.insert(0, str(_src))

from pydantic import BaseModel  # noqa: E402

from drone_contracts import (  # noqa: E402
    CONTRACT_SCHEMA_VERSION,
    ActionEvent,
    AirspaceSlotReservation,
    AuditRecord,
    BeaconPose,
    CreatorStyleProfile,
    CutPlan,
    FleetAssignment,
    FlightPlan,
    GuardrailDecision,
    MissionBundleManifest,
    PreflightAttestation,
    SafetyEvent,
    SafetyProfile,
    SubjectSelection,
    TelemetryFrame,
    VelocityCommand,
)

ROOT_MODELS: list[type[BaseModel]] = [
    PreflightAttestation,
    TelemetryFrame,
    VelocityCommand,
    SafetyEvent,
    SafetyProfile,
    SubjectSelection,
    BeaconPose,
    ActionEvent,
    CreatorStyleProfile,
    AuditRecord,
    FleetAssignment,
    AirspaceSlotReservation,
    FlightPlan,
    GuardrailDecision,
    CutPlan,
    MissionBundleManifest,
]

SCHEMA_DIR = Path("packages/drone-contracts/schemas")
TS_OUT_DIR = Path("apps/operator-pwa/src/contracts/generated")


def _ts_type(prop: dict[str, Any], defs: dict[str, Any]) -> str:
    if "$ref" in prop:
        return str(prop["$ref"]).rsplit("/", 1)[-1]
    if "const" in prop:
        return json.dumps(prop["const"])
    if "enum" in prop:
        return " | ".join(json.dumps(v) for v in prop["enum"])
    if "anyOf" in prop:
        return " | ".join(_ts_type(p, defs) for p in prop["anyOf"])
    if "prefixItems" in prop:
        items = ", ".join(_ts_type(p, defs) for p in prop["prefixItems"])
        return f"[{items}]"
    t = prop.get("type")
    if t == "string":
        return "string"
    if t in ("integer", "number"):
        return "number"
    if t == "boolean":
        return "boolean"
    if t == "null":
        return "null"
    if t == "array":
        return f"Array<{_ts_type(prop.get('items', {}), defs)}>"
    if t == "object":
        addl = prop.get("additionalProperties")
        if isinstance(addl, dict):
            return f"Record<string, {_ts_type(addl, defs)}>"
        return "Record<string, unknown>"
    return "unknown"


def _zod_type(prop: dict[str, Any], defs: dict[str, Any], seen: set[str]) -> str:
    if "$ref" in prop:
        ref = str(prop["$ref"]).rsplit("/", 1)[-1]
        if ref in seen:
            return "z.unknown()"
        return _zod_schema_for_obj(defs[ref], defs, seen | {ref})
    if "const" in prop:
        return f"z.literal({json.dumps(prop['const'])})"
    if "enum" in prop:
        vals = prop["enum"]
        if all(isinstance(v, str) for v in vals):
            joined = ", ".join(json.dumps(v) for v in vals)
            return f"z.enum([{joined}])"
        return "z.union([" + ", ".join(f"z.literal({json.dumps(v)})" for v in vals) + "])"
    if "anyOf" in prop:
        opts = [_zod_type(p, defs, seen) for p in prop["anyOf"]]
        return f"z.union([{', '.join(opts)}])"
    if "prefixItems" in prop:
        items = ", ".join(_zod_type(p, defs, seen) for p in prop["prefixItems"])
        return f"z.tuple([{items}])"
    t = prop.get("type")
    if t == "string":
        base = "z.string()"
        if "minLength" in prop:
            base += f".min({int(prop['minLength'])})"
        return base
    if t == "integer":
        base = "z.number().int()"
        if "minimum" in prop:
            base += f".min({prop['minimum']})"
        if "exclusiveMinimum" in prop:
            base += f".gt({prop['exclusiveMinimum']})"
        if "maximum" in prop:
            base += f".max({prop['maximum']})"
        return base
    if t == "number":
        base = "z.number()"
        if "minimum" in prop:
            base += f".min({prop['minimum']})"
        if "exclusiveMinimum" in prop:
            base += f".gt({prop['exclusiveMinimum']})"
        if "maximum" in prop:
            base += f".max({prop['maximum']})"
        return base
    if t == "boolean":
        return "z.boolean()"
    if t == "null":
        return "z.null()"
    if t == "array":
        base = f"z.array({_zod_type(prop.get('items', {}), defs, seen)})"
        if "minItems" in prop:
            base += f".min({int(prop['minItems'])})"
        return base
    if t == "object":
        addl = prop.get("additionalProperties")
        if isinstance(addl, dict):
            return f"z.record(z.string(), {_zod_type(addl, defs, seen)})"
        return "z.record(z.string(), z.unknown())"
    return "z.unknown()"


def _zod_schema_for_obj(obj: dict[str, Any], defs: dict[str, Any], seen: set[str]) -> str:
    if "enum" in obj:
        return _zod_type(obj, defs, seen)
    props = obj.get("properties", {})
    req = set(obj.get("required", []))
    fields = []
    for key, val in props.items():
        expr = _zod_type(val, defs, seen)
        if key not in req:
            expr = f"{expr}.optional()"
        fields.append(f"  {json.dumps(key)}: {expr}")
    strict_suffix = ".strict()" if obj.get("additionalProperties") is False else ""
    return "z.object({\n" + ",\n".join(fields) + f"\n}}){strict_suffix}"


def render_artifacts() -> dict[Path, str]:
    out: dict[Path, str] = {}
    ts_lines = [
        "// AUTO-GENERATED by infra/ci/codegen_contracts.py — DO NOT EDIT MANUALLY.",
        f'export const CONTRACT_SCHEMA_VERSION = "{CONTRACT_SCHEMA_VERSION}";',
        'export const API_PROTOCOL_PREFIX = "/v1";',
        "",
    ]
    zod_lines = [
        "// AUTO-GENERATED by infra/ci/codegen_contracts.py — DO NOT EDIT MANUALLY.",
        'import { z } from "zod";',
        "",
    ]

    emitted_defs: set[str] = set()
    for model in ROOT_MODELS:
        schema = model.model_json_schema()
        out[SCHEMA_DIR / f"{model.__name__}.schema.json"] = json.dumps(schema, indent=2, sort_keys=True) + "\n"
        defs = schema.get("$defs", {})

        for def_name, def_obj in sorted(defs.items()):
            if def_name in emitted_defs:
                continue
            emitted_defs.add(def_name)
            if "enum" in def_obj:
                ts_lines.append(f"export type {def_name} = {_ts_type(def_obj, defs)};")
            else:
                ts_lines.append(f"export interface {def_name} {{")
                req = set(def_obj.get("required", []))
                for k, v in def_obj.get("properties", {}).items():
                    opt = "" if k in req else "?"
                    ts_lines.append(f"  {json.dumps(k)}{opt}: {_ts_type(v, defs)};")
                ts_lines.append("}")
            ts_lines.append("")

        req = set(schema.get("required", []))
        ts_lines.append(f"export interface {model.__name__} {{")
        for k, v in schema.get("properties", {}).items():
            opt = "" if k in req else "?"
            ts_lines.append(f"  {json.dumps(k)}{opt}: {_ts_type(v, defs)};")
        ts_lines.append("}")
        ts_lines.append("")

        zod_expr = _zod_schema_for_obj(schema, defs, {model.__name__})
        zod_lines.append(f"export const {model.__name__}Schema = {zod_expr};")
        zod_lines.append("")

    out[TS_OUT_DIR / "types.ts"] = "\n".join(ts_lines)
    out[TS_OUT_DIR / "validators.ts"] = "\n".join(zod_lines)
    out[TS_OUT_DIR / "index.ts"] = (
        "// AUTO-GENERATED by infra/ci/codegen_contracts.py — DO NOT EDIT MANUALLY.\n"
        'export * from "./types";\n'
        'export * from "./validators";\n'
    )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Fail if generated files are stale")
    args = parser.parse_args(argv)

    artifacts = render_artifacts()
    stale: list[str] = []
    for path, content in artifacts.items():
        if args.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != content:
                stale.append(str(path))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

    if stale:
        print("Stale generated contract files (run `make codegen-contracts`):", file=sys.stderr)
        for s in stale:
            print(f"  - {s}", file=sys.stderr)
        return 1

    mode = "verified" if args.check else "generated"
    print(f"[codegen_contracts] OK — {mode} {len(artifacts)} contract artifacts (v{CONTRACT_SCHEMA_VERSION}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
