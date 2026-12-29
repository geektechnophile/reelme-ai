"""Scene, weather & acoustic hazard classifier emitting Layer 3 tighten-only patches (S9-T2)."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from drone_contracts.telemetry import SafetyProfile
from dynamic_config_loader.models import AcousticOverride, SafetyProfilePatch


class SceneTag(StrEnum):
    OPEN_FIELD = "OPEN_FIELD"
    NARROW_ALLEY = "NARROW_ALLEY"
    FOREST_CANOPY = "FOREST_CANOPY"
    WATER = "WATER"
    CROWD = "CROWD"
    LOW_VIS = "LOW_VIS"
    HERITAGE_QUIET = "HERITAGE_QUIET"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class SceneObservation:
    """Compact feature summary produced outside the 50 Hz real-time control loop."""

    visibility_m: float = 500.0
    wall_proximity_m: float = 50.0
    canopy_density: float = 0.0
    water_fraction: float = 0.0
    crowd_count: int = 0
    heritage_zone: bool = False
    sensor_healthy: bool = True
    confidence_hint: float = 0.92


@dataclass(frozen=True, slots=True)
class SceneClassification:
    primary_tag: SceneTag
    tags: tuple[SceneTag, ...]
    confidence: float
    inference_ms: float
    quiet_profile_required: bool


class SceneModelAdapter(Protocol):
    def classify(self, obs: SceneObservation) -> tuple[SceneTag, tuple[SceneTag, ...], float]: ...


class DeterministicRuleSceneAdapter:
    """Fast CPU/edge-compatible classifier mapping observations to SceneTags."""

    def classify(self, obs: SceneObservation) -> tuple[SceneTag, tuple[SceneTag, ...], float]:
        if not obs.sensor_healthy or obs.confidence_hint < 0.4:
            return (SceneTag.UNKNOWN, (SceneTag.UNKNOWN,), obs.confidence_hint)
        tags: list[SceneTag] = []
        if obs.heritage_zone:
            tags.append(SceneTag.HERITAGE_QUIET)
        if obs.crowd_count >= 5:
            tags.append(SceneTag.CROWD)
        if obs.visibility_m < 60.0:
            tags.append(SceneTag.LOW_VIS)
        if obs.wall_proximity_m < 4.5:
            tags.append(SceneTag.NARROW_ALLEY)
        if obs.canopy_density >= 0.45:
            tags.append(SceneTag.FOREST_CANOPY)
        if obs.water_fraction >= 0.35:
            tags.append(SceneTag.WATER)
        if not tags:
            tags.append(SceneTag.OPEN_FIELD)
        return (tags[0], tuple(tags), obs.confidence_hint)


class SceneEnvironmentClassifier:
    """Pluggable classifier with conservative UNKNOWN fallback and temporal smoothing."""

    def __init__(
        self,
        adapter: SceneModelAdapter | None = None,
        *,
        min_confidence: float = 0.45,
        smoothing_window: int = 3,
    ) -> None:
        self._adapter: SceneModelAdapter = adapter or DeterministicRuleSceneAdapter()
        self._min_confidence = min_confidence
        self._history: deque[SceneTag] = deque(maxlen=max(1, smoothing_window))

    def classify_frame(self, obs: SceneObservation) -> SceneClassification:
        t0 = time.perf_counter_ns()
        primary, tags, conf = self._adapter.classify(obs)
        if conf < self._min_confidence or not tags:
            primary = SceneTag.UNKNOWN
            tags = (SceneTag.UNKNOWN,)
        self._history.append(primary)
        smoothed = max(set(self._history), key=list(self._history).count)
        # Keep safety-conservative tags even during smoothing window
        combined = tuple(dict.fromkeys([smoothed, *tags]))
        quiet = SceneTag.CROWD in combined or SceneTag.HERITAGE_QUIET in combined
        elapsed_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
        return SceneClassification(
            primary_tag=smoothed,
            tags=combined,
            confidence=conf,
            inference_ms=elapsed_ms,
            quiet_profile_required=quiet,
        )


def build_layer3_patch(
    classification: SceneClassification,
    base_profile: SafetyProfile,
) -> SafetyProfilePatch:
    """Generate a strictly tighten-only Layer 3 DYNAMIC_SCENE SafetyProfilePatch."""
    speed = base_profile.max_speed_mps
    clearance = base_profile.min_clearance_m
    max_alt = base_profile.max_alt_agl_m
    crowd_ok = base_profile.allow_crowd_overflight
    acoustic: AcousticOverride | None = None

    tags = set(classification.tags)
    if SceneTag.UNKNOWN in tags or SceneTag.LOW_VIS in tags:
        speed = min(speed, base_profile.max_speed_mps * 0.4)
        clearance = max(clearance, base_profile.min_clearance_m * 1.5)
    if SceneTag.NARROW_ALLEY in tags or SceneTag.FOREST_CANOPY in tags:
        speed = min(speed, base_profile.max_speed_mps * 0.5)
        clearance = max(clearance, base_profile.min_clearance_m * 1.25)
    if SceneTag.WATER in tags:
        max_alt = min(max_alt, max(base_profile.min_safe_alt_agl_m + 3.0, base_profile.max_alt_agl_m * 0.6))
    if SceneTag.CROWD in tags or SceneTag.HERITAGE_QUIET in tags:
        crowd_ok = False
        speed = min(speed, base_profile.max_speed_mps * 0.45)
        clearance = max(clearance, base_profile.min_clearance_m * 1.6)
        acoustic = AcousticOverride(
            enabled=True,
            max_tip_speed_ratio=0.72,
            min_standoff_m=max(clearance, 8.0),
        )

    return SafetyProfilePatch(
        max_speed_mps=speed,
        min_clearance_m=clearance,
        max_alt_agl_m=max_alt,
        allow_crowd_overflight=crowd_ok,
        acoustic_quiet_profile=acoustic,
    )
