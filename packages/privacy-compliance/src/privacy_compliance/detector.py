"""Compatibility shim → :mod:`reliability_kit.media.detector` (component C46)."""

from reliability_kit.media.detector import (
    SKIN_TONES,
    DetectionResult,
    DetectorReport,
    LabelledFrame,
    RegionDetector,
    RegionKind,
    SpectralRegionDetector,
    evaluate_detector,
    synthetic_corpus,
)

__all__ = [
    "SKIN_TONES",
    "DetectionResult",
    "DetectorReport",
    "LabelledFrame",
    "RegionDetector",
    "RegionKind",
    "SpectralRegionDetector",
    "evaluate_detector",
    "synthetic_corpus",
]
