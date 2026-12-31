"""Compatibility shim → :mod:`reliability_kit.media.polish` (component C41)."""

from reliability_kit.media.polish import (
    CaptionPlacement,
    CoverScore,
    LutName,
    PolishConfig,
    TransitionName,
    apply_lut_grade,
    apply_transition_effect,
    build_speed_ramp_schedule,
    pick_best_cover_frame,
    place_safe_zone_caption,
)

__all__ = [
    "CaptionPlacement",
    "CoverScore",
    "LutName",
    "PolishConfig",
    "TransitionName",
    "apply_lut_grade",
    "apply_transition_effect",
    "build_speed_ramp_schedule",
    "pick_best_cover_frame",
    "place_safe_zone_caption",
]
