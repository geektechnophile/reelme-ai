"""Unit tests for media-beat-director (S13-T1) & privacy-compliance (S13-T2)."""

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from drone_contracts.enums import AudioSourceType
from media_beat_director import (
    LicensedAudioCatalog,
    LicenseRecord,
    build_cut_plan,
    detect_energy_onsets,
    generate_byo_beat_grid,
)
from privacy_compliance import (
    ConsentLedger,
    PrivacyRegion,
    execute_cascading_erasure,
    redact_frame,
    strip_ambient_audio,
)


def test_beat_director_licensed_byo_and_unlicensed_block() -> None:
    now = datetime.now(tz=UTC)
    good = LicenseRecord(
        license_id="lic_in_001",
        title="Skyline Pulse",
        territory="IN",
        expires_utc=now + timedelta(days=30),
        attribution="ReelMe Library",
        commercial_cleared=True,
    )
    expired = LicenseRecord(
        license_id="lic_old",
        title="Old Track",
        territory="GLOBAL",
        expires_utc=now - timedelta(days=1),
    )
    non_comm = LicenseRecord(
        license_id="lic_nc",
        title="NC Track",
        territory="GLOBAL",
        expires_utc=now + timedelta(days=30),
        commercial_cleared=False,
    )
    catalog = LicensedAudioCatalog([good, expired, non_comm])
    assert catalog.validate_license("lic_in_001", territory="IN", commercial_export=True).license_id == "lic_in_001"
    with pytest.raises(PermissionError):
        catalog.validate_license("unknown")
    with pytest.raises(PermissionError):
        catalog.validate_license("lic_old")
    with pytest.raises(PermissionError):
        catalog.validate_license("lic_in_001", territory="US")
    with pytest.raises(PermissionError):
        catalog.validate_license("lic_nc", commercial_export=True)

    # Energy onset detector on synthetic drum-spike audio
    sr = 8000
    sig = np.zeros(sr * 3, dtype=np.float32)
    sig[4000:4200] = 0.9
    sig[12000:12200] = 0.9
    onsets = detect_energy_onsets(sig, sample_rate_hz=sr, hop_samples=256)
    assert len(onsets) >= 1

    # BYO cue handoff + non-overlapping segments
    grid = generate_byo_beat_grid(bpm=120.0, duration_s=12.0)
    plan = build_cut_plan(
        audio_source_type=AudioSourceType.BYO_CUE_HANDOFF,
        bpm=120.0,
        total_duration_s=12.0,
        beat_cues=grid,
        reel_hints=[(2.5, "slow_mo_ramp")],
    )
    assert plan.cue_handoff_note is not None
    assert plan.segments[0].start_s == 0.0
    assert plan.segments[-1].end_s == 12.0
    for a, b in zip(plan.segments, plan.segments[1:], strict=False):
        assert a.end_s == b.start_s

    with pytest.raises(PermissionError):
        build_cut_plan(
            audio_source_type=AudioSourceType.LICENSED_CATALOG,
            bpm=120.0,
            total_duration_s=10.0,
            beat_cues=grid,
            license_record=None,
            commercial_export=True,
        )


class _MockStore:
    def __init__(self, count: int) -> None:
        self._count = count

    def purge_by_subject_hash(self, subject_ref_hash: str) -> int:
        assert subject_ref_hash.startswith("sha256:")
        return self._count


def test_dpdp_blur_no_capture_audio_strip_consent_and_erasure() -> None:
    rng = np.random.default_rng(7)
    frame = rng.integers(0, 255, size=(120, 160, 3), dtype=np.uint8)
    regions = [
        PrivacyRegion(10, 10, 34, 34, "FACE", is_consented_subject=True),
        PrivacyRegion(50, 10, 74, 34, "FACE", is_consented_subject=False),
        PrivacyRegion(90, 50, 130, 70, "LICENSE_PLATE"),
        PrivacyRegion(10, 80, 40, 110, "NO_CAPTURE_ZONE"),
    ]
    out, count = redact_frame(frame, regions, blur_block_px=8, pad_px=0)
    assert count == 3  # consented face preserved!
    assert np.array_equal(out[10:34, 10:34], frame[10:34, 10:34])
    assert not np.array_equal(out[10:34, 50:74], frame[10:34, 50:74])
    assert not np.array_equal(out[50:70, 90:130], frame[50:70, 90:130])
    assert int(out[80:110, 10:40].sum()) == 0

    assert strip_ambient_audio(b"speech", audio_consent_opted_in=False) is None
    assert strip_ambient_audio(b"speech", audio_consent_opted_in=True) == b"speech"

    ledger = ConsentLedger()
    with pytest.raises(PermissionError):
        ledger.record(
            consent_id="c_minor_bad",
            subject_id="kid_1",
            notice_version="v2.1",
            purpose="reel_capture",
            is_minor=True,
            guardian_consent_verified=False,
        )
    rec = ledger.record(
        consent_id="c_minor_ok",
        subject_id="kid_1",
        notice_version="v2.1",
        purpose="reel_capture",
        is_minor=True,
        guardian_consent_verified=True,
    )
    assert ledger.get("c_minor_ok") == rec
    assert "kid_1" not in rec.subject_ref_hash

    receipt = execute_cascading_erasure(
        erasure_job_id="erase_1",
        subject_id="kid_1",
        db_store=_MockStore(3),
        s3_store=_MockStore(12),
        cdn_cache=_MockStore(4),
        embedding_store=_MockStore(1),
    )
    assert receipt.purged_s3_objects == 12 and receipt.purged_embeddings == 1
    assert "kid_1" not in receipt.subject_ref_hash
