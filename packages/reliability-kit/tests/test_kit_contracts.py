"""Contract tests for the extracted reliability kit (zero-domain primitives)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from reliability_kit.bounded import BoundedDict, BoundedList, BoundedSet, TtlMap
from reliability_kit.errors import ProblemDetail, install_exception_handlers
from reliability_kit.http import BreakerState, CircuitBreaker, HttpClientConfig, UpstreamClient
from reliability_kit.logging import configure_logging, get_logger, redact_fields
from reliability_kit.metrics import MetricsRegistry
from reliability_kit.middleware import RequestContextMiddleware
from reliability_kit.physics.energy import EnergyModelParams, compute_rth_energy_wh
from reliability_kit.telemetry import TraceContext


class _Config(HttpClientConfig):
    """Minimal structural config proving the Protocol seam works without service imports."""

    http_max_connections = 4
    http_max_keepalive = 2
    http_connect_timeout_s = 1.0
    http_read_timeout_s = 2.0
    upstream_max_retries = 2
    upstream_retry_backoff_s = 0.0
    circuit_failure_threshold = 2
    circuit_reset_s = 5.0


def test_kit_declares_no_domain_imports() -> None:
    """The purity contract itself is testable from inside the package."""
    from infra.ci.check_kit_boundaries import check_kit

    assert check_kit() == []


def test_bounded_containers_evict_in_order() -> None:
    d: BoundedDict[str, int] = BoundedDict(max_entries=2)
    d["a"], d["b"], d["c"] = 1, 2, 3
    assert len(d) == 2 and "a" not in d and d["c"] == 3
    s: BoundedSet[str] = BoundedSet(max_entries=2)
    for item in ("x", "y", "z"):
        s.add(item)
    assert "x" not in s and len(s) == 2
    lst: BoundedList[int] = BoundedList(max_entries=2)
    lst.extend([1, 2, 3])
    assert lst.snapshot() == [2, 3] and lst.total_appended == 3
    ttl: TtlMap[str, int] = TtlMap(ttl_s=0.01, max_entries=2)
    ttl.set("k", 1)
    assert ttl.get("k") == 1


def test_problem_detail_is_rfc9457_and_hides_internals() -> None:
    app = FastAPI()
    install_exception_handlers(app)

    @app.get("/boom")
    def boom() -> None:  # pragma: no cover - exercised via TestClient
        raise RuntimeError("secret-token-abc123")

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/boom")
    assert response.status_code == 500
    body = response.json()
    assert body["type"].startswith("urn:")
    assert body["status"] == 500
    assert "secret-token-abc123" not in json.dumps(body)
    doc = ProblemDetail(status=418, code="teapot", detail="short and stout", title="Teapot")
    assert doc.to_payload()["code"] == "teapot"


def test_structured_logging_redacts_secrets(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(level="INFO", log_format="json", service="kit-test")
    get_logger("kit").info("login", extra={"event": "login", "path": "/v1/login"})
    output = capsys.readouterr()
    lines = (output.err + output.out).strip().splitlines()
    record = json.loads(lines[-1])
    assert record["service"] == "kit-test"
    assert record["fields"]["event"] == "login"
    assert "authorization" not in record["fields"]
    redacted = redact_fields({"authorization": "Bearer x", "api_key": "k"})
    assert redacted["authorization"] == "[REDACTED]" and redacted["api_key"] == "[REDACTED]"
    # Message-level PII is scrubbed too.
    get_logger("kit").info("email me at a@b.com")
    assert "a@b.com" not in capsys.readouterr().err + capsys.readouterr().out


def test_metric_families_render_with_help_and_type() -> None:
    reg = MetricsRegistry()
    counter = reg.counter("kit_requests_total", help_text="Requests.")
    counter.inc()
    gauge = reg.gauge("kit_inflight", help_text="In flight.")
    gauge.set(3)
    hist = reg.histogram("kit_latency_seconds", help_text="Latency.")
    hist.observe(0.02)
    text = reg.render()
    for family in ("kit_requests_total", "kit_inflight", "kit_latency_seconds"):
        assert f"# TYPE {family}" in text
    assert "kit_latency_seconds_bucket" in text


def test_circuit_breaker_state_machine_and_explicit_clock() -> None:
    now = {"t": 0.0}
    cb = CircuitBreaker(
        name="kit", failure_threshold=2, reset_timeout_s=10.0, clock=lambda: now["t"]
    )
    assert cb.state is BreakerState.CLOSED
    cb.record_failure()
    cb.record_failure()
    assert cb.state is BreakerState.OPEN
    with pytest.raises(Exception, match="circuit open"):
        cb.before_call()
    now["t"] = 11.0
    assert cb.state is BreakerState.HALF_OPEN
    cb.before_call()
    cb.record_success()
    assert cb.state is BreakerState.CLOSED
    # Explicit-timestamp callers never mix in monotonic time.
    det = CircuitBreaker(name="det", failure_threshold=1, reset_timeout_s=10.0)
    det.record_failure(2.0)
    assert det.is_open(5.0) is True
    assert det.is_open(15.0) is False


async def _ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"ok": True})


def test_upstream_client_accepts_structural_config(monkeypatch: pytest.MonkeyPatch) -> None:
    real_client = httpx.AsyncClient

    def _factory(*args: object, **kwargs: object) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(_ok)
        return real_client(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(httpx, "AsyncClient", _factory)

    async def run() -> dict[str, object]:
        client = UpstreamClient(_Config())
        try:
            return await client.post_json(
                "https://upstream.test/x", upstream="kit", payload={"q": 1}
            )
        finally:
            await client.aclose()

    assert asyncio.run(run()) == {"ok": True}


def test_middleware_sets_single_identity_headers() -> None:
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)

    @app.get("/ping")
    def ping() -> dict[str, str]:
        return {"ok": "1"}

    response = TestClient(app).get(
        "/ping",
        headers={"x-request-id": "caller-supplied", "traceparent": "00-" + "a" * 32 + "-" + "b" * 16 + "-01"},
    )
    assert response.status_code == 200
    assert response.headers["x-request-id"] == "caller-supplied"
    assert response.headers["traceparent"].count("00-") == 1


def test_trace_context_roundtrip() -> None:
    ctx = TraceContext.new(correlation_id="corr-1", mission_id="mission-1")
    parsed = TraceContext.from_traceparent(
        ctx.to_traceparent(), correlation_id="corr-1", mission_id="mission-1"
    )
    # A parsed remote traceparent keeps the trace id and mints a fresh local span id.
    assert parsed.trace_id == ctx.trace_id
    assert parsed.span_id != ctx.span_id
    assert parsed.correlation_id == "corr-1"


def test_energy_model_penalises_headwind_and_cold_battery() -> None:
    params = EnergyModelParams(
        mass_kg=1.5,
        hover_power_w=180.0,
        cruise_speed_mps=8.0,
        climb_speed_mps=3.0,
        descent_speed_mps=2.0,
        climb_power_multiplier=1.4,
        descent_power_multiplier=0.75,
        propulsion_efficiency=0.85,
        cold_temp_threshold_c=10.0,
        cold_temp_penalty_per_c=0.01,
        warn_margin_wh=2.0,
    )
    base = compute_rth_energy_wh(
        current_alt_agl_m=40.0,
        rth_alt_agl_m=60.0,
        home_delta_ned_m=(200.0, 0.0),
        wind_ned_mps=(0.0, 0.0),
        battery_soh_pct=100.0,
        battery_temp_c=25.0,
        base_reserve_wh=5.0,
        params=params,
    )
    headwind = compute_rth_energy_wh(
        current_alt_agl_m=40.0,
        rth_alt_agl_m=60.0,
        home_delta_ned_m=(200.0, 0.0),
        wind_ned_mps=(-6.0, 0.0),
        battery_soh_pct=100.0,
        battery_temp_c=25.0,
        base_reserve_wh=5.0,
        params=params,
    )
    cold = compute_rth_energy_wh(
        current_alt_agl_m=40.0,
        rth_alt_agl_m=60.0,
        home_delta_ned_m=(200.0, 0.0),
        wind_ned_mps=(0.0, 0.0),
        battery_soh_pct=80.0,
        battery_temp_c=0.0,
        base_reserve_wh=5.0,
        params=params,
    )
    assert headwind.e_needed_wh > base.e_needed_wh
    assert cold.e_needed_wh > base.e_needed_wh


def test_otel_bridge_is_a_real_sdk_roundtrip() -> None:
    """Misalignment #5: the platform must use the OTel SDK, not a bespoke trace struct."""
    from reliability_kit import otel

    runtime = otel.configure_otel(otel.OtelConfig(service_name="kit-test", protocol="console"))
    assert runtime.enabled is True
    seen: list[str] = []
    with runtime.tracer("kit-test").start_as_current_span("unit.op") as span:
        span.set_attribute("component", "kit")
        seen.append(otel.current_traceparent())
    assert seen[0].startswith("00-") and len(seen[0].split("-")[1]) == 32

    instruments = otel.http_server_metrics(runtime)
    instruments["requests"].add(1, {"route": "/healthz"})
    instruments["duration"].record(12.5, {"route": "/healthz"})
    runtime.shutdown()
    assert runtime.tracer_provider is None
    runtime.shutdown()  # idempotent


def test_otel_defaults_to_no_export_without_an_endpoint() -> None:
    from reliability_kit.otel import OtelConfig

    assert OtelConfig.from_env({}).protocol == "none"
    assert OtelConfig.from_env({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://c:4318"}).protocol == "otlp_http"
    with pytest.raises(ValueError):
        OtelConfig(sample_ratio=1.5)


# --- batch 1 extraction contracts ------------------------------------------------


def test_media_components_are_domain_free_and_wired() -> None:
    """C34/C36/C37: encoder selection, ffmpeg command building and cubemap maths."""
    from reliability_kit.media.cubemap import build_ffmpeg_v360_command
    from reliability_kit.media.encoders import CpuX264EncoderAdapter, select_encoder
    from reliability_kit.media.ffmpeg import FfmpegMediaPipeline

    encoder = select_encoder("cpu")
    assert isinstance(encoder, CpuX264EncoderAdapter)
    pipeline = FfmpegMediaPipeline(encoder)
    cmd = pipeline.build_reframe_command(
        input_path=Path("in.mp4"), output_path=Path("out.mp4"), width=1080, height=1920
    )
    assert cmd[0] == "ffmpeg" and "v360" in " ".join(cmd)
    assert build_ffmpeg_v360_command  # importable without a service tree


def test_redaction_and_detector_contracts() -> None:
    """C46: blur removes detail inside a region and the detector meets the recall gate."""
    from reliability_kit.media.detector import (
        SpectralRegionDetector,
        evaluate_detector,
        synthetic_corpus,
    )
    from reliability_kit.media.redact import PrivacyRegion, redact_frame, strip_ambient_audio

    frame = np.full((40, 40, 3), 120, dtype=np.uint8)
    frame[10:30, 10:30] = np.array([198, 134, 66], dtype=np.uint8)
    blurred, count = redact_frame(frame, [PrivacyRegion(10, 10, 30, 30, "FACE")])
    assert count == 1
    assert float(blurred[10:30, 10:30].std()) < float(frame[10:30, 10:30].std())
    assert strip_ambient_audio(b"raw", audio_consent_opted_in=False) is None
    report = evaluate_detector(SpectralRegionDetector(), synthetic_corpus(30, seed=11))
    assert report.meets(min_recall=0.98), report.as_dict()


def test_privacy_consent_and_erasure_contracts() -> None:
    """C47/C48: guardian gate for minors, erasure fan-out over pluggable targets."""
    from reliability_kit.privacy.consent import ConsentLedger
    from reliability_kit.privacy.erasure import execute_cascading_erasure

    ledger = ConsentLedger()
    with pytest.raises(PermissionError):
        ledger.record(
            consent_id="c1",
            subject_id="subject-1",
            notice_version="v1",
            purpose="reel_capture",
            is_minor=True,
        )
    record = ledger.record(
        consent_id="c2",
        subject_id="subject-1",
        notice_version="v1",
        purpose="reel_capture",
        audio_opted_in=True,
    )
    assert record.subject_ref_hash.startswith("sha256:")
    assert ledger.get("c2") is record

    class Store:
        def purge_by_subject_hash(self, subject_ref_hash: str) -> int:
            return 2

    receipt = execute_cascading_erasure(
        erasure_job_id="job-1",
        subject_id="subject-1",
        db_store=Store(),
        s3_store=Store(),
        cdn_cache=Store(),
        embedding_store=Store(),
    )
    assert receipt.purged_db_rows == 2 and receipt.purged_s3_objects == 2


def test_export_specs_and_polish_are_pure() -> None:
    """C40/C41: mechanics in the kit, product preset data supplied by the caller."""
    from reliability_kit.media.export_specs import PlatformExportSpec, ReelPreset, build_export_job
    from reliability_kit.media.polish import PolishConfig, apply_lut_grade

    frame = np.full((8, 8, 3), 100, dtype=np.uint8)
    assert apply_lut_grade(frame, "cinematic").shape == frame.shape
    preset = ReelPreset(
        preset_id="horizon_flip",
        display_name="Horizon flip",
        fov_start_deg=110.0,
        fov_end_deg=70.0,
        polish=PolishConfig(),
    )
    spec = PlatformExportSpec(
        platform_id="tiktok",
        width=1080,
        height=1920,
        fps=30,
        video_bitrate_mbps=8.0,
        colorspace="bt709",
        target_lufs=-14.0,
        true_peak_dbtp=-1.0,
        watermark_free_tier=True,
        safe_top_norm=0.14,
        safe_bottom_norm=0.80,
        max_duration_s=60,
    )
    job = build_export_job(
        preset=preset, spec=spec, source_bundle_sha256="a" * 64, watermark_entitled=False
    )
    assert job.apply_watermark is True
    assert any("loudnorm" in arg for arg in job.ffmpeg_args)


def test_bundle_uploader_is_a_storage_primitive() -> None:
    """C45: resumable upload with a store port and an offline queue."""
    from reliability_kit.storage.uploader import (
        BundleUploader,
        InMemoryS3MultipartStore,
        MultipartObjectStore,
    )

    # ``MultipartObjectStore`` is a structural Protocol (not runtime_checkable), so assert the
    # store exposes the surface the uploader calls instead of an isinstance check.
    store = InMemoryS3MultipartStore()
    for attribute in (
        "create_multipart_upload",
        "upload_part",
        "complete_multipart_upload",
    ):
        assert hasattr(store, attribute), attribute
    assert BundleUploader is not None
    assert MultipartObjectStore is not None


def test_env_reader_collects_every_problem_then_raises_once() -> None:
    """C51: one restart must surface every malformed variable."""
    from reliability_kit.settings import ConfigError, EnvReader

    reader = EnvReader({"PORT": "not-a-number", "DEBUG": "maybe", "FLAG": "yes"})
    assert reader.integer("PORT", 8080) == 8080
    assert reader.boolean("DEBUG", False) is False
    assert reader.boolean("FLAG", False) is True
    assert reader.integer("MISSING", 7) == 7
    with pytest.raises(ConfigError) as excinfo:
        reader.raise_if_invalid()
    assert "PORT must be an integer" in str(excinfo.value)
    assert "DEBUG must be a boolean" in str(excinfo.value)


# --- batch 2 extraction contracts ------------------------------------------------


def test_hash_chain_ledger_is_tamper_evident() -> None:
    """C49: identical payloads chain deterministically; editing history is detectable."""
    from reliability_kit.audit import GENESIS_HASH, HashChainLedger

    ledger = HashChainLedger(id_prefix="tr_", id_width=8)
    first = ledger.append({"b": 2, "a": 1})
    second = ledger.append({"a": 1, "b": 2})
    assert first.record_id == "tr_00000001"
    assert first.prev_hash == GENESIS_HASH
    assert second.record_id == "tr_00000002"
    assert second.prev_hash == first.entry_hash
    # key order must not matter: canonical encoding, not dict order
    assert first.payload_digest == second.payload_digest
    assert ledger.length == 2

    assert HashChainLedger.verify_chain([({"a": 1, "b": 2}, first), ({"b": 2, "a": 1}, second)])
    assert not HashChainLedger.verify_chain([({"a": 999}, first), ({"b": 2, "a": 1}, second)])


def test_signed_allowlist_registry_blocks_every_gate() -> None:
    """C24: signature gate first, then allowlist; every refusal is alerted *and* raised."""
    from reliability_kit.plugins import (
        SignedAllowlist,
        SignedAllowlistRegistry,
        UntrustedPluginError,
    )

    class Plugin:
        plugin_id = "orbit"
        plugin_version = "1.0.0"

        class params_model:
            @staticmethod
            def model_json_schema() -> dict[str, object]:
                return {"type": "object"}

    allowed = SignedAllowlist.from_names(["orbit"])
    assert allowed.allowed_skills == frozenset({"orbit"})
    alerts: list[str] = []
    registry: SignedAllowlistRegistry[type[Plugin]] = SignedAllowlistRegistry(
        allowed, on_security_alert=alerts.append
    )
    registry.register(Plugin)
    assert registry.list_ids() == ("orbit",)
    assert registry.get("orbit") is Plugin
    assert registry.export_json_schemas()["orbit"]["parameters_schema"] == {
        "type": "object",
        "additionalProperties": False,
    }

    class Rogue(Plugin):
        plugin_id = "rogue"

    with pytest.raises(UntrustedPluginError, match="unlisted"):
        registry.register(Rogue)
    assert alerts, "refusals must be reported to the security-alert sink"

    unsigned = SignedAllowlistRegistry(
        SignedAllowlist.from_names(["orbit"], signature_valid=False)
    )
    with pytest.raises(UntrustedPluginError, match="signature invalid"):
        unsigned.register(Plugin)


def test_frame_and_datum_conversions_round_trip() -> None:
    """C15: NED/ENU round trip, yaw convention, and datum chains."""
    from reliability_kit.geometry.frames import (
        AMSL_EGM96,
        REL_HOME,
        body_flu_to_frd,
        convert_altitude,
        enu_to_ned,
        ned_to_enu,
        velocity_to_ned,
        yaw_ned_to_enu_deg,
    )

    ned = (10.0, -4.0, 3.0)
    assert enu_to_ned(*ned_to_enu(*ned)) == ned
    assert yaw_ned_to_enu_deg(0.0) == 90.0
    assert body_flu_to_frd(1.0, 2.0, 3.0) == (1.0, -2.0, -3.0)
    assert velocity_to_ned(0.0, 5.0, 0.0, "WORLD_ENU") == (5.0, 0.0, 0.0)
    with pytest.raises(ValueError, match="Unsupported aircraft control frame"):
        velocity_to_ned(0.0, 0.0, 0.0, "CAMERA_OPTICAL")

    assert convert_altitude(100.0, REL_HOME, REL_HOME) == 100.0
    assert convert_altitude(0.0, REL_HOME, AMSL_EGM96, home_amsl_m=500.0, geoid_undulation_m=2.0) == 498.0
    with pytest.raises(ValueError, match="home_amsl_m is required"):
        convert_altitude(0.0, REL_HOME, AMSL_EGM96)


def test_signing_verifier_rejects_unsigned_and_tampered() -> None:
    """C86/C49: Ed25519 verification is a kit primitive with explicit failure semantics."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
        PublicFormat,
    )
    from reliability_kit.crypto.signing import (
        SignatureVerificationError,
        StaticKeyProvider,
        sign_payload,
        verify_payload_signature,
    )

    private_key = Ed25519PrivateKey.generate()
    raw_private = private_key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    keys = StaticKeyProvider(
        {
            "dev": Ed25519PrivateKey.from_private_bytes(raw_private).public_key()
        }
    )
    assert keys.get_public_key("dev").public_bytes(Encoding.Raw, PublicFormat.Raw)

    payload = b'{"version":"1.2.3"}'
    signature = sign_payload(payload, private_key)
    assert verify_payload_signature(payload, signature, "dev", keys, allow_unsigned=False) is True
    assert verify_payload_signature(payload, None, "dev", keys, allow_unsigned=True) is False
    with pytest.raises(SignatureVerificationError, match="Unsigned"):
        verify_payload_signature(payload, None, "dev", keys, allow_unsigned=False)
    with pytest.raises(SignatureVerificationError, match="verification failed"):
        verify_payload_signature(b"other", signature, "dev", keys, allow_unsigned=False)


def test_ota_updater_locks_in_flight_and_rolls_back() -> None:
    """C86: airborne lock precedes signature work; failed boot self-test rolls back."""
    from reliability_kit.ota import (
        OtaBlockedAirborneError,
        OtaBundle,
        OtaDowngradeError,
        OtaSlotState,
        SignedAbOtaUpdater,
        parse_semver,
    )

    verified: list[tuple[bytes, str | None, str]] = []

    def verifier(payload: bytes, signature: str | None, key_id: str) -> bool:
        verified.append((payload, signature, key_id))
        return True

    bundle = OtaBundle(
        version="1.4.0",
        rootfs_sha256="a" * 64,
        container_sha256="b" * 64,
        model_weights_sha256="c" * 64,
        signature_b64="c2ln",
        key_id="dev",
    )
    updater = SignedAbOtaUpdater(verifier)
    with pytest.raises(OtaBlockedAirborneError):
        updater.apply_update(bundle, is_armed=False, is_airborne=True, boot_self_test_passed=True)
    assert verified == [], "an airborne refusal must not even attempt verification"

    state = updater.apply_update(bundle, is_armed=False, is_airborne=False, boot_self_test_passed=False)
    assert isinstance(state, OtaSlotState)
    assert state.active_slot == "A"
    assert state.last_event == "ROLLBACK_TO_A_AFTER_FAILED_BOOT_SELF_TEST"

    promoted = updater.apply_update(bundle, is_armed=False, is_airborne=False, boot_self_test_passed=True)
    assert promoted.active_slot == "B"
    assert promoted.last_event == "PROMOTED_B_1.4.0"

    with pytest.raises(OtaDowngradeError):
        updater.apply_update(
            OtaBundle(
                version="0.9.0",
                rootfs_sha256="a" * 64,
                container_sha256="b" * 64,
                model_weights_sha256="c" * 64,
                signature_b64="c2ln",
                key_id="dev",
            ),
            is_armed=False,
            is_airborne=False,
            boot_self_test_passed=True,
        )
    assert parse_semver("2.0.1-rc1") == (2, 0, 1)


def test_action_peaks_and_minor_guard() -> None:
    """C33: velocity spikes produce cut points; hard turns need motion, not just rotation."""
    from reliability_kit.media.actions import ActionPeakDetector, KinematicSample

    detector = ActionPeakDetector()
    first = detector.process(
        KinematicSample(utc_ns=0, vx_mps=0.0, vy_mps=0.0, vz_mps=2.5, heading_deg=0.0)
    )
    assert [peak.event_type for peak in first] == ["JUMP"]

    second = detector.process(
        KinematicSample(utc_ns=1_000_000_000, vx_mps=0.2, vy_mps=0.0, vz_mps=0.0, heading_deg=180.0)
    )
    assert second == [], "a turn below the speed floor is not an action peak"

    # 180 deg of heading change in 0.5 s at 3 m/s: a real whip pan, not just rotation.
    third = detector.process(
        KinematicSample(
            utc_ns=1_500_000_000, vx_mps=3.0, vy_mps=0.0, vz_mps=0.0, heading_deg=0.0
        )
    )
    assert "HARD_TURN" in [peak.event_type for peak in third]


# --- batch 3 extraction contracts ------------------------------------------------


def test_conformance_harness_isolates_cases_and_reports_all_failures() -> None:
    """C18: a fresh target per case; one failure never hides the others."""
    from reliability_kit.conformance import ConformanceCase, ConformanceHarness

    built: list[object] = []

    class Target:
        def __init__(self) -> None:
            self.state = "new"
            built.append(self)

        def connect(self) -> None:
            self.state = "connected"

        def bang(self) -> None:
            raise RuntimeError("contract violated")

    harness = ConformanceHarness(
        [
            ConformanceCase("starts_disconnected", lambda t: (t.state == "new") or (_ for _ in ()).throw(AssertionError("leaked state"))),
            ConformanceCase("connect_works", lambda t: (t.connect(), None)[1] or None),
            ConformanceCase("bang_fails", lambda t: t.bang()),
            ConformanceCase("still_runs_after_failure", lambda t: (t.connect(), None)[1] or None),
        ]
    )
    report = harness.run(Target, target_name="demo")
    assert [result.name for result in report.results] == list(harness.case_names)
    assert report.all_passed is False
    assert [failure.name for failure in report.failures] == ["bang_fails"]
    assert "contract violated" in report.failures[0].detail
    assert len(built) == 4, "every case must get its own target"
    assert "1 conformance case" not in report.summary() or "3/4" in report.summary()

    clean = ConformanceHarness([ConformanceCase("connect_works", lambda t: t.connect())]).run(
        Target, target_name="clean"
    )
    assert clean.all_passed and clean.failures == ()


def test_vio_navigator_holds_degrades_and_backtracks() -> None:
    """C28: single failure holds, dual failure escalates after grace, breadcrumbs backtrack."""
    from reliability_kit.navigation.vio import (
        GpsDeniedNavigator,
        NavSensorHealth,
        VioNavConfig,
    )

    nav = GpsDeniedNavigator(VioNavConfig(max_speed_mps=4.0, dual_fail_grace_s=0.5))
    healthy = NavSensorHealth(gps_healthy=True, vio_confidence=0.9, optical_flow_quality=0.9, agl_valid=True, dt_s=0.1)
    decision = nav.step(local_pos=(0.0, 0.0, 5.0), utc_ns=1, health=healthy)
    assert decision.target_mode == "AUTO_FOLLOW" and decision.backtracking is False
    assert len(nav.breadcrumbs) == 1

    nav.step(local_pos=(3.0, 0.0, 5.0), utc_ns=2, health=healthy)
    assert len(nav.breadcrumbs) == 2, "breadcrumbs are spaced, not every tick"

    degraded = NavSensorHealth(gps_healthy=False, vio_confidence=0.9, optical_flow_quality=0.9, agl_valid=True, dt_s=0.1)
    hold = nav.step(local_pos=(6.0, 0.0, 5.0), utc_ns=3, health=degraded)
    assert hold.target_mode == "VIO_LOCAL_NAV"
    assert hold.backtracking is True and hold.reason == "VIO_BREADCRUMB_BACKTRACK"
    assert hold.vx_mps < 0.0, "backtracking returns toward the last healthy breadcrumb"

    blind = NavSensorHealth(gps_healthy=False, vio_confidence=0.1, optical_flow_quality=0.1, agl_valid=False, dt_s=0.3)
    grace = nav.step(local_pos=(6.0, 0.0, 5.0), utc_ns=4, health=blind)
    assert grace.reason == "VIO_DEGRADED_GRACE_HOLD"
    escalated = nav.step(local_pos=(6.0, 0.0, 5.0), utc_ns=5, health=blind)
    assert escalated.target_mode == "EMERGENCY_LAND" and escalated.vz_mps < 0.0


def test_scene_classifier_tightens_monotonically() -> None:
    """C29: smoothing never loosens policy; crowd/heritage force quiet + no overflight."""
    from reliability_kit.classification.scene_env import (
        SceneEnvironmentClassifier,
        SceneObservation,
        SceneTag,
        scene_tightening,
    )

    classifier = SceneEnvironmentClassifier()
    open_field = classifier.classify_frame(SceneObservation())
    assert open_field.primary_tag == SceneTag.OPEN_FIELD
    assert scene_tightening(open_field).speed_factor == 1.0

    crowd = classifier.classify_frame(SceneObservation(crowd_count=12))
    assert SceneTag.CROWD in crowd.tags
    tightening = scene_tightening(crowd)
    assert tightening.quiet_acoustic_profile is True
    assert tightening.forbid_crowd_overflight is True
    assert tightening.speed_factor < 1.0 and tightening.clearance_factor > 1.0

    # A degraded sensor falls back to UNKNOWN — on a *fresh* classifier, because smoothing
    # deliberately keeps the recent majority tag for a few frames.
    unknown = SceneEnvironmentClassifier().classify_frame(SceneObservation(sensor_healthy=False))
    assert unknown.primary_tag == SceneTag.UNKNOWN
    assert scene_tightening(unknown).speed_factor == 0.4

    fresh = SceneEnvironmentClassifier()
    low_vis = fresh.classify_frame(SceneObservation(visibility_m=10.0, wall_proximity_m=3.0))
    assert SceneTag.LOW_VIS in low_vis.tags and SceneTag.NARROW_ALLEY in low_vis.tags

    # Smoothing must never erase a conservative tag: CROWD stays in the tag set even when the
    # smoothed primary reverts to an earlier tag.
    smoothing = SceneEnvironmentClassifier(smoothing_window=3)
    smoothing.classify_frame(SceneObservation())
    smoothing.classify_frame(SceneObservation())
    crowd_after_calm = smoothing.classify_frame(SceneObservation(crowd_count=9))
    assert SceneTag.CROWD in crowd_after_calm.tags


def test_tracker_wraps_the_seam_and_gates_by_class() -> None:
    """C30: association crosses +/-180 without a phantom jump; classes never cross-match."""
    from reliability_kit.tracking.tracker360 import (
        Detection360,
        WrapSafeByteTracker360,
        angular_diff_deg,
        pad_equirect_seam,
    )

    assert angular_diff_deg(-179.0, 179.0) == 2.0
    tracker = WrapSafeByteTracker360(match_gate_deg=22.0)
    frame_w, frame_h = 360, 180

    def det(x1: float, cls: str = "person") -> Detection360:
        return Detection360(
            subject_class=cls, x1=x1, y1=60.0, x2=x1 + 10.0, y2=120.0, confidence=0.9
        )

    # x=1 px maps to yaw -179; x=359 px maps to yaw +179 -> same subject across the seam.
    first = tracker.update([det(1.0)], frame_width=frame_w, frame_height=frame_h)
    second = tracker.update([det(359.0)], frame_width=frame_w, frame_height=frame_h)
    assert [t.track_id for t in first] == [1]
    assert [t.track_id for t in second] == [1], "the seam must not spawn a second track"

    third = tracker.update([det(180.0, cls="vehicle")], frame_width=frame_w, frame_height=frame_h)
    assert sorted(t.track_id for t in third) == [1, 2], "a different class gets its own track"

    padded = pad_equirect_seam(np.zeros((10, 100, 3), dtype=np.uint8), pad_px=5)
    assert padded.shape[1] == 110


def test_ephemeral_reid_purges_and_refuses_to_guess() -> None:
    """C31: kinematic gate first, ambiguity instead of a wrong lock, purge is terminal."""
    from reliability_kit.tracking.reid import (
        EphemeralReIdManager,
        ReIdCandidate,
    )

    manager = EphemeralReIdManager("session-1")
    manager.enroll((1.0, 0.0, 0.0), yaw_deg=10.0)
    assert manager.has_stored_embedding

    locked = manager.resolve(
        [ReIdCandidate(1, 12.0, (0.99, 0.0, 0.0))], now_s=1.0
    )
    assert locked.status == "LOCKED" and locked.selected_track_id == 1

    held = manager.resolve([ReIdCandidate(2, 12.0, (0.0, 1.0, 0.0))], now_s=2.0)
    assert held.status == "HOLD_SEARCH" and held.selected_track_id is None

    ambiguous = manager.resolve(
        [ReIdCandidate(3, 12.0, (0.99, 0.0, 0.0)), ReIdCandidate(4, 12.0, (0.98, 0.0, 0.0))],
        now_s=3.0,
    )
    assert ambiguous.status == "AMBIGUOUS_PROMPT_PILOT"
    assert ambiguous.selected_track_id is None, "an ambiguous crowd crossing must not lock"

    manager.purge()
    assert manager.has_stored_embedding is False
    assert manager.resolve([ReIdCandidate(1, 12.0, (1.0, 0.0, 0.0))], now_s=4.0).status == "PURGED"
    with pytest.raises(RuntimeError, match="purged"):
        manager.enroll((1.0, 0.0, 0.0), yaw_deg=0.0)


def test_conformance_harness_guards_and_sync_path() -> None:
    """C18: empty/duplicate case lists are rejected; the sync path refuses async cases."""
    from reliability_kit.conformance import ConformanceCase, ConformanceHarness

    with pytest.raises(ValueError, match="at least one case"):
        ConformanceHarness([])
    with pytest.raises(ValueError, match="Duplicate"):
        ConformanceHarness(
            [ConformanceCase("dup", lambda _t: None), ConformanceCase("dup", lambda _t: None)]
        )

    async def _async_check(_target: object) -> None:
        return None

    report = ConformanceHarness([ConformanceCase("async", _async_check)]).run(object)
    assert report.all_passed is False
    assert "run_async" in report.failures[0].detail
    assert "FAIL async" in report.summary()


def test_ephemeral_reid_kinematic_gate_and_scene_tightening_defaults() -> None:
    """C31/C29: the kinematic gate rejects fast heading changes before similarity work."""
    from reliability_kit.classification.scene_env import SceneTightening
    from reliability_kit.tracking.reid import EphemeralReIdManager, ReIdCandidate

    manager = EphemeralReIdManager("s2", kinematic_gate_deg=20.0)
    manager.enroll((1.0, 0.0), yaw_deg=0.0)
    gated = manager.resolve([ReIdCandidate(9, 120.0, (1.0, 0.0))], now_s=1.0)
    assert gated.status == "HOLD_SEARCH", "a 120 deg jump must be gated before scoring"

    default = SceneTightening()
    assert default.speed_factor == 1.0 and default.clearance_factor == 1.0
    assert default.altitude_factor is None and default.forbid_crowd_overflight is False


# --- batch 4 extraction contracts ------------------------------------------------


def test_latches_debounce_then_hold_through_hysteresis() -> None:
    """C07: breach must persist to latch, then persist clear to unlatch; noise cannot add up."""
    from reliability_kit.safety.hysteresis import RuleLatchBank

    bank = RuleLatchBank(debounce_ms=100.0, hysteresis_clear_ms=200.0)
    ms = 1_000_000

    assert bank.update("BATTERY", False, 0) is False
    assert bank.update("BATTERY", True, 10 * ms) is False, "one sample must not latch"
    assert bank.update("BATTERY", False, 60 * ms) is False, "a clear sample resets the window"
    assert bank.update("BATTERY", True, 100 * ms) is False
    assert bank.update("BATTERY", True, 200 * ms) is True, "100 ms of breach latches"
    assert bank.update("BATTERY", False, 300 * ms) is True, "hysteresis holds the alert"
    assert bank.update("BATTERY", False, 500 * ms) is False, "200 ms of clear unlatches"

    # Intermittent breaches spread across separate bursts never accumulate into a latch.
    noisy = RuleLatchBank(debounce_ms=100.0, hysteresis_clear_ms=50.0)
    for index in range(5):
        base = index * 1000 * ms
        assert noisy.update("GPS", True, base) is False
        assert noisy.update("GPS", False, base + 90 * ms) is False
    assert noisy.active_codes() == ()

    # Immediate rules latch on the first breaching sample.
    assert bank.update("GEOFENCE", True, 900 * ms, immediate=True) is True
    assert "GEOFENCE" in bank.active_codes()


def test_replanner_fuses_thin_wires_and_brakes_at_hard_stop() -> None:
    """C27: short-range hits inflate, and a hard-stop breach brakes instead of planning."""
    from reliability_kit.planning.replanner import (
        DynamicObstacle,
        HybridVfhVoReplanner,
        Point3D,
        ReplannerParams,
        fuse_sensor_layers,
    )

    params = ReplannerParams(
        min_clearance_m=2.0,
        hard_stop_clearance_m=1.0,
        max_speed_mps=5.0,
        sector_count_az=24,
        sector_count_el=3,
    )
    fused = fuse_sensor_layers(
        drone_pos=(0.0, 0.0, 0.0),
        lidar_points=[Point3D(10.0, 0.0, 0.0)],
        short_range_hits=[Point3D(3.0, 0.0, 0.0, source="MMWAVE", radius_m=0.05)],
        cfg=params,
    )
    assert fused.thin_wire_detected is True, "a mmWave hit inside range means thin wire"
    assert any(point.radius_m == params.thin_wire_inflation_m for point in fused.points)

    planner = HybridVfhVoReplanner(params)
    brake = planner.plan(
        drone_pos=(0.0, 0.0, 0.0),
        goal_pos=(20.0, 0.0, 0.0),
        desired_vel=(2.0, 0.0, 0.0),
        lidar_points=[Point3D(1.2, 0.0, 0.0, radius_m=0.3)],
    )
    assert brake.source == "OBSTACLE_BRAKE" and brake.brake_triggered is True
    assert brake.reason == "HARD_STOP_CLEARANCE_BREACHED"

    clear = planner.plan(
        drone_pos=(0.0, 0.0, 0.0),
        goal_pos=(20.0, 0.0, 0.0),
        desired_vel=(2.0, 0.0, 0.0),
        lidar_points=[],
    )
    assert clear.source == "AUTO_FOLLOW" and clear.reason == "CLEAR_CORRIDOR"

    # A dynamic obstacle on a collision course makes the direct corridor unsafe.
    avoided = planner.plan(
        drone_pos=(0.0, 0.0, 0.0),
        goal_pos=(20.0, 0.0, 0.0),
        desired_vel=(2.0, 0.0, 0.0),
        lidar_points=[],
        dynamic_obstacles=[
            DynamicObstacle("o1", 6.0, 0.0, 0.0, vx=-2.0, vy=0.0, vz=0.0, radius_m=0.6)
        ],
    )
    assert avoided.reason != "CLEAR_CORRIDOR"


def test_ring_buffer_and_command_channel_contracts(tmp_path) -> None:
    """C06: drop-oldest without blocking, and a UDS channel that round-trips JSON."""
    from reliability_kit.ipc import CompanionWatchdog, RingBuffer, UdsCommandChannel

    ring: RingBuffer[int] = RingBuffer(2)
    ring.push(1)
    ring.push(2)
    ring.push(3)
    assert ring.dropped_count == 1
    assert ring.drain_all() == [2, 3]
    assert ring.drain_all() == []

    assert tmp_path.exists()
    server, client, tmpdir = UdsCommandChannel.create_pair()
    try:
        client.send({"cmd": "ping"})
        received: dict[str, object] | None = None
        for _attempt in range(50):
            received = server.recv_nowait()
            if received is not None:
                break
        assert received == {"cmd": "ping"}, "the UDS channel must round-trip JSON payloads"
        assert server.path == tmpdir / "arbiter.sock"
    finally:
        client.close()
        server.close()

    watchdog = CompanionWatchdog(timeout_ms=50)
    watchdog.beat(now_monotonic_ns=0)
    assert watchdog.is_expired(now_monotonic_ns=1_000_000) is False
    assert watchdog.is_expired(now_monotonic_ns=200_000_000) is True


def test_link_emulator_is_seeded_and_reproducible() -> None:
    """C83: the same seed replays the same blackout pattern, and clear profiles never drop."""
    from reliability_kit.chaos.netem import LinkEmulator, LinkFaultProfile, tc_netem_command

    bursty = LinkFaultProfile(
        name="rf-blackout", p_enter_blackout=0.2, p_exit_blackout=0.4, packet_loss_prob=0.1
    )
    first = [LinkEmulator(bursty, seed=7).transmit() for _ in range(1)]
    assert len(first) == 1

    def run(seed: int) -> list[bool]:
        emulator = LinkEmulator(bursty, seed=seed)
        return [emulator.transmit().delivered for _ in range(50)]

    assert run(11) == run(11), "a chaos scenario must be replayable"
    assert run(11) != run(12), "different seeds must explore different loss patterns"

    clean = LinkEmulator(LinkFaultProfile(name="clean"), seed=1)
    deliveries = [clean.transmit() for _ in range(20)]
    assert all(delivery.delivered for delivery in deliveries)
    assert clean.loss_ratio == 0.0
    assert deliveries[0].delay_ms >= 0.5

    command = tc_netem_command(bursty, iface="wlan0")
    assert command[:5] == ["tc", "qdisc", "replace", "dev", "wlan0"]
    assert "netem" in command


# --- batch 5: command arbitration (C05) ------------------------------------------


def test_command_freshness_rejects_future_stale_and_wrong_frame() -> None:
    """C05: three independent reasons to drop a command, all of them fatal to admissibility."""
    from reliability_kit.arbitration.priority import is_fresh

    assert is_fresh(now_monotonic_ns=1_000_000_000, command_monotonic_ns=999_900_000, ttl_ms=250, same_frame=True)
    # 1 s old against a 250 ms TTL: stale.
    assert not is_fresh(now_monotonic_ns=1_000_000_000, command_monotonic_ns=0, ttl_ms=250, same_frame=True)
    assert not is_fresh(now_monotonic_ns=1_000_000_000, command_monotonic_ns=1_000_000_001, ttl_ms=250, same_frame=True)
    assert not is_fresh(now_monotonic_ns=1_000_000_000, command_monotonic_ns=1_000_000_000, ttl_ms=250, same_frame=False)
    # Exactly at the TTL boundary is still admissible (<=), matching the historical behaviour.
    assert is_fresh(now_monotonic_ns=250_000_000, command_monotonic_ns=0, ttl_ms=250, same_frame=True)


def test_priority_selection_is_a_total_order_over_every_permutation() -> None:
    """C05: the winner never depends on input order, even for commands that tie at a tier."""
    import itertools

    from reliability_kit.arbitration.priority import select_highest_priority

    tier = {"FAILSAFE": 1, "BRAKE": 2, "MANUAL": 3, "SKILL": 4, "CHOREO": 4, "FOLLOW": 5}

    class Cmd:
        def __init__(self, source: str, priority: int, seq: int) -> None:
            self.source, self.priority, self.seq = source, priority, seq

    def pick(commands: list[Cmd]) -> Cmd | None:
        return select_highest_priority(
            commands,
            tier_of=lambda c: tier[c.source],
            priority_of=lambda c: c.priority,
            seq_of=lambda c: c.seq,
            tie_break_of=lambda c: c.source,
        )

    commands = [Cmd("FOLLOW", 5, 1), Cmd("MANUAL", 3, 1), Cmd("BRAKE", 2, 1), Cmd("FAILSAFE", 1, 1)]
    winners = {pick(list(p)).source for p in itertools.permutations(commands)}  # type: ignore[union-attr]
    assert winners == {"FAILSAFE"}, "lowest tier always wins, regardless of order"

    # Same tier, same priority, same seq: the source tie-break decides, deterministically.
    tied = [Cmd("SKILL", 4, 1), Cmd("CHOREO", 4, 1)]
    tied_winners = {pick(list(p)).source for p in itertools.permutations(tied)}  # type: ignore[union-attr]
    assert tied_winners == {"CHOREO"}, "a tie must not depend on input order"

    # Within a tier, the smaller priority value wins; then the newer sequence number.
    assert pick([Cmd("CHOREO", 5, 9), Cmd("CHOREO", 2, 1)]).priority == 2  # type: ignore[union-attr]
    assert pick([Cmd("CHOREO", 2, 1), Cmd("CHOREO", 2, 7)]).seq == 7  # type: ignore[union-attr]
    assert pick([]) is None


def test_dual_confirmation_requires_two_distinct_tokens() -> None:
    """C05: one operator cannot cut the motors; identical tokens count as one person."""
    from reliability_kit.arbitration.priority import dual_confirmation, tier_precedence

    assert dual_confirmation("a", "b") is True
    assert dual_confirmation("a", "a") is False
    assert dual_confirmation("a", None) is False
    assert dual_confirmation(None, None) is False
    assert dual_confirmation("", "b") is False

    tiers = {"RC": 0, "FAILSAFE": 1, "BRAKE": 2, "MANUAL": 3, "AGENT": 4, "FOLLOW": 5}
    assert tier_precedence(sources=list(tiers), tier_of=lambda s: tiers[s])[0] == "RC"
