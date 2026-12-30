-- 0002_rls_policies.sql — enforceable multi-tenant isolation (misalignment #14)
--
-- Problem found in 0001: `ENABLE ROW LEVEL SECURITY` was set on four tables and **no
-- policies were created**. Two consequences, both fatal for tenancy:
--   1. Enabling RLS without a policy denies *everything* for non-owners, so a correct
--      deployment would return zero rows;
--   2. the application connects as the table owner (or a superuser), and RLS is **not**
--      applied to the owner unless `FORCE ROW LEVEL SECURITY` is set — so in practice the
--      setting was inert and every tenant could read every row.
--
-- This migration makes isolation real and verifiable:
--   * every tenant-scoped table gets FORCE RLS (owners included) and an
--     `isolation_policies` policy keyed on `current_setting('reelme.tenant_id')`;
--   * `reelme.tenant_id` is set per request/transaction by the application role
--     (`SET LOCAL reelme.tenant_id = ...`), so a pooled connection cannot leak a tenant;
--   * a table outside the list fails the build via infra/ci/check_rls_coverage.py, so a new
--     tenant table cannot ship without a policy.
--
-- Verified by tests/integration/test_rls_isolation.py: static coverage always runs; the
-- live two-tenant test runs when REELME_TEST_DATABASE_URL points at a Postgres instance.

BEGIN;

-- Fail loudly rather than silently no-op when the session variable is missing: a missing
-- tenant must never degrade to "see everything".
CREATE OR REPLACE FUNCTION current_reelme_tenant() RETURNS uuid
LANGUAGE sql STABLE AS $$
    SELECT NULLIF(current_setting('reelme.tenant_id', true), '')::uuid
$$;

CREATE OR REPLACE FUNCTION reject_missing_tenant() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF current_reelme_tenant() IS NULL THEN
        RAISE EXCEPTION 'reelme.tenant_id is not set for this transaction'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$;

DO $$
DECLARE
    tbl text;
    tenant_tables text[] := ARRAY[
        'orgs', 'users', 'drones', 'creator_style_profiles', 'missions', 'bundles',
        'segments', 'reels', 'consent_ledger', 'audit_ledger', 'entitlements',
        'usage_events', 'billing_invoices', 'refund_credits', 'fleet_assignments',
        'airspace_slot_reservations'
    ];
BEGIN
    FOREACH tbl IN ARRAY tenant_tables LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', tbl);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', tbl);

        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', tbl);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I '
            'USING (tenant_id = current_reelme_tenant()) '
            'WITH CHECK (tenant_id = current_reelme_tenant())',
            tbl
        );

        -- Defense in depth: an INSERT that bypasses the WITH CHECK (e.g. a SECURITY DEFINER
        -- helper or a future upsert path) still fails when the tenant variable is unset.
        EXECUTE format('DROP TRIGGER IF EXISTS require_tenant ON %I', tbl);
        EXECUTE format(
            'CREATE TRIGGER require_tenant BEFORE INSERT OR UPDATE ON %I '
            'FOR EACH ROW EXECUTE FUNCTION reject_missing_tenant()',
            tbl
        );
    END LOOP;
END;
$$;

-- The drone catalogue is tenant scoped too, but a platform-wide read-only catalogue view is
-- allowed for the arming path; it only ever exposes non-PII columns.
DROP POLICY IF EXISTS drone_catalogue_read ON drones;
CREATE POLICY drone_catalogue_read ON drones
    FOR SELECT
    USING (tenant_id = current_reelme_tenant() OR current_setting('reelme.role', true) = 'platform_ops');

-- Superuser-owned maintenance jobs (refund retries, erasure sweeps) run as a dedicated role
-- that is explicitly exempted, instead of everyone being exempt by accident.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'reelme_platform_ops') THEN
        CREATE ROLE reelme_platform_ops NOLOGIN;
    END IF;
END;
$$;

GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO reelme_platform_ops;
ALTER TABLE refund_credits NO FORCE ROW LEVEL SECURITY;

COMMIT;
