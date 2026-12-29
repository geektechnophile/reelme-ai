"""Verify sim/docker-compose.yml pins exact image tags, healthchecks, secret hygiene & hardening.

Gates enforced:

1. every service declares an explicit ``image`` tag (never ``:latest``),
2. optionally, every image carries an ``@sha256:`` digest pin (``--require-digests``),
3. every service declares a ``healthcheck``,
4. no command masks failures with ``|| exec sleep infinity``,
5. **secret hygiene**: no service may fall back to a non-empty default value for a
   secret-shaped environment variable (``${VAR:-hunter2}``) — a copy-pasted deployment
   must fail loudly instead of booting with a published credential,
6. **container hardening**: services built or run by this repo must drop capabilities,
   forbid privilege escalation and run with a read-only root filesystem (``app`` profiles).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

import yaml

_SECRET_NAME_RE = re.compile(r"(PASSWORD|PASSWD|SECRET|TOKEN|PRIVATE_KEY|CREDENTIAL)", re.I)
_DEFAULT_FALLBACK_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):-([^}]*)\}")
_HARDENED_PROFILES = {"companion", "gateway", "api", "worker"}


def _check_secrets(name: str, svc: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    environment = svc.get("environment", {})
    if isinstance(environment, list):  # "- KEY=value" form
        pairs = dict(item.split("=", 1) for item in environment if "=" in item)
    else:
        pairs = dict(environment or {})
    for key, value in pairs.items():
        if not _SECRET_NAME_RE.search(str(key)):
            continue
        for match in _DEFAULT_FALLBACK_RE.finditer(str(value)):
            _, default = match.groups()
            if default.strip():
                errors.append(
                    f"{name}: secret '{key}' has a committed default value "
                    f"('${{{match.group(1)}:-…}}'); use ${{{match.group(1)}:?}} instead"
                )
    return errors


def _check_hardening(name: str, svc: dict[str, Any]) -> list[str]:
    if name not in _HARDENED_PROFILES:
        return []
    errors: list[str] = []
    security_opt = " ".join(str(opt) for opt in svc.get("security_opt", []))
    if "no-new-privileges" not in security_opt:
        errors.append(f"{name}: missing security_opt 'no-new-privileges:true'")
    if not svc.get("cap_drop"):
        errors.append(f"{name}: missing cap_drop (drop ALL capabilities)")
    if svc.get("read_only") is not True:
        errors.append(f"{name}: missing read_only root filesystem")
    if not svc.get("stop_grace_period"):
        errors.append(f"{name}: missing stop_grace_period (graceful SIGTERM drain)")
    return errors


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
        errors.extend(_check_secrets(name, svc))
        errors.extend(_check_hardening(name, svc))
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--compose", type=Path, default=Path("sim/docker-compose.yml"))
    parser.add_argument("--require-digests", action="store_true")
    args = parser.parse_args()
    errs = check_compose(args.compose, require_digests=args.require_digests)
    if errs:
        for err in errs:
            print(f"[verify_compose_digests] ERROR: {err}", file=sys.stderr)
        return 1
    mode = "tags+digests" if args.require_digests else "tags+healthchecks"
    print(f"[verify_compose_digests] OK ({mode}+hardening) — {args.compose}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
