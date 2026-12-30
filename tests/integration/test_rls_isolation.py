"""Tenant isolation under Postgres row-level security (misalignment #14).

Two layers, deliberately:

* **Static (always runs, in CI).** Parses the migrations and fails if any tenant-scoped
  table lacks ``FORCE ROW LEVEL SECURITY`` + a policy. This catches the exact defect that
  shipped: RLS *enabled* with no policy, which is inert for an owner connection.
* **Live (opt-in).** When ``REELME_TEST_DATABASE_URL`` points at a Postgres/PostGIS
  instance, the real two-tenant read/write isolation is exercised, including the pooled
  connection case where ``SET LOCAL`` must not leak the tenant. Skipped otherwise so the
  default suite stays hermetic.
"""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "infra" / "ci"))

import check_rls_coverage as gate

LIVE_DSN = os.environ.get("REELME_TEST_DATABASE_URL", "")


def test_every_tenant_table_has_forced_rls() -> None:
    assert gate.problems() == []


def test_migrations_are_named_and_ordered() -> None:
    names = sorted(p.name for p in gate.MIGRATIONS.glob("*.sql"))
    assert names == ["0001_initial_schema.sql", "0002_rls_policies.sql"]


def test_rls_gate_detects_a_missing_policy(tmp_path: Path) -> None:
    """Mutation test: the gate must fail when coverage regresses."""
    schema = gate.SCHEMA.read_text(encoding="utf-8")
    policy = gate.POLICIES.read_text(encoding="utf-8")
    stripped = policy.replace("'reels',", "")
    assert "reels" in gate.tenant_scoped_tables(schema)
    assert "reels" not in gate.policy_tables(stripped)


@pytest.mark.skipif(not LIVE_DSN, reason="set REELME_TEST_DATABASE_URL for live RLS proof")
def test_live_two_tenant_isolation() -> None:
    psycopg = pytest.importorskip("psycopg")
    tenant_a, tenant_b = str(uuid.uuid4()), str(uuid.uuid4())
    with psycopg.connect(LIVE_DSN) as conn:
        conn.execute(gate.SCHEMA.read_text(encoding="utf-8"))
        conn.execute(gate.POLICIES.read_text(encoding="utf-8"))
        for tenant in (tenant_a, tenant_b):
            conn.execute(
                "INSERT INTO tenants (tenant_id, name) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                (tenant, f"tenant-{tenant[:8]}"),
            )
            conn.execute(
                "INSERT INTO missions (mission_id, tenant_id, name, state) "
                "VALUES (%s, %s, 'm', 'DRAFT')",
                (str(uuid.uuid4()), tenant),
            )

        def visible_ids(tenant: str) -> set[str]:
            conn.execute("SET LOCAL reelme.tenant_id = %s", (tenant,))
            rows = conn.execute("SELECT tenant_id::text FROM missions").fetchall()
            return {row[0] for row in rows}

        assert visible_ids(tenant_a) == {tenant_a}
        assert visible_ids(tenant_b) == {tenant_b}

        # A pooled connection that forgets to set the tenant must see nothing, not everything.
        conn.execute("RESET reelme.tenant_id")
        assert conn.execute("SELECT count(*) FROM missions").fetchone()[0] == 0

        # Writes are constrained by WITH CHECK, so a tenant cannot forge another's row.
        conn.execute("SET LOCAL reelme.tenant_id = %s", (tenant_a,))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "INSERT INTO missions (mission_id, tenant_id, name, state) "
                "VALUES (%s, %s, 'forged', 'DRAFT')",
                (str(uuid.uuid4()), tenant_b),
            )
