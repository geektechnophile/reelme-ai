"""Production-hardening tests for the service layer.

Each test asserts a specific finding from
``docs/architecture/production_hardening_audit.md`` is closed: JWT header/lifetime
enforcement, bounded per-caller state, RFC 9457 gateway errors, request-id propagation,
payload caps, readiness/liveness separation, atomic hash-chain appends, pagination,
presigned-URL integrity, render-worker error classification/backoff and policy document
limits.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import threading
from pathlib import Path
from types import ModuleType

import httpx
import pytest
from fastapi.testclient import TestClient
from infra.observability.black_box import FlightBlackBoxLedger
from services.gateway.app import create_gateway_app
from services.gateway.auth import (
    AuthError,
    ControlLeaseManager,
    JwtClaims,
    RateLimiter,
    ReplayGuard,
    Role,
    issue_jwt,
    verify_jwt,
)
from services.platform.settings import Settings, load_settings

SECRET = b"service-hardening-test-key-32-bytes"


def load_service_module(name: str, relative_path: str) -> ModuleType:
    """Import a service file by path (``services/cloud-api`` is not an importable package)."""
    path = Path(relative_path)
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _claims(**over: object) -> JwtClaims:
    base: dict[str, object] = {
        "sub": "usr_1",
        "tenant_id": "tnt_1",
        "role": Role.PILOT,
        "exp_s": 10_000.0,
        "iat_s": 1_000.0,
    }
    base.update(over)
    return JwtClaims(**base)  # type: ignore[arg-type]


def _settings(**env: str) -> Settings:
    return load_settings({"REELME_JWT_SECRET": SECRET.decode(), **env})


# ---------------------------------------------------------------------------
# JWT hardening
# ---------------------------------------------------------------------------


def _forge(header: dict[str, object], payload: dict[str, object]) -> str:
    import base64
    import hashlib
    import hmac

    def enc(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    head = enc(json.dumps(header, separators=(",", ":")).encode())
    body = enc(json.dumps(payload, separators=(",", ":")).encode())
    sig = enc(hmac.new(SECRET, f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig}"


def test_jwt_rejects_unsupported_algorithm_even_with_valid_signature() -> None:
    token = _forge(
        {"alg": "none", "typ": "JWT"},
        {"sub": "u", "tenant_id": "t", "role": "PILOT", "iat": 1_000, "exp": 10_000},
    )
    with pytest.raises(AuthError, match="algorithm"):
        verify_jwt(token, SECRET, now_s=2_000.0)


def test_jwt_rejects_wrong_typ_and_future_iat_and_excess_ttl() -> None:
    with pytest.raises(AuthError, match="type"):
        verify_jwt(
            _forge(
                {"alg": "HS256", "typ": "JWE"},
                {"sub": "u", "tenant_id": "t", "role": "PILOT", "iat": 1, "exp": 100},
            ),
            SECRET,
            now_s=50.0,
        )
    with pytest.raises(AuthError, match="future"):
        verify_jwt(
            _forge(
                {"alg": "HS256", "typ": "JWT"},
                {"sub": "u", "tenant_id": "t", "role": "PILOT", "iat": 10_000, "exp": 10_100},
            ),
            SECRET,
            now_s=5.0,
        )
    with pytest.raises(AuthError, match="lifetime"):
        verify_jwt(
            _forge(
                {"alg": "HS256", "typ": "JWT"},
                {"sub": "u", "tenant_id": "t", "role": "PILOT", "iat": 0, "exp": 10_000},
            ),
            SECRET,
            now_s=10.0,
            max_ttl_s=100.0,
        )


def test_jwt_rejects_not_before_oversized_and_malformed_tokens() -> None:
    with pytest.raises(AuthError, match="not yet valid"):
        verify_jwt(
            _forge(
                {"alg": "HS256", "typ": "JWT"},
                {"sub": "u", "tenant_id": "t", "role": "PILOT", "iat": 0, "exp": 100, "nbf": 90},
            ),
            SECRET,
            now_s=50.0,
        )
    good = issue_jwt(secret=SECRET, sub="u", tenant_id="t", role=Role.PILOT)
    with pytest.raises(AuthError, match="maximum accepted length"):
        verify_jwt(good, SECRET, max_token_bytes=16)
    with pytest.raises(AuthError, match="Malformed"):
        verify_jwt("abc", SECRET)
    with pytest.raises(AuthError, match="signature"):
        verify_jwt(good[:-3] + "aaa", SECRET)
    with pytest.raises(AuthError, match="not configured"):
        verify_jwt(good, b"")
    with pytest.raises(AuthError, match="empty signing secret"):
        issue_jwt(secret=b"", sub="u", tenant_id="t", role=Role.PILOT)
    # Clock-skew leeway is opt-in and bounded.
    short = issue_jwt(
        secret=SECRET, sub="u", tenant_id="t", role=Role.PILOT, ttl_s=10.0, now_s=1_000.0
    )
    assert verify_jwt(short, SECRET, now_s=1_005.0, leeway_s=10.0).sub == "u"
    with pytest.raises(AuthError, match="expired"):
        verify_jwt(short, SECRET, now_s=1_020.0, leeway_s=10.0)


# ---------------------------------------------------------------------------
# Bounded gateway state
# ---------------------------------------------------------------------------


def test_rate_limiter_is_bounded_and_counts_per_key() -> None:
    limiter = RateLimiter(max_requests=2, window_s=1.0, max_keys=5)
    assert limiter.allow("a", now_s=0.0) is True
    assert limiter.allow("a", now_s=0.1) is True
    assert limiter.allow("a", now_s=0.2) is False
    assert limiter.allow("a", now_s=2.0) is True
    for index in range(20):
        limiter.allow(f"caller-{index}", now_s=5.0)
    assert limiter.tracked_keys <= 5


def test_replay_guard_is_bounded_and_rejects_replays() -> None:
    guard = ReplayGuard(max_nonces=4, max_sessions=2)
    guard.check("s1", 1, "nonce_0001")
    with pytest.raises(AuthError, match="Non-monotonic"):
        guard.check("s1", 1, "nonce_0002")
    with pytest.raises(AuthError, match="Replayed"):
        guard.check("s1", 2, "nonce_0001")
    with pytest.raises(AuthError, match="nonce"):
        guard.check("s1", 3, "short")
    with pytest.raises(AuthError, match="maximum length"):
        guard.check("s1", 4, "n" * 300)
    for index in range(10):
        guard.check(f"session-{index}", 1, f"nonce_unique_{index}")
    assert guard.tracked_sessions <= 2


def test_control_lease_audit_log_is_bounded() -> None:
    manager = ControlLeaseManager(max_audit_entries=2)
    supervisor = _claims(sub="sup", role=Role.SAFETY_SUPERVISOR)
    for index in range(5):
        manager.acquire(_claims(sub=f"pilot-{index}"))
        manager.acquire(supervisor, force_takeover=True)
        manager.release("sup")
    assert len(manager.audit_log) == 2


# ---------------------------------------------------------------------------
# Gateway integration: errors, headers, limits, probes, metrics
# ---------------------------------------------------------------------------


def _gateway_client(**env: str) -> tuple[TestClient, object]:
    app, runtime = create_gateway_app(settings=_settings(**env))
    return TestClient(app), runtime


def test_gateway_error_contract_and_request_id_propagation() -> None:
    client, _ = _gateway_client()
    response = client.post("/v1/arm", headers={"X-Request-ID": "req-abcdefgh"})
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["x-request-id"] == "req-abcdefgh"
    assert response.headers["x-correlation-id"] == "req-abcdefgh"
    assert len(response.headers["traceparent"].split("-")[1]) == 32
    body = response.json()
    assert body["code"] == "unauthorized"
    assert body["correlation_id"] == "req-abcdefgh"


def test_gateway_validation_problem_document() -> None:
    client, _ = _gateway_client()
    token = issue_jwt(secret=SECRET, sub="usr_v", tenant_id="t", role=Role.PILOT)
    response = client.post(
        "/v1/agent/prompt",
        headers={"Authorization": f"Bearer {token}"},
        json={"prompt": ""},
    )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["errors"][0]["loc"] == ["body", "prompt"]


def test_gateway_payload_limit_returns_413_not_500() -> None:
    client, _ = _gateway_client(REELME_MAX_PAYLOAD_BYTES="2048")
    token = issue_jwt(secret=SECRET, sub="usr_v", tenant_id="t", role=Role.PILOT)
    big = "x" * 4096
    response = client.post(
        "/v1/agent/prompt",
        headers={"Authorization": f"Bearer {token}", "Content-Length": str(len(big))},
        content=big,
    )
    assert response.status_code == 413
    assert response.json()["code"] == "payload_too_large"


def test_gateway_payload_limit_detects_understated_content_length() -> None:
    client, _ = _gateway_client(REELME_MAX_PAYLOAD_BYTES="1024")
    token = issue_jwt(secret=SECRET, sub="usr_v", tenant_id="t", role=Role.PILOT)
    big = b"y" * 2048
    response = client.post(
        "/v1/agent/prompt",
        headers={"Authorization": f"Bearer {token}", "Content-Length": "10"},
        content=big,
    )
    assert response.status_code == 413


def test_gateway_malformed_content_length_is_not_a_500() -> None:
    client, _ = _gateway_client()
    token = issue_jwt(secret=SECRET, sub="usr_v", tenant_id="t", role=Role.PILOT)
    response = client.post(
        "/v1/agent/prompt",
        headers={"Authorization": f"Bearer {token}", "Content-Length": "not-a-number"},
        content=b'{"prompt": "orbit"}',
    )
    assert response.status_code != 500


def test_gateway_liveness_readiness_and_metrics() -> None:
    client, _ = _gateway_client()
    live = client.get("/healthz")
    assert live.status_code == 200 and live.json()["status"] == "alive"
    ready = client.get("/readyz")
    assert ready.status_code == 200
    assert ready.json()["checks"]["black_box_ledger"] == "ok"

    metrics = client.get("/v1/metrics").text
    for family in (
        "reelme_gateway_requests_total",
        "reelme_gateway_request_duration_seconds_bucket",
        "reelme_gateway_control_rtt_ms_bucket",
        "reelme_gateway_inflight_requests",
        "reelme_black_box_integrity_ok",
        "reelme_prompts_processed_total",
    ):
        assert family in metrics


def test_every_exposed_metric_family_has_help_and_type() -> None:
    """promtool check metrics rejects samples without # HELP/# TYPE headers."""
    client, _ = _gateway_client()
    token = issue_jwt(secret=SECRET, sub="usr_m", tenant_id="t", role=Role.PILOT)
    client.post(
        "/v1/agent/prompt",
        headers={"Authorization": f"Bearer {token}"},
        json={"prompt": "orbit the subject at 5 m"},
    )
    text = client.get("/v1/metrics").text
    declared = {
        line.split()[2]
        for line in text.splitlines()
        if line.startswith("# TYPE")
    }
    sample_names = {
        line.split("{", 1)[0].split(" ", 1)[0]
        for line in text.splitlines()
        if line and not line.startswith("#")
    }
    # Strip histogram suffixes back to their declared family name.
    base_families: set[str] = set()
    for name in sample_names:
        for suffix in ("_bucket", "_sum", "_count"):
            if name.endswith(suffix):
                name = name[: -len(suffix)]
                break
        base_families.add(name)
    assert base_families <= declared, base_families - declared
    for family in (
        "reelme_prompts_processed_total",
        "reelme_prompts_blocked_total",
        "reelme_gateway_uptime_seconds",
    ):
        assert family in declared


def test_gateway_metrics_can_be_disabled() -> None:
    client, _ = _gateway_client(REELME_METRICS_ENABLED="false")
    assert client.get("/v1/metrics").status_code == 404


def test_gateway_lifespan_closes_resources() -> None:
    app, runtime = create_gateway_app(settings=_settings())
    with TestClient(app):
        pass
    assert runtime.shutting_down is True
    assert runtime.http._client is None


def test_gateway_rejects_weak_secret_and_wildcard_origin() -> None:
    with pytest.raises(ValueError, match="16 bytes"):
        create_gateway_app(jwt_secret=b"short")
    with pytest.raises(ValueError, match="credentialed CORS"):
        create_gateway_app(jwt_secret=SECRET, allowed_origins=("*",))
    with pytest.raises(ValueError, match="positive"):
        create_gateway_app(jwt_secret=SECRET, rate_limit_per_s=0)


def test_gateway_websocket_rejects_malformed_json_frame() -> None:
    client, _ = _gateway_client()
    token = issue_jwt(secret=SECRET, sub="usr_ws", tenant_id="t", role=Role.PILOT)
    with client.websocket_connect(f"/v1/ws/control?token={token}") as ws:
        ws.send_text("{not json")
        problem = ws.receive_json()
        assert problem["type"] == "problem"


def test_webrtc_signaling_rejects_non_numeric_health_fields() -> None:
    settings = _settings()
    app, runtime = create_gateway_app(settings=settings)
    token = issue_jwt(secret=SECRET, sub="usr_ws", tenant_id="t", role=Role.PILOT)
    with TestClient(app).websocket_connect(f"/v1/ws/signaling?token={token}") as ws:
        ws.send_json({"type": "health", "packet_loss_pct": "lots"})
        problem = ws.receive_json()
        assert problem["code"] == "validation_error"
    # A rejected health probe never allocates per-session state.
    assert runtime.signaling.active_sessions == 0


def test_signaling_session_state_is_bounded() -> None:
    from services.gateway.webrtc.signaling import WebRtcSignalingHub

    hub = WebRtcSignalingHub(settings=_settings(), max_sessions=3, session_ttl_s=60.0)
    for index in range(10):
        hub.handle_signal(f"session-{index}", {"type": "offer", "sdp": "v=0"})
    assert hub.active_sessions <= 3


def test_signaling_rejects_oversized_sdp_and_candidate_flood() -> None:
    from services.gateway.webrtc.signaling import WebRtcSignalingHub

    hub = WebRtcSignalingHub(settings=_settings())
    with pytest.raises(Exception, match="maximum accepted size"):
        hub.handle_signal("s", {"type": "offer", "sdp": "x" * 40_000})
    for _ in range(64):
        hub.handle_signal("s", {"type": "ice_candidate", "candidate": "c"})
    with pytest.raises(Exception, match="Too many ICE candidates"):
        hub.handle_signal("s", {"type": "ice_candidate", "candidate": "c"})
    with pytest.raises(Exception, match="Unsupported"):
        hub.handle_signal("s", {"type": "bogus"})


# ---------------------------------------------------------------------------
# Persistence: atomic audit chain, atomic refund, pagination
# ---------------------------------------------------------------------------


@pytest.fixture()
def persistence_module() -> object:
    return load_service_module("hardening_persistence", "services/cloud-api/persistence.py")


def test_audit_chain_survives_concurrent_appends(tmp_path: Path, persistence_module: object) -> None:
    store = persistence_module.SqliteCloudStore(tmp_path / "audit.db")  # type: ignore[attr-defined]
    errors: list[BaseException] = []

    def writer(worker: int) -> None:
        try:
            for index in range(15):
                store.append_audit(
                    tenant_id="tnt_a",
                    event_category="CONCURRENT",
                    payload={"worker": worker, "index": index},
                )
        except BaseException as exc:  # pragma: no cover - failure path
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert store.verify_audit_chain() == (True, None)


def test_dead_letter_and_refund_are_atomic(tmp_path: Path, persistence_module: object) -> None:
    store = persistence_module.SqliteCloudStore(tmp_path / "dlq.db")  # type: ignore[attr-defined]
    store.submit_job(
        idempotency_key="job_1",
        tenant_id="tnt_a",
        bundle_id="b",
        preset_id="p",
        platform_id="ig",
        cost_usd=0.4,
    )
    with pytest.raises(PermissionError):
        store.mark_dead_letter_with_refund(
            tenant_id="tnt_b", idempotency_key="job_1", reason="nope"
        )
    store.mark_dead_letter_with_refund(tenant_id="tnt_a", idempotency_key="job_1", reason="gpu_oom")
    job = store.get_job(tenant_id="tnt_a", idempotency_key="job_1")
    assert job is not None and job.state == "DEAD_LETTER" and job.attempts == 1
    assert len(store.list_refunds(tenant_id="tnt_a")) == 1
    store.close()
    store.close()  # idempotent


def test_persistence_pagination_and_validation(tmp_path: Path, persistence_module: object) -> None:
    store = persistence_module.SqliteCloudStore(tmp_path / "page.db")  # type: ignore[attr-defined]
    for index in range(5):
        store.submit_job(
            idempotency_key=f"job_{index}",
            tenant_id="tnt_a",
            bundle_id="b",
            preset_id="p",
            platform_id="ig",
        )
    page = store.list_jobs(tenant_id="tnt_a", limit=2, offset=0)
    assert len(page) == 2
    assert len(store.list_jobs(tenant_id="tnt_a", limit=2, offset=2)) == 2
    with pytest.raises(ValueError):
        store.list_jobs(tenant_id="tnt_a", limit=0)
    assert len(store.list_jobs(tenant_id="tnt_a", limit=10_000)) == 5  # clamped, not unbounded
    with pytest.raises(ValueError):
        store.submit_job(
            idempotency_key="bad",
            tenant_id="tnt_a",
            bundle_id="b",
            preset_id="p",
            platform_id="ig",
            cost_usd=-1,
        )
    # Same idempotency key from another tenant never leaks the row.
    store.submit_job(
        idempotency_key="shared",
        tenant_id="tnt_a",
        bundle_id="b",
        preset_id="p",
        platform_id="ig",
    )
    with pytest.raises(PermissionError):
        store.submit_job(
            idempotency_key="shared",
            tenant_id="tnt_b",
            bundle_id="b",
            preset_id="p",
            platform_id="ig",
        )
    store.close()


def test_postgres_store_is_lazy_and_actionable() -> None:
    module = load_service_module("hardening_pg", "services/cloud-api/persistence.py")
    store = module.PostgresCloudStore("postgresql://u:p@localhost:5432/db")  # type: ignore[attr-defined]
    import importlib.util

    if importlib.util.find_spec("psycopg") is None:
        with pytest.raises(RuntimeError, match="psycopg"):
            store.ping()
    with pytest.raises(ValueError):
        store.fetch_tenant_reels(tenant_id="")


# ---------------------------------------------------------------------------
# Object storage: signed presign, traversal-proof keys
# ---------------------------------------------------------------------------


def test_presigned_urls_are_actually_signed() -> None:
    module = load_service_module("hardening_storage", "services/cloud-api/storage.py")
    store = module.TenantIsolatedS3Store(  # type: ignore[attr-defined]
        bucket="reelme-media",
        kms_key_id="kms-1",
        endpoint_base="https://s3.example.test",
        signing_secret="unit-test-signing-secret",
        presign_max_ttl_s=600,
    )
    key = store.build_key(tenant_id="tenant_a", resource_kind="reels", object_name="r1.mp4")
    presigned = store.presign_object(caller_tenant_id="tenant_a", object_key=key, expires_in_s=300)
    query = presigned.url.split("?", 1)[1]
    assert "X-Amz-Signature=" in query
    assert store.verify_presigned_query(object_key=key, query=query) is True
    assert store.verify_presigned_query(object_key=key, query=query, now_s=10**12) is False
    with pytest.raises(ValueError, match="expires_in_s"):
        store.presign_object(caller_tenant_id="tenant_a", object_key=key, expires_in_s=99_999)
    with pytest.raises(ValueError, match="expires_in_s"):
        store.presign_object(caller_tenant_id="tenant_a", object_key=key, expires_in_s=1)
    with pytest.raises(PermissionError):
        store.presign_object(caller_tenant_id="tenant_b", object_key=key)


def test_storage_rejects_traversal_and_unknown_kinds() -> None:
    module = load_service_module("hardening_storage2", "services/cloud-api/storage.py")
    store = module.TenantIsolatedS3Store(  # type: ignore[attr-defined]
        bucket="b", kms_key_id="k", endpoint_base="https://s3.example.test"
    )
    for bad in ("../secret", "a/b", "a\\b", "", "x" * 200, ".hidden"):
        with pytest.raises(ValueError):
            store.build_key(tenant_id="tenant_a", resource_kind="reels", object_name=bad)
    with pytest.raises(ValueError, match="resource_kind"):
        store.build_key(tenant_id="tenant_a", resource_kind="secrets", object_name="a.mp4")
    with pytest.raises(ValueError):
        store.build_key(tenant_id="..", resource_kind="reels", object_name="a.mp4")
    with pytest.raises(PermissionError, match="traversal"):
        store.presign_object(caller_tenant_id="tenant_a", object_key="tenants/tenant_a/a/../b")


# ---------------------------------------------------------------------------
# Render worker: classification, backoff, bounded state
# ---------------------------------------------------------------------------


def test_render_worker_permanent_failure_skips_retries_and_redacts() -> None:
    module = load_service_module("hardening_worker", "services/render-worker/worker.py")
    queue = module.AsyncRenderQueue(max_attempts=3, max_tracked_jobs=4, dlq_max_entries=2)  # type: ignore[attr-defined]
    queue.submit(
        idempotency_key="bad_input",
        tenant_id="t1",
        bundle_id="b",
        preset_id="p",
        platform_id="ig",
        cost_usd=0.5,
    )

    def render(_job: object) -> tuple[str, float]:
        raise module.PermanentRenderError("bundle preflight failed: pilot@example.com")  # type: ignore[attr-defined]

    job = queue.process_job("bad_input", render)
    assert job.state == "DEAD_LETTER"
    assert job.attempts == 1
    assert "pilot@example.com" not in queue.refunds["bad_input"].reason
    assert queue.refunds["bad_input"].reason == "TERMINAL_WORKER_FAILURE:permanent_failure"


def test_render_worker_retry_backoff_and_due_jobs() -> None:
    module = load_service_module("hardening_worker2", "services/render-worker/worker.py")
    now = {"t": 0.0}
    queue = module.AsyncRenderQueue(  # type: ignore[attr-defined]
        max_attempts=3, clock=lambda: now["t"], retry_policy=module.RetryPolicy(base_s=10.0, jitter=lambda: 1.0)  # type: ignore[attr-defined]
    )
    queue.submit(idempotency_key="j", tenant_id="t1", bundle_id="b", preset_id="p", platform_id="ig")

    def boom(_job: object) -> tuple[str, float]:
        raise RuntimeError("transient GPU OOM")

    job = queue.process_job("j", boom)
    assert job.state == "RETRYING"
    assert job.last_error_code == "RuntimeError"
    assert job.next_retry_at_monotonic_s is not None
    assert job.next_retry_at_monotonic_s >= 10.0
    assert queue.due_jobs() == []
    now["t"] = 1_000.0
    assert [row.idempotency_key for row in queue.due_jobs()] == ["j"]
    with pytest.raises(ValueError, match="Unknown render job"):
        queue.process_job("missing", boom)


def test_render_worker_dlq_and_billed_sets_are_bounded() -> None:
    module = load_service_module("hardening_worker3", "services/render-worker/worker.py")
    queue = module.AsyncRenderQueue(max_attempts=1, max_tracked_jobs=5, dlq_max_entries=3)  # type: ignore[attr-defined]

    def boom(_job: object) -> tuple[str, float]:
        raise RuntimeError("always")

    for index in range(10):
        queue.submit(
            idempotency_key=f"job-{index}",
            tenant_id="t1",
            bundle_id="b",
            preset_id="p",
            platform_id="ig",
        )
        queue.process_job(f"job-{index}", boom)
    assert queue.dlq_size <= 3
    assert queue.tracked_jobs <= 5
    assert queue.refund_credits_total <= 5


# ---------------------------------------------------------------------------
# Policy Studio document limits
# ---------------------------------------------------------------------------


def test_policy_studio_rejects_duplicate_oversized_and_non_numeric_documents() -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    module = load_service_module("hardening_policy", "services/cloud-api/admin/policies/service.py")
    service = module.PolicyStudioService(  # type: ignore[attr-defined]
        layer1_ceilings={"max_speed_mps": 15.0},
        signing_key=Ed25519PrivateKey.generate(),
        max_document_bytes=512,
        history_max_entries=2,
    )
    with pytest.raises(ValueError, match="Duplicate policy key"):
        service.parse_and_diff("max_speed_mps: 5\nmax_speed_mps: 9\n")
    with pytest.raises(ValueError, match="byte limit"):
        service.parse_and_diff("max_speed_mps: 5\n" + "# pad\n" * 200)
    with pytest.raises(ValueError, match="must be numeric"):
        service.parse_and_diff("max_speed_mps: fast\n")
    with pytest.raises(ValueError, match="empty"):
        service.parse_and_diff("   ")
    with pytest.raises(ValueError, match="mapping"):
        service.parse_and_diff("- 1\n- 2\n")
    deep = "root:\n" + "".join(
        f"{'  ' * index}k{index}:\n" for index in range(1, 40)
    ) + "  " * 40 + "leaf: 1\n"
    deep_service = module.PolicyStudioService(  # type: ignore[attr-defined]
        layer1_ceilings={"max_speed_mps": 15.0},
        signing_key=Ed25519PrivateKey.generate(),
        max_document_bytes=1_000_000,
    )
    with pytest.raises(ValueError, match="nested too deeply"):
        deep_service.parse_and_diff(deep)

    service.sign_and_publish(policy_name="p.yaml", raw_yaml_or_json="max_speed_mps: 5\n", author="ops")
    service.sign_and_publish(policy_name="p.yaml", raw_yaml_or_json="max_speed_mps: 6\n", author="ops")
    service.sign_and_publish(policy_name="p.yaml", raw_yaml_or_json="max_speed_mps: 7\n", author="ops")
    assert len(service.history) <= 2
    assert len(service.audit_entries) <= 2
    with pytest.raises(ValueError, match="positive max_speed_mps"):
        service.dry_run_preview({"max_speed_mps": 0}, 5.0)


# ---------------------------------------------------------------------------
# OTA: digest charset and downgrade protection
# ---------------------------------------------------------------------------


def test_ota_rejects_non_hex_digest_and_downgrade() -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from dynamic_config_loader.signing import StaticKeyProvider, sign_payload

    module = load_service_module("hardening_ota", "infra/ota/updater.py")
    private_key = Ed25519PrivateKey.generate()
    keys = StaticKeyProvider({"k1": private_key.public_key()})

    def bundle(version: str, digest: str = "a" * 64) -> object:
        canonical = json.dumps(
            {
                "version": version,
                "rootfs_sha256": digest,
                "container_sha256": digest,
                "model_weights_sha256": digest,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        return module.OtaBundle(  # type: ignore[attr-defined]
            version=version,
            rootfs_sha256=digest,
            container_sha256=digest,
            model_weights_sha256=digest,
            signature_b64=sign_payload(canonical, private_key),
            key_id="k1",
        )

    updater = module.SignedAbOtaUpdater(keys)  # type: ignore[attr-defined]
    with pytest.raises(ValueError, match="hex"):
        updater.apply_update(
            bundle("1.1.0", digest="z" * 64),
            is_armed=False,
            is_airborne=False,
            boot_self_test_passed=True,
        )
    state = updater.apply_update(
        bundle("1.1.0"), is_armed=False, is_airborne=False, boot_self_test_passed=True
    )
    assert state.active_slot == "B"
    with pytest.raises(module.OtaDowngradeError):  # type: ignore[attr-defined]
        updater.apply_update(
            bundle("1.0.0"), is_armed=False, is_airborne=False, boot_self_test_passed=True
        )
    with pytest.raises(ValueError, match="semantic version"):
        module.parse_semver("v1")  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# Companion runtime & black-box ledger bounds
# ---------------------------------------------------------------------------


def test_black_box_ledger_retention_window_still_verifies() -> None:
    ledger = FlightBlackBoxLedger(max_entries=5)
    for index in range(12):
        ledger.append(
            mission_id="msn",
            correlation_id="c",
            stage=f"stage-{index}",
            actor_id="pilot",
            payload={"i": index},
        )
    assert len(ledger.entries) == 5
    assert ledger.dropped_entries == 7
    assert ledger.verify_integrity() == (True, None)
    assert [entry.seq_id for entry in ledger.entries] == [8, 9, 10, 11, 12]
    # Tampering inside the retained window is still detected.
    ledger.entries[0].payload["i"] = -1
    assert ledger.verify_integrity() == (False, 8)
    with pytest.raises(ValueError):
        FlightBlackBoxLedger(max_entries=0)


def test_companion_runtime_uses_configured_home_datum_and_closes() -> None:
    from services.companion.runtime import CompanionRuntime

    settings = _settings(REELME_HOME_LAT_DEG="12.9", REELME_HOME_LON_DEG="77.6")
    runtime = CompanionRuntime(settings=settings)
    assert runtime.deployment.scrubber_origin == (12.9, 77.6)
    assert runtime.deployment.home_amsl_m == 160.0
    frame = asyncio.run(runtime.current_telemetry())
    assert frame.context.mission_id == "msn_live"
    asyncio.run(runtime.aclose())
    asyncio.run(runtime.aclose())  # idempotent

    # The pilot home coordinates must never be committed to source again.
    source = Path("services/companion").rglob("*.py")
    assert all("13.6288" not in path.read_text(encoding="utf-8") for path in source)


def test_companion_runtime_reports_unconfigured_home_as_neutral_origin() -> None:
    from services.companion.runtime import CompanionRuntime

    runtime = CompanionRuntime(settings=_settings())
    assert runtime.deployment.home_configured is False
    assert runtime.deployment.scrubber_origin == (0.0, 0.0)


def test_deep_health_payload_contract_is_unchanged() -> None:
    client, _ = _gateway_client()
    body = client.get("/v1/healthz").json()
    assert set(body) == {
        "status",
        "black_box_integrity_ok",
        "tampered_seq_id",
        "armed",
        "prompts_processed",
    }


def test_gateway_rejects_oversized_ws_message() -> None:
    from starlette.websockets import WebSocketDisconnect

    client, _ = _gateway_client(REELME_WS_MAX_MESSAGE_BYTES="1024")
    token = issue_jwt(secret=SECRET, sub="usr_ws", tenant_id="t", role=Role.PILOT)
    with (
        pytest.raises(WebSocketDisconnect),  # close code 1009 (message too big)
        client.websocket_connect(f"/v1/ws/control?token={token}") as ws,
    ):
        ws.send_text("z" * 2048)
        ws.receive_json()


def test_httpx_is_configured_with_trust_env_disabled() -> None:
    """A shared pool must not silently inherit proxy credentials from the environment."""
    from services.platform.http import UpstreamClient

    client = UpstreamClient(_settings())
    asyncio_pool = client

    async def _open() -> httpx.AsyncClient:
        return await asyncio_pool._get_client()

    http_client = asyncio.run(_open())
    assert http_client.trust_env is False
    assert http_client.follow_redirects is False
