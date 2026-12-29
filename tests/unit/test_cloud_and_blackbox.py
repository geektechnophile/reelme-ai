"""Integration tests for multi-tenant S3 isolation, async render DLQ/refund & Black-Box Ledger (S14)."""

import importlib.util
import sys
import time
from pathlib import Path

import pytest


def _load_mod(name: str, path: str) -> object:
    spec = importlib.util.spec_from_file_location(name, Path(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_multi_tenant_s3_isolation_and_sql_migration() -> None:
    sql = Path("services/cloud-api/db/migrations/0001_initial_schema.sql").read_text(encoding="utf-8")
    for tbl in (
        "tenants", "orgs", "users", "roles", "drones", "creator_style_profiles",
        "missions", "bundles", "segments", "reels", "consent_ledger", "audit_ledger",
        "entitlements", "usage_events", "billing_invoices", "refund_credits",
        "fleet_assignments", "airspace_slot_reservations", "ENABLE ROW LEVEL SECURITY",
    ):
        assert tbl in sql

    mod = _load_mod("cloud_storage", "services/cloud-api/storage.py")
    store = mod.TenantIsolatedS3Store(  # type: ignore[attr-defined]
        bucket="reelme-media",
        kms_key_id="kms-prod-1",
        endpoint_base="https://s3.example.test",
    )
    key_a = store.build_key(tenant_id="tenant_a", resource_kind="bundles", object_name="b1.mp4")
    presigned = store.presign_object(caller_tenant_id="tenant_a", object_key=key_a)
    assert presigned.sse_algorithm == "aws:kms"
    # Cross-tenant read/presign MUST be rejected
    with pytest.raises(PermissionError):
        store.presign_object(caller_tenant_id="tenant_b", object_key=key_a)
    with pytest.raises(ValueError):
        store.build_key(tenant_id="tenant_a", resource_kind="bundles", object_name="../secret")
    assert store.lifecycle_policy()["pitr_rpo_minutes"] <= 15


def test_render_worker_idempotency_retry_dlq_and_auto_refund() -> None:
    mod = _load_mod("render_worker", "services/render-worker/worker.py")
    q = mod.AsyncRenderQueue(max_attempts=3)  # type: ignore[attr-defined]

    j1, is_new1 = q.submit(
        idempotency_key="idem_ok", tenant_id="t1", bundle_id="b1", preset_id="horizon_flip", platform_id="tiktok"
    )
    j2, is_new2 = q.submit(
        idempotency_key="idem_ok", tenant_id="t1", bundle_id="b1", preset_id="horizon_flip", platform_id="tiktok"
    )
    assert is_new1 is True and is_new2 is False and j1 is j2

    # First attempt crashes, second succeeds -> billed strictly ONCE
    calls = {"n": 0}

    def _flaky(_job: object) -> tuple[str, float]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("transient GPU OOM")
        return ("tenants/t1/reels/out.mp4", 18.5)

    assert q.process_job("idem_ok", _flaky).state == "RETRYING"
    done = q.process_job("idem_ok", _flaky)
    assert done.state == "SUCCEEDED" and len(q.billed_keys) == 1

    # Terminal failure -> DLQ + auto-refund credit
    q.submit(idempotency_key="idem_bad", tenant_id="t1", bundle_id="b2", preset_id="horizon_flip", platform_id="tiktok", cost_usd=0.40)

    def _always_fail(_job: object) -> tuple[str, float]:
        raise RuntimeError("corrupt segment")

    q.process_job("idem_bad", _always_fail)
    q.process_job("idem_bad", _always_fail)
    dead = q.process_job("idem_bad", _always_fail)
    assert dead.state == "DEAD_LETTER"
    assert len(q.dlq) == 1
    assert q.refunds["idem_bad"].amount_usd == 0.40


def test_black_box_ledger_reconstruction_and_tamper_detection() -> None:
    mod = _load_mod("black_box", "infra/observability/black_box.py")
    ledger = mod.FlightBlackBoxLedger()  # type: ignore[attr-defined]
    stages = [
        "pilot_auth", "preflight_attestation", "prompt_received",
        "llm_response", "policy_hash", "guardrail_decision",
        "velocity_cmd", "fc_ack", "telemetry_snapshot", "reel_export",
    ]
    for st in stages:
        ledger.append(mission_id="msn_99", correlation_id="corr_99", stage=st, actor_id="pilot_1", payload={"ok": True})

    t0 = time.perf_counter()
    timeline = ledger.reconstruct_mission("msn_99")
    assert len(timeline) == len(stages)
    assert (time.perf_counter() - t0) < 300.0  # << 5 min reconstruction drill SLA
    assert ledger.verify_integrity() == (True, None)

    # Tamper with a middle row -> verifier MUST detect exact seq_id!
    ledger.entries[4].payload["ok"] = False
    ok, bad_seq = ledger.verify_integrity()
    assert ok is False and bad_seq == 5
