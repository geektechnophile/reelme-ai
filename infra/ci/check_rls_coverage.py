"""RLS coverage gate: every tenant-scoped table must have a FORCE RLS policy.

Why a gate and not just a test: the failure mode found in `0001_initial_schema.sql` was
silent — `ENABLE ROW LEVEL SECURITY` with no policy, on tables whose owner (the app role)
bypasses RLS entirely. A new tenant table must not be able to ship without a policy.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

MIGRATIONS = Path("services/cloud_api/db/migrations")
SCHEMA = MIGRATIONS / "0001_initial_schema.sql"
POLICIES = MIGRATIONS / "0002_rls_policies.sql"

_CREATE_RE = re.compile(r"CREATE TABLE (\w+) \((.*?)\n\);", re.S)
_TENANT_COLUMN_RE = re.compile(r"^\s*tenant_id UUID NOT NULL", re.M)


def tenant_scoped_tables(schema_sql: str) -> list[str]:
    """Tables carrying a NOT NULL ``tenant_id`` — the ones that must be isolated."""
    tables = []
    for name, body in _CREATE_RE.findall(schema_sql):
        if _TENANT_COLUMN_RE.search(body):
            tables.append(name)
    return sorted(tables)


def policy_tables(policy_sql: str) -> set[str]:
    match = re.search(r"tenant_tables text\[\] := ARRAY\[(.*?)\]", policy_sql, re.S)
    if not match:
        return set()
    return set(re.findall(r"'(\w+)'", match.group(1)))


def problems() -> list[str]:
    schema_sql = SCHEMA.read_text(encoding="utf-8")
    policy_sql = POLICIES.read_text(encoding="utf-8")
    required = set(tenant_scoped_tables(schema_sql))
    declared = policy_tables(policy_sql)

    issues: list[str] = []
    for table in sorted(required - declared):
        issues.append(f"{table}: tenant-scoped but missing from 0002_rls_policies.sql")
    for table in sorted(declared - required):
        issues.append(f"{table}: policy declared for a table with no NOT NULL tenant_id")
    if "FORCE ROW LEVEL SECURITY" not in policy_sql:
        issues.append("0002 must use FORCE ROW LEVEL SECURITY (owners bypass RLS otherwise)")
    if "current_setting('reelme.tenant_id'" not in policy_sql:
        issues.append("0002 must key policies on current_setting('reelme.tenant_id')")
    if "reject_missing_tenant" not in policy_sql:
        issues.append("0002 must reject writes when reelme.tenant_id is unset")
    return issues


def main() -> int:
    issues = problems()
    if issues:
        print(f"[check_rls_coverage] FAIL — {len(issues)} issue(s):")
        for issue in issues:
            print(f"  - {issue}")
        return 1
    print(f"[check_rls_coverage] OK — {len(policy_tables(POLICIES.read_text(encoding='utf-8')))} tenant tables forced-RLS guarded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
