"""Layer-3 scene policy patches over the kit's scene classifier (component C29 adapter).

The classifier and the tighten-only factors live in ``reliability_kit.classification.scene_env``;
this module keeps the repo's contract types (``SceneTag`` re-export, ``SafetyProfile`` in,
``SafetyProfilePatch`` out) and applies the factors to the signed profile.
"""

from __future__ import annotations

from reliability_kit.classification.scene_env import (
    DeterministicRuleSceneAdapter as DeterministicRuleSceneAdapter,
)
from reliability_kit.classification.scene_env import (
    SceneClassification as SceneClassification,
)
from reliability_kit.classification.scene_env import (
    SceneEnvironmentClassifier as SceneEnvironmentClassifier,
)
from reliability_kit.classification.scene_env import (
    SceneModelAdapter as SceneModelAdapter,
)
from reliability_kit.classification.scene_env import (
    SceneObservation as SceneObservation,
)
from reliability_kit.classification.scene_env import SceneTag as SceneTag
from reliability_kit.classification.scene_env import (
    SceneTightening,
    scene_tightening,
)

from drone_contracts.telemetry import SafetyProfile
from dynamic_config_loader.models import AcousticOverride, SafetyProfilePatch

__all__ = [
    "DeterministicRuleSceneAdapter",
    "SceneClassification",
    "SceneEnvironmentClassifier",
    "SceneModelAdapter",
    "SceneObservation",
    "SceneTag",
    "build_layer3_patch",
]


def build_layer3_patch(
    classification: SceneClassification,
    base_profile: SafetyProfile,
) -> SafetyProfilePatch:
    """Generate a strictly tighten-only Layer 3 DYNAMIC_SCENE SafetyProfilePatch."""
    tightening: SceneTightening = scene_tightening(classification)

    speed = min(base_profile.max_speed_mps, base_profile.max_speed_mps * tightening.speed_factor)
    clearance = max(
        base_profile.min_clearance_m, base_profile.min_clearance_m * tightening.clearance_factor
    )
    max_alt = base_profile.max_alt_agl_m
    if tightening.altitude_factor is not None:
        max_alt = min(
            max_alt,
            max(
                base_profile.min_safe_alt_agl_m + tightening.altitude_margin_m,
                base_profile.max_alt_agl_m * tightening.altitude_factor,
            ),
        )
    crowd_ok = base_profile.allow_crowd_overflight
    acoustic: AcousticOverride | None = None
    if tightening.forbid_crowd_overflight:
        crowd_ok = False
    if tightening.quiet_acoustic_profile:
        acoustic = AcousticOverride(
            enabled=True,
            max_tip_speed_ratio=tightening.acoustic_tip_speed_ratio,
            min_standoff_m=max(clearance, tightening.acoustic_min_standoff_m),
        )

    return SafetyProfilePatch(
        max_speed_mps=speed,
        min_clearance_m=clearance,
        max_alt_agl_m=max_alt,
        allow_crowd_overflight=crowd_ok,
        acoustic_quiet_profile=acoustic,
    )
