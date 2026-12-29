"""Verify sim/docker-compose.yml pins exact image tags (no :latest), healthchecks & optional @sha256 digests."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml


def check_compose(compose_path: Path, *, require_digests: bool = False) -> list[str]:
    errors: list[str] = []
    data = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    services = data.get("services", {})
    for name, svc in services.items():
        image = str(svc.get("image", ""))
        if not image:
            errors.append(f"{name}: missing image")
        elif ":latest" in image:
            errors.append(f"{name}: forbidden :latest tag in '{image}'")
        elif require_digests and "@sha256:" not in image:
            errors.append(f"{name}: missing @sha256: digest pin in '{image}' (BR-26)")
        if "healthcheck" not in svc:
            errors.append(f"{name}: missing healthcheck")
        cmd = str(svc.get("command", ""))
        if "|| exec sleep infinity" in cmd:
            errors.append(f"{name}: command masks failures with '|| exec sleep infinity'")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--compose", type=Path, default=Path("sim/docker-compose.yml"))
    parser.add_argument("--require-digests", action="store_true")
    args = parser.parse_args()
    errs = check_compose(args.compose, require_digests=args.require_digests)
    if errs:
        for e in errs:
            print(f"[verify_compose_digests] ERROR: {e}", file=sys.stderr)
        return 1
    mode = "tags+digests" if args.require_digests else "tags+healthchecks"
    print(f"[verify_compose_digests] OK ({mode}) — {args.compose}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
