"""5-stage YAML-toggleable post-production polish engine (S13-T4, BR-30)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field

LutName = Literal["none", "cinematic", "golden_hour", "crisp_sport", "night_boost"]
TransitionName = Literal["none", "whip_pan", "match_cut", "speed_zoom", "mask_wipe"]


class PolishConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    lut_enabled: bool = True
    lut_name: LutName = "cinematic"
    speed_ramp_enabled: bool = True
    slow_mo_factor: float = Field(default=0.5, gt=0.1, le=1.0)
    transition_enabled: bool = True
    transition_type: TransitionName = "whip_pan"
    captions_enabled: bool = True
    hook_title: str | None = None
    cover_picker_enabled: bool = True


_LUT_GAINS: dict[LutName, tuple[float, float, float, float]] = {
    "none": (1.0, 1.0, 1.0, 0.0),
    "cinematic": (1.06, 1.0, 0.94, -4.0),
    "golden_hour": (1.14, 1.04, 0.86, 4.0),
    "crisp_sport": (1.05, 1.06, 1.08, 2.0),
    "night_boost": (1.18, 1.18, 1.24, 14.0),
}


def apply_lut_grade(frame: NDArray[np.uint8], lut: LutName) -> NDArray[np.uint8]:
    """Apply lightweight RGB color-grading curve mirroring .cube preset profiles."""
    if lut == "none":
        return frame
    r, g, b, bias = _LUT_GAINS[lut]
    out = frame.astype(np.float32) * np.array([r, g, b], dtype=np.float32) + bias
    clipped: NDArray[np.uint8] = np.clip(out, 0.0, 255.0).astype(np.uint8)
    return clipped


def build_speed_ramp_schedule(
    action_timestamps_s: list[float],
    *,
    slow_mo_factor: float = 0.5,
    window_s: float = 0.8,
) -> list[tuple[float, float, float]]:
    """Return (start_s, end_s, playback_speed) slow-motion windows centered on ActionEvents."""
    return [
        (max(0.0, t - window_s * 0.5), t + window_s * 0.5, slow_mo_factor)
        for t in sorted(action_timestamps_s)
    ]


def apply_transition_effect(
    frame_a: NDArray[np.uint8],
    frame_b: NDArray[np.uint8],
    *,
    transition: TransitionName,
    progress: float,
) -> NDArray[np.uint8]:
    p = max(0.0, min(1.0, progress))
    if transition == "none" or transition == "match_cut":
        return frame_b if p >= 0.5 else frame_a
    if transition == "mask_wipe":
        split_x = int(frame_a.shape[1] * p)
        out = frame_a.copy()
        out[:, :split_x] = frame_b[:, :split_x]
        return out
    # whip_pan / speed_zoom cross-blend
    blended = (1.0 - p) * frame_a.astype(np.float32) + p * frame_b.astype(np.float32)
    return np.clip(blended, 0.0, 255.0).astype(np.uint8)


@dataclass(frozen=True, slots=True)
class CaptionPlacement:
    text: str
    y_norm: float
    safe_zone_compliant: bool


def place_safe_zone_caption(
    text: str,
    *,
    safe_top_norm: float,
    safe_bottom_norm: float,
) -> CaptionPlacement:
    """Clamp hook title/caption Y coordinate strictly inside platform safe-zone bounds."""
    desired_y = 0.72
    clamped_y = max(safe_top_norm + 0.05, min(safe_bottom_norm - 0.05, desired_y))
    ok = safe_top_norm <= clamped_y <= safe_bottom_norm
    return CaptionPlacement(text=text, y_norm=clamped_y, safe_zone_compliant=ok)


@dataclass(frozen=True, slots=True)
class CoverScore:
    frame_index: int
    score: float
    sharpness: float
    action_bonus: float


def pick_best_cover_frame(
    frames: list[NDArray[np.uint8]],
    *,
    action_indices: set[int] | None = None,
) -> CoverScore:
    """Rank candidate frames by Laplacian sharpness + ActionEvent peak bonus."""
    if not frames:
        raise ValueError("Cannot pick cover frame from empty sequence")
    actions = action_indices or set()
    best: CoverScore | None = None
    for idx, f in enumerate(frames):
        gray = f.mean(axis=2).astype(np.float32)
        gx = np.diff(gray, axis=1)
        gy = np.diff(gray, axis=0)
        sharpness = float(np.var(gx) + np.var(gy))
        bonus = 100.0 if idx in actions else 0.0
        total = sharpness + bonus
        cand = CoverScore(frame_index=idx, score=total, sharpness=sharpness, action_bonus=bonus)
        if best is None or cand.score > best.score:
            best = cand
    assert best is not None
    return best
