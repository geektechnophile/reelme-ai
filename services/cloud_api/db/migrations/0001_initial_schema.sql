-- Alembic/Postgres+PostGIS initial multi-tenant schema (S14-T2-ST1/ST2/ST3)
-- Note: enterprise fleet tables gated by feature flag 'enterprise_fleet'

CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE tenants (
    tenant_id UUID PRIMARY KEY,
    slug TEXT UNIQUE NOT NULL,
    tier TEXT NOT NULL DEFAULT 'CREATOR_PRO',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE orgs (
    org_id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE roles (
    role_id TEXT PRIMARY KEY,
    description TEXT NOT NULL
);

CREATE TABLE users (
    user_id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    org_id UUID NOT NULL REFERENCES orgs(org_id),
    role_id TEXT NOT NULL REFERENCES roles(role_id),
    email_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE drones (
    drone_id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    uin TEXT UNIQUE,
    weight_class TEXT NOT NULL,
    ip_rating TEXT NOT NULL DEFAULT 'IP54',
    firmware_version TEXT NOT NULL,
    flight_hours_total DOUBLE PRECISION NOT NULL DEFAULT 0.0
);

CREATE TABLE creator_style_profiles (
    profile_id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    user_id UUID NOT NULL REFERENCES users(user_id),
    layer5_preferences_json JSONB NOT NULL,
    erased_at TIMESTAMPTZ
);

CREATE TABLE missions (
    mission_id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    drone_id UUID NOT NULL REFERENCES drones(drone_id),
    pilot_user_id UUID NOT NULL REFERENCES users(user_id),
    home_geom geometry(PointZ, 4326),
    status TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at TIMESTAMPTZ
);

CREATE TABLE bundles (
    bundle_id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    mission_id UUID NOT NULL REFERENCES missions(mission_id),
    manifest_sha256 TEXT NOT NULL,
    wal_recovery_state TEXT NOT NULL,
    retention_expiry_utc TIMESTAMPTZ NOT NULL
);

CREATE TABLE segments (
    segment_id UUID PRIMARY KEY,
    bundle_id UUID NOT NULL REFERENCES bundles(bundle_id) ON DELETE CASCADE,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    segment_index INT NOT NULL,
    s3_key TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    byte_size BIGINT NOT NULL
);

CREATE TABLE reels (
    reel_id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    bundle_id UUID NOT NULL REFERENCES bundles(bundle_id),
    preset_id TEXT NOT NULL,
    platform_id TEXT NOT NULL,
    idempotency_key TEXT UNIQUE NOT NULL,
    c2pa_manifest_json JSONB NOT NULL,
    status TEXT NOT NULL,
    s3_output_key TEXT
);

CREATE TABLE consent_ledger (
    consent_id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    subject_ref_hash TEXT NOT NULL,
    notice_version TEXT NOT NULL,
    purpose TEXT NOT NULL,
    is_minor BOOLEAN NOT NULL DEFAULT FALSE,
    guardian_consent_verified BOOLEAN NOT NULL DEFAULT FALSE,
    granted_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Append-only SHA-256 hash-chained audit ledger
CREATE TABLE audit_ledger (
    seq_id BIGSERIAL PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    prev_hash TEXT NOT NULL,
    record_hash TEXT NOT NULL UNIQUE,
    event_category TEXT NOT NULL,
    payload_json JSONB NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE entitlements (
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    feature_flag TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (tenant_id, feature_flag)
);

CREATE TABLE usage_events (
    event_id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    job_idempotency_key TEXT UNIQUE NOT NULL,
    gpu_seconds DOUBLE PRECISION NOT NULL,
    estimated_cost_usd NUMERIC(10, 4) NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE billing_invoices (
    invoice_id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    period_month TEXT NOT NULL,
    amount_usd NUMERIC(10, 2) NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE refund_credits (
    refund_id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    job_idempotency_key TEXT UNIQUE NOT NULL,
    reason TEXT NOT NULL,
    amount_usd NUMERIC(10, 4) NOT NULL,
    issued_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Feature-flagged enterprise fleet & 4D airspace slot reservations (disabled for CREATOR_PRO)
CREATE TABLE fleet_assignments (
    assignment_id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    drone_id UUID NOT NULL REFERENCES drones(drone_id),
    mission_id UUID NOT NULL REFERENCES missions(mission_id),
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE airspace_slot_reservations (
    slot_id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    drone_id UUID NOT NULL REFERENCES drones(drone_id),
    corridor_geom geometry(PolygonZ, 4326) NOT NULL,
    valid_from TIMESTAMPTZ NOT NULL,
    valid_until TIMESTAMPTZ NOT NULL
);

-- Enforce strict row-level tenant isolation
ALTER TABLE missions ENABLE ROW LEVEL SECURITY;
ALTER TABLE bundles ENABLE ROW LEVEL SECURITY;
ALTER TABLE segments ENABLE ROW LEVEL SECURITY;
ALTER TABLE reels ENABLE ROW LEVEL SECURITY;
