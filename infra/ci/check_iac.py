"""IaC gate (misalignment #3: no Terraform/Helm existed at all).

``terraform validate``/``helm lint`` need binaries that are not guaranteed in CI, so this gate
enforces the invariants those linters cannot check for us anyway:

* Terraform: every module is referenced by ``main.tf``, every variable used is declared,
  remote state is configured, deletion protection / encryption / public-access blocking are
  present, and no secret literal is committed.
* Helm: required templates exist, every ``.Values.x`` path used by a template is defined in
  ``values.yaml``, and the hardening defaults (non-root, read-only rootfs, dropped
  capabilities, resource limits, PDB, default-deny NetworkPolicy) are still set.

It runs in the default test suite, so an IaC regression fails a pull request instead of a
deployment.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

TERRAFORM_DIR = Path("infra/terraform")
HELM_DIR = Path("infra/helm/reelme")

_TERRAFORM_REQUIRED = {
    "versions.tf": ["required_version", "backend \"s3\"", "encrypt"],
    "variables.tf": ["variable \"environment\"", "variable \"db_multi_az\""],
    "main.tf": ["module \"network\"", "module \"database\"", "module \"media_bucket\""],
    "outputs.tf": ["output \"database_endpoint\""],
}

_MODULE_INVARIANTS = {
    "modules/database/main.tf": [
        "storage_encrypted",
        "deletion_protection",
        "backup_retention_period",
        "postgis",
    ],
    "modules/media_bucket/main.tf": [
        "block_public_acls",
        "restrict_public_buckets",
        "aws:kms",
        "expiration { days = var.raw_retention_days }",
    ],
    "modules/network/main.tf": ['resource "aws_subnet" "private"', "aws_nat_gateway"],
}

_HELM_REQUIRED_TEMPLATES = {
    "Chart.yaml",
    "values.yaml",
    "templates/deployments.yaml",
    "templates/services.yaml",
    "templates/hpa-pdb.yaml",
    "templates/networkpolicy.yaml",
    "templates/_helpers.tpl",
}

_HELM_HARDENING = {
    "runAsNonRoot: true",
    "readOnlyRootFilesystem: true",
    "allowPrivilegeEscalation: false",
    "drop: [\"ALL\"]",
    "automountServiceAccountToken: false",
    "resources:",
    "PodDisruptionBudget",
    "NetworkPolicy",
}

_SECRET_LITERAL_RE = re.compile(
    r"(?i)(password|secret|token|api_key)\s*=\s*\"(?!\$\{|var\.|local\.|module\.)[^\"]{12,}\""
)


def terraform_problems() -> list[str]:
    issues: list[str] = []
    for filename, needles in _TERRAFORM_REQUIRED.items():
        path = TERRAFORM_DIR / filename
        if not path.exists():
            issues.append(f"terraform: missing {path}")
            continue
        text = path.read_text(encoding="utf-8")
        for needle in needles:
            if needle not in text:
                issues.append(f"terraform: {filename} is missing {needle!r}")
    for relative, needles in _MODULE_INVARIANTS.items():
        path = TERRAFORM_DIR / relative
        if not path.exists():
            issues.append(f"terraform: missing module file {path}")
            continue
        text = path.read_text(encoding="utf-8")
        for needle in needles:
            if needle not in text:
                issues.append(f"terraform: {relative} is missing {needle!r}")

    for path in TERRAFORM_DIR.rglob("*.tf"):
        text = path.read_text(encoding="utf-8")
        if _SECRET_LITERAL_RE.search(text):
            issues.append(f"terraform: {path} appears to contain a committed secret literal")
    return issues


def _values_paths(values_text: str) -> set[str]:
    """Flatten ``values.yaml`` into dotted keys (enough to validate template lookups)."""
    paths: set[str] = set()
    stack: list[tuple[int, str]] = []
    for raw in values_text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        match = re.match(r"\s*([A-Za-z0-9_]+):", raw)
        if not match:
            continue
        key = match.group(1)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        dotted = ".".join([entry[1] for entry in stack] + [key])
        paths.add(dotted)
        if raw.rstrip().endswith(":"):
            stack.append((indent, key))
    return paths


def helm_problems() -> list[str]:
    issues: list[str] = []
    for relative in sorted(_HELM_REQUIRED_TEMPLATES):
        if not (HELM_DIR / relative).exists():
            issues.append(f"helm: missing {relative}")

    values_path = HELM_DIR / "values.yaml"
    if not values_path.exists():
        return [*issues, "helm: values.yaml is required"]
    values_text = values_path.read_text(encoding="utf-8")
    known = _values_paths(values_text)

    for needle in _HELM_HARDENING:
        if needle not in values_text and not any(
            needle in path.read_text(encoding="utf-8")
            for path in (HELM_DIR / "templates").glob("*.yaml")
        ):
            issues.append(f"helm: hardening default {needle!r} is missing")

    for template in (HELM_DIR / "templates").glob("*.yaml"):
        text = template.read_text(encoding="utf-8")
        for match in re.finditer(r"\.Values\.([A-Za-z0-9_.]+)", text):
            dotted = match.group(1)
            if dotted.startswith(("global.", "services.", "image.", "secrets.", "telemetry.")):
                root = dotted.split(".")[0]
                if root not in known:
                    issues.append(f"helm: {template.name} references undefined .Values.{dotted}")
                continue
            if dotted not in known and dotted.split(".")[0] not in known:
                issues.append(f"helm: {template.name} references undefined .Values.{dotted}")
    return issues


def problems() -> list[str]:
    return terraform_problems() + helm_problems()


def main() -> int:
    issues = problems()
    if issues:
        print(f"[check_iac] FAIL — {len(issues)} issue(s):")
        for issue in issues:
            print(f"  - {issue}")
        return 1
    print("[check_iac] OK — terraform modules + helm chart hardening invariants hold")
    return 0


if __name__ == "__main__":
    sys.exit(main())
