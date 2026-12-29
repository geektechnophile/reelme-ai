"""Hardened FastAPI Gateway, JWT/RBAC, Single-Pilot Mutex, Replay, WebRTC & Preflight tests (S8-T1/T2/T4)."""

import time

import pytest
from fastapi.testclient import TestClient
from services.gateway.app import create_gateway_app
from services.gateway.auth import AuthError, Role, issue_jwt
from services.gateway.webrtc.signaling import load_ice_servers_from_env, select_stream_health
from starlette.websockets import WebSocketDisconnect

SECRET = b"super-secret-gateway-test-key-32b"


def _good_preflight(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "operating_mode": "SOLO_REC_HANDS_FREE",
        "airspace_cache_fresh": True,
        "police_ban_clear": True,
        "npnt_artifact_valid": True,
        "wind_mps": 3.5,
        "max_safe_wind_mps": 9.0,
        "precipitation_detected": False,
        "drone_ip_rating_ok": True,
        "ambient_temp_c": 26.0,
        "battery_soh_pct": 95.0,
        "battery_cell_delta_v": 0.03,
        "min_cell_voltage_v": 3.92,
        "imu_calibrated": True,
        "compass_calibrated": True,
        "agl_sensor_healthy": True,
        "maintenance_ok": True,
        "free_storage_mb": 20000,
        "min_free_storage_mb": 2048,
        "uin_recorded": False,
        "rpl_recorded": False,
        "insurance_valid": False,
        "waiver_accepted": True,
        "dpdp_privacy_notice_ack": True,
        "rf_link_verified": True,
        "beacon_link_verified": True,
    }
    base.update(over)
    return base


def test_gateway_auth_rbac_lease_mutex_replay_preflight_and_websockets() -> None:
    app, rt = create_gateway_app(jwt_secret=SECRET)
    client = TestClient(app)

    pilot1 = issue_jwt(secret=SECRET, sub="usr_p1", tenant_id="t1", role=Role.PILOT)
    pilot2 = issue_jwt(secret=SECRET, sub="usr_p2", tenant_id="t1", role=Role.PILOT)
    viewer = issue_jwt(secret=SECRET, sub="usr_v1", tenant_id="t1", role=Role.VIEWER)
    sup = issue_jwt(secret=SECRET, sub="usr_sup", tenant_id="t1", role=Role.SAFETY_SUPERVISOR)
    expired = issue_jwt(secret=SECRET, sub="usr_exp", tenant_id="t1", role=Role.PILOT, ttl_s=-10.0)

    # Unauth & expired rejected
    assert client.post("/v1/auth/lease", json={}).status_code == 401
    assert client.post("/v1/auth/lease", headers={"Authorization": f"Bearer {expired}"}, json={}).status_code == 401
    # Viewer cannot acquire control lease or arm
    assert client.post("/v1/auth/lease", headers={"Authorization": f"Bearer {viewer}"}, json={}).status_code == 403
    assert client.post("/v1/arm", headers={"Authorization": f"Bearer {viewer}"}).status_code == 403

    # Pilot 1 acquires lease; Pilot 2 blocked (single-pilot mutex)
    l1 = client.post("/v1/auth/lease", headers={"Authorization": f"Bearer {pilot1}"}, json={})
    assert l1.status_code == 200
    lease1 = l1.json()
    assert client.post("/v1/auth/lease", headers={"Authorization": f"Bearer {pilot2}"}, json={}).status_code == 403

    # Safety supervisor executes audited force-takeover
    lsup = client.post("/v1/auth/lease", headers={"Authorization": f"Bearer {sup}"}, json={"force_takeover": True})
    assert lsup.status_code == 200
    assert len(rt.leases.audit_log) == 1

    # Re-acquire for pilot1 after supervisor releases
    rt.leases.release("usr_sup")
    lease1 = client.post("/v1/auth/lease", headers={"Authorization": f"Bearer {pilot1}"}, json={}).json()

    # Server-side arm() blocked until PreflightAttestation passes!
    assert client.post("/v1/arm", headers={"Authorization": f"Bearer {pilot1}"}).status_code == 412

    # Failing 1 item -> FIX_1_ITEM card & arm() still blocked
    pf_bad = client.post("/v1/preflight/submit", headers={"Authorization": f"Bearer {pilot1}"}, json=_good_preflight(waiver_accepted=False))
    assert pf_bad.json()["summary_card_status"] == "FIX_1_ITEM"
    assert client.post("/v1/arm", headers={"Authorization": f"Bearer {pilot1}"}).status_code == 412

    # Mode B Supervised without UIN/RPL/insurance -> NO_GO
    pf_b = client.post(
        "/v1/preflight/submit",
        headers={"Authorization": f"Bearer {pilot1}"},
        json=_good_preflight(operating_mode="SUPERVISED_COMMERCIAL"),
    )
    assert pf_b.json()["summary_card_status"] == "NO_GO"
    assert len(pf_b.json()["blocking_items"]) == 3

    # Passing preflight -> GREEN -> arm() succeeds
    pf_ok = client.post("/v1/preflight/submit", headers={"Authorization": f"Bearer {pilot1}"}, json=_good_preflight())
    assert pf_ok.json()["summary_card_status"] == "GREEN"
    assert client.post("/v1/arm", headers={"Authorization": f"Bearer {pilot1}"}).json()["armed"] is True

    # Agent prompt, Whisper STT, subject select & mid-flight plan controls
    assert client.post("/v1/agent/prompt", headers={"Authorization": f"Bearer {pilot1}"}, json={"prompt": "orbit right"}).status_code == 200
    assert client.post("/v1/stt/transcribe", headers={"Authorization": f"Bearer {pilot1}"}, json={"audio_b64": "AAAA"}).status_code == 200
    assert client.post("/v1/plan/control", headers={"Authorization": f"Bearer {pilot1}"}, json={"action": "abort_salvage"}).status_code == 200
    assert client.post("/v1/plan/control", headers={"Authorization": f"Bearer {pilot1}"}, json={"action": "hack"}).status_code == 400
    sel_body = {
        "timestamp": {"monotonic_ns": 1, "utc_wall_ns": time.time_ns(), "clock_source": "PHONE_EST", "clock_uncertainty_ms": 5.0},
        "context": {
            "tenant_id": "t1", "org_id": "o1", "user_id": "usr_p1", "drone_id": "d1",
            "session_id": "s1", "mission_id": "m1", "command_id": "c1", "correlation_id": "r1",
        },
        "track_id": "trk_01",
        "subject_class": "person",
        "bbox_norm": [0.2, 0.1, 0.6, 0.9],
    }
    assert client.post("/v1/subject/select", headers={"Authorization": f"Bearer {pilot1}"}, json=sel_body).status_code == 200

    # Unauth WS rejected immediately
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/v1/ws/control?token=bad") as ws:
        ws.receive_json()

    # Valid WS control accepts monotonic nonce & rejects replay!
    with client.websocket_connect(f"/v1/ws/control?token={pilot1}") as ws:
        ws.send_json({"pilot_lease_id": lease1["pilot_lease_id"], "epoch": lease1["epoch"], "seq_num": 1, "nonce": "nonce_0001"})
        assert ws.receive_json()["ack_seq"] == 1
        ws.send_json({"pilot_lease_id": lease1["pilot_lease_id"], "epoch": lease1["epoch"], "seq_num": 2, "nonce": "nonce_0001"})
        err = ws.receive_json()
        assert "Replayed" in err["error"]

    # Telemetry WS emits armed TelemetryFrame
    with client.websocket_connect(f"/v1/ws/telemetry?token={pilot1}") as ws:
        assert ws.receive_json()["armed"] is True

    # WebRTC Signaling WS + adaptive bitrate / JPEG fallback
    with client.websocket_connect(f"/v1/ws/signaling?token={pilot1}") as ws:
        ws.send_json({"type": "offer", "sdp": "v=0"})
        assert ws.receive_json()["type"] == "answer"
    assert select_stream_health(packet_loss_pct=0.2, measured_latency_ms=80.0).active_bitrate_kbps == 4000
    assert select_stream_health(packet_loss_pct=18.0, measured_latency_ms=250.0).mode == "jpeg_fallback"
    assert len(load_ice_servers_from_env()) >= 1
    assert len(rt.signaling.get_snapshot_jpeg()) > 0

    with pytest.raises(ValueError, match="16 bytes"):
        create_gateway_app(jwt_secret=b"short")
    with pytest.raises(AuthError):
        rt.leases.validate_holder("usr_p2", lease1["pilot_lease_id"], lease1["epoch"])
