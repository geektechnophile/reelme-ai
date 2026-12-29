"""Copyright-safe Beat-Sync Director: LICENSED_CATALOG & BYO_CUE_HANDOFF (S13-T1)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field

from drone_contracts.enums import AudioSourceType


class LicenseRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    license_id: str = Field(min_length=1)
    title: str
    territory: str = "GLOBAL"
    expires_utc: datetime
    attribution: str = ""
    commercial_cleared: bool = True


class CutSegment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    index: int = Field(ge=0)
    start_s: float = Field(ge=0.0)
    end_s: float = Field(gt=0.0)
    beat_anchor_s: float = Field(ge=0.0)
    reel_hint: str = "hero_follow"
    transition: str = "match_cut"


class CutPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    audio_source_type: AudioSourceType
    bpm: float = Field(gt=0.0)
    license_id: str | None = None
    attribution: str | None = None
    cue_handoff_note: str | None = None
    segments: list[CutSegment] = Field(min_length=1)
    cut_plan_hash: str


@dataclass(frozen=True, slots=True)
class BeatCue:
    time_s: float
    is_drop: bool = False


class LicensedAudioCatalog:
    """Tenant-entitled royalty-free audio catalog enforcing territory & expiry."""

    def __init__(self, records: list[LicenseRecord]) -> None:
        self._by_id = {r.license_id: r for r in records}

    def validate_license(
        self,
        license_id: str,
        *,
        territory: str = "IN",
        now_utc: datetime | None = None,
        commercial_export: bool = False,
    ) -> LicenseRecord:
        rec = self._by_id.get(license_id)
        if rec is None:
            raise PermissionError(f"Unlicensed audio track '{license_id}' blocked from export")
        check = now_utc or datetime.now(tz=UTC)
        if check >= rec.expires_utc:
            raise PermissionError(f"Audio license '{license_id}' expired at {rec.expires_utc.isoformat()}")
        if rec.territory != "GLOBAL" and rec.territory != territory:
            raise PermissionError(f"Audio license '{license_id}' not cleared for territory {territory}")
        if commercial_export and not rec.commercial_cleared:
            raise PermissionError(f"Audio license '{license_id}' is not cleared for commercial export")
        return rec


def generate_byo_beat_grid(
    *,
    bpm: float,
    duration_s: float,
    beats_per_bar: int = 4,
) -> list[BeatCue]:
    """Generate silent beat-grid cues so creators attach trending tracks natively inside social apps."""
    if bpm <= 0.0 or duration_s <= 0.0:
        raise ValueError("bpm and duration_s must be positive")
    period = 60.0 / bpm
    cues: list[BeatCue] = []
    idx = 0
    t = 0.0
    while t < duration_s:
        cues.append(BeatCue(time_s=round(t, 4), is_drop=(idx % (beats_per_bar * 4) == 0 and idx > 0)))
        idx += 1
        t = idx * period
    return cues


def detect_energy_onsets(
    samples: NDArray[np.float32],
    *,
    sample_rate_hz: int = 22050,
    hop_samples: int = 512,
    threshold_sigma: float = 1.6,
) -> list[BeatCue]:
    """Pure-NumPy RMS onset peak detector (compatible fallback when librosa is unavailable)."""
    if samples.size < hop_samples * 2:
        return []
    frames = samples[: (samples.size // hop_samples) * hop_samples].reshape(-1, hop_samples)
    energy = np.sqrt(np.mean(frames * frames, axis=1))
    flux = np.maximum(0.0, np.diff(energy, prepend=energy[0]))
    thresh = float(np.mean(flux) + threshold_sigma * np.std(flux))
    cues: list[BeatCue] = []
    for i in range(1, flux.size - 1):
        if flux[i] >= thresh and flux[i] >= flux[i - 1] and flux[i] >= flux[i + 1]:
            cues.append(BeatCue(time_s=round(i * hop_samples / sample_rate_hz, 4), is_drop=bool(flux[i] > thresh * 1.4)))
    return cues


def build_cut_plan(
    *,
    audio_source_type: AudioSourceType,
    bpm: float,
    total_duration_s: float,
    beat_cues: list[BeatCue],
    reel_hints: list[tuple[float, str]] | None = None,
    license_record: LicenseRecord | None = None,
    commercial_export: bool = False,
) -> CutPlan:
    """Emit strictly validated non-overlapping CutPlan aligned within ±50 ms of beat anchors."""
    if commercial_export and audio_source_type == AudioSourceType.LICENSED_CATALOG and (
        license_record is None or not license_record.commercial_cleared
    ):
        raise PermissionError("Commercial export requires a valid cleared LICENSED_CATALOG record")

    ordered_cues = sorted(beat_cues, key=lambda c: c.time_s) or generate_byo_beat_grid(
        bpm=bpm, duration_s=total_duration_s
    )
    boundaries: list[float] = [0.0]
    for cue in ordered_cues:
        if 0.8 <= cue.time_s <= total_duration_s - 0.8 and (cue.time_s - boundaries[-1]) >= 1.2:
            boundaries.append(round(cue.time_s, 4))
    if total_duration_s - boundaries[-1] >= 0.2:
        boundaries.append(round(total_duration_s, 4))

    hints = sorted(reel_hints or [], key=lambda h: h[0])
    segments: list[CutSegment] = []
    for idx in range(len(boundaries) - 1):
        start_s = boundaries[idx]
        end_s = boundaries[idx + 1]
        hint = "hero_follow"
        for ht, hlabel in hints:
            if start_s <= ht <= end_s:
                hint = hlabel
                break
        segments.append(
            CutSegment(
                index=idx,
                start_s=start_s,
                end_s=end_s,
                beat_anchor_s=start_s,
                reel_hint=hint,
                transition="speed_zoom" if idx % 2 == 1 else "match_cut",
            )
        )

    payload_for_hash = json.dumps(
        {
            "audio_source_type": audio_source_type.value,
            "bpm": bpm,
            "license_id": license_record.license_id if license_record else None,
            "segments": [s.model_dump() for s in segments],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = f"sha256:{hashlib.sha256(payload_for_hash.encode('utf-8')).hexdigest()}"
    return CutPlan(
        audio_source_type=audio_source_type,
        bpm=bpm,
        license_id=license_record.license_id if license_record else None,
        attribution=license_record.attribution if license_record else None,
        cue_handoff_note=(
            "Attach your trending track natively in Instagram/YouTube/TikTok aligned to beat cues."
            if audio_source_type == AudioSourceType.BYO_CUE_HANDOFF
            else None
        ),
        segments=segments,
        cut_plan_hash=digest,
    )
