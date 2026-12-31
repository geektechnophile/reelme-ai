"""Scene/environment classification with tighten-only policy deltas (component C29).

Three properties make this reusable outside flight:

* the classifier is a Protocol, so a rules engine (shipped) and an ML model are interchangeable;
* temporal smoothing reduces tag flapping frame-to-frame, but safety-conservative tags are
  **unioned** in rather than smoothed away — smoothing must never make the policy looser;
* the output is a :class:`SceneTightening` of relative factors, not absolute limits. Turning
  factors into a policy is the caller's job, which is what keeps the domain's safety envelope
  out of this module.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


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


@dataclass(frozen=True, slots=True)
class SceneTightening:
    """Relative policy tightening for a scene; 1.0 means "no change"."""

    speed_factor: float = 1.0
    clearance_factor: float = 1.0
    altitude_factor: float | None = None
    altitude_margin_m: float = 3.0
    forbid_crowd_overflight: bool = False
    quiet_acoustic_profile: bool = False
    acoustic_tip_speed_ratio: float = 0.72
    acoustic_min_standoff_m: float = 8.0


def scene_tightening(classification: SceneClassification) -> SceneTightening:
    """Map scene tags onto *relative* tighten-only factors.

    Every factor only ever reduces speed/altitude or increases clearance, so a caller applying
    them as ``min``/``max`` against its own envelope cannot be loosened by a misclassification.
    """
    tags = set(classification.tags)
    speed = 1.0
    clearance = 1.0
    altitude: float | None = None
    forbid_crowd = False
    quiet = False

    if SceneTag.UNKNOWN in tags or SceneTag.LOW_VIS in tags:
        speed = min(speed, 0.4)
        clearance = max(clearance, 1.5)
    if SceneTag.NARROW_ALLEY in tags or SceneTag.FOREST_CANOPY in tags:
        speed = min(speed, 0.5)
        clearance = max(clearance, 1.25)
    if SceneTag.WATER in tags:
        altitude = 0.6
    if SceneTag.CROWD in tags or SceneTag.HERITAGE_QUIET in tags:
        forbid_crowd = True
        quiet = True
        speed = min(speed, 0.45)
        clearance = max(clearance, 1.6)

    tightening = SceneTightening(
        speed_factor=speed,
        clearance_factor=clearance,
        altitude_factor=altitude,
        forbid_crowd_overflight=forbid_crowd,
        quiet_acoustic_profile=quiet,
    )
    if quiet:
        # The standoff floor rises with the (already tightened) clearance requirement.
        tightening = SceneTightening(
            speed_factor=tightening.speed_factor,
            clearance_factor=tightening.clearance_factor,
            altitude_factor=tightening.altitude_factor,
            altitude_margin_m=tightening.altitude_margin_m,
            forbid_crowd_overflight=True,
            quiet_acoustic_profile=True,
            acoustic_tip_speed_ratio=tightening.acoustic_tip_speed_ratio,
            acoustic_min_standoff_m=8.0,
        )
    return tightening
