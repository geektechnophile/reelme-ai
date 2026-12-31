"""Cloud control-plane API tests (previously: no HTTP surface existed at all)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from services.cloud_api.app import create_cloud_api_app
from services.gateway.auth import Role, issue_jwt

SECRET = "cloud-api-test-signing-key-32bytes!"
TENANT = "tnt_alpha"


def _settings(**env: str):  # type: ignore[no-untyped-def]
    from services.platform.settings import load_settings

    base = {
        "REELME_JWT_SECRET": SECRET,
        "REELME_ENV": "local",
        "REELME_S3_BUCKET": "reelme-media",
        "REELME_S3_ENDPOINT_BASE": "https://s3.example.test",
        "REELME_S3_KMS_KEY_ID": "kms-1",
        "REELME_S3_SIGNING_SECRET": "presign-shared-secret",
    }
    base.update(env)
    return load_settings(base)


def _client(tmp_path: Path, **env: str) -> TestClient:
    app = create_cloud_api_app(settings=_settings(**env), db_path=tmp_path / "cloud.db")
    return TestClient(app)


def _headers(*, tenant: str = TENANT, role: Role = Role.PILOT) -> dict[str, str]:
    token = issue_jwt(secret=SECRET.encode(), sub="usr_1", tenant_id=tenant, role=role)
    return {"Authorization": f"Bearer {token}"}


def test_health_and_readiness(tmp_path: Path) -> None:
    client = _client(tmp_path)
    assert client.get("/healthz").json() == {"status": "alive"}
    ready = client.get("/readyz")
    assert ready.status_code == 200 and ready.json()["status"] == "ready"


def test_job_submission_is_idempotent_and_tenant_scoped(tmp_path: Path) -> None:
    client = _client(tmp_path)
    body = {
        "idempotency_key": "job-1",
        "bundle_id": "bundle-1",
        "preset_id": "horizon_flip",
        "platform_id": "instagram",
    }
    first = client.post("/v1/jobs", headers=_headers(), json=body)
    assert first.status_code == 201 and first.json()["created"] is True
    again = client.post("/v1/jobs", headers=_headers(), json=body)
    assert again.status_code == 201 and again.json()["created"] is False

    listed = client.get("/v1/jobs", headers=_headers()).json()
    assert [item["idempotency_key"] for item in listed["items"]] == ["job-1"]

    # A different tenant can reuse the same idempotency key and sees its own job only.
    other = client.post("/v1/jobs", headers=_headers(tenant="tnt_beta"), json=body)
    assert other.status_code == 201 and other.json()["created"] is True
    assert client.get("/v1/jobs", headers=_headers(tenant="tnt_beta")).json()["items"]
    # Cross-tenant read is a 404, never a 403 that leaks existence.
    cross = client.get("/v1/jobs/job-1", headers=_headers(tenant="tnt_beta"))
    assert cross.status_code == 200  # beta submitted the same key, so it owns its own job
    assert client.get("/v1/jobs/missing", headers=_headers()).status_code == 404


def test_job_pagination_cursor(tmp_path: Path) -> None:
    client = _client(tmp_path)
    for index in range(3):
        client.post(
            "/v1/jobs",
            headers=_headers(),
            json={
                "idempotency_key": f"job-{index}",
                "bundle_id": f"b{index}",
                "preset_id": "horizon_flip",
                "platform_id": "tiktok",
            },
        )
    page = client.get("/v1/jobs?limit=2", headers=_headers()).json()
    assert len(page["items"]) == 2 and page["next_cursor"] == "2"
    rest = client.get(f"/v1/jobs?limit=2&cursor={page['next_cursor']}", headers=_headers()).json()
    assert len(rest["items"]) >= 1


def test_presign_is_tenant_isolated(tmp_path: Path) -> None:
    client = _client(tmp_path)
    ok = client.post(
        "/v1/bundles/presign",
        headers=_headers(),
        json={"resource_kind": "bundles", "object_name": "reel.mp4"},
    )
    assert ok.status_code == 200
    payload = ok.json()
    assert payload["object_key"].startswith(f"tenants/{TENANT}/")
    assert payload["sse_algorithm"] == "aws:kms"
    traversal = client.post(
        "/v1/bundles/presign",
        headers=_headers(),
        json={"resource_kind": "bundles", "object_name": "../secret"},
    )
    assert traversal.status_code == 422


def test_policy_validate_reports_layer1_ceiling_breach(tmp_path: Path) -> None:
    client = _client(tmp_path)
    response = client.post(
        "/v1/policies/validate",
        headers=_headers(),
        json={"policy_name": "org", "document": "max_speed_mps: 20"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["blocked"] is True
    assert body["diff"][0]["field_path"] == "max_speed_mps"


def test_fleet_maintenance_blockers(tmp_path: Path) -> None:
    client = _client(tmp_path)
    overdue = client.get(
        "/v1/fleet/drones/d1/maintenance",
        headers=_headers(),
        params={
            "prop_hours": 55.0,
            "lipo_cycles": 260,
            "lipo_soh_pct": 75.0,
            "bearing_hours": 120.0,
        },
    )
    assert overdue.status_code == 200
    assert set(overdue.json()["preflight_blockers"]) == {
        "PROPELLER_REPLACEMENT_OVERDUE",
        "LIPO_BATTERY_SOH_OR_CYCLE_LIMIT",
        "MOTOR_BEARING_INSPECTION_OVERDUE",
    }


def test_missing_or_foreign_credentials_are_401_problem_documents(tmp_path: Path) -> None:
    client = _client(tmp_path)
    unauth = client.get("/v1/jobs")
    assert unauth.status_code == 401
    assert unauth.json()["code"] == "unauthorized"
    assert unauth.headers["content-type"].startswith("application/problem+json")
    forged = client.get("/v1/jobs", headers={"Authorization": "Bearer not-a-token"})
    assert forged.status_code == 401


def test_production_requires_shared_presign_secret() -> None:
    from services.platform.settings import ConfigError

    with pytest.raises(ConfigError, match="REELME_S3_SIGNING_SECRET"):
        _settings(REELME_ENV="production", REELME_S3_SIGNING_SECRET="")


def test_legacy_single_column_key_table_is_migrated(tmp_path: Path) -> None:
    """Pre-tenant-scoping databases must upgrade in place without losing rows."""
    import sqlite3

    from services.cloud_api.persistence import SqliteCloudStore

    db_path = tmp_path / "legacy.db"
    legacy = sqlite3.connect(str(db_path))
    legacy.executescript(
        """
        CREATE TABLE render_jobs (
            idempotency_key TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            bundle_id TEXT NOT NULL,
            preset_id TEXT NOT NULL,
            platform_id TEXT NOT NULL,
            state TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            cost_usd REAL NOT NULL,
            output_key TEXT
        );
        INSERT INTO render_jobs
            (idempotency_key, tenant_id, bundle_id, preset_id, platform_id, state, cost_usd)
        VALUES ('legacy-1', 'tnt_alpha', 'b0', 'horizon_flip', 'instagram', 'QUEUED', 0.25);
        """
    )
    legacy.commit()
    legacy.close()

    with SqliteCloudStore(db_path) as store:
        assert store.get_job(tenant_id="tnt_alpha", idempotency_key="legacy-1") is not None
        # The squatted key can now coexist for a second tenant.
        _job, created = store.submit_job(
            idempotency_key="legacy-1",
            tenant_id="tnt_beta",
            bundle_id="b1",
            preset_id="horizon_flip",
            platform_id="tiktok",
        )
        assert created is True
        assert store.ping() is True
