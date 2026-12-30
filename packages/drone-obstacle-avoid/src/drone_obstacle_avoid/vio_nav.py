"""GPS-denied navigation over the kit's breadcrumb backtracker (component C28 adapter).

The navigator lives in ``reliability_kit.navigation.vio`` and reports plain-string modes; this
module maps the repo's ``AvoidanceConfig`` onto its thresholds and its modes onto
``ArbiterMode`` so the arbiter keeps receiving typed commands.
"""

from __future__ import annotations

from dataclasses import dataclass

from reliability_kit.navigation.vio import Breadcrumb as Breadcrumb
from reliability_kit.navigation.vio import GpsDeniedNavigator as _KitNavigator
from reliability_kit.navigation.vio import NavSensorHealth as NavSensorHealth
from reliability_kit.navigation.vio import VioNavConfig
from reliability_kit.navigation.vio import VioNavDecision as KitVioNavDecision

from drone_contracts.enums import ArbiterMode
from drone_obstacle_avoid.config import AvoidanceConfig

__all__ = ["Breadcrumb", "GpsDeniedNavigator", "NavSensorHealth", "VioNavDecision"]


@dataclass(frozen=True, slots=True)
class VioNavDecision:
    target_mode: ArbiterMode
    vx_mps: float
    vy_mps: float
    vz_mps: float
    backtracking: bool
    breadcrumb_count: int
    reason: str


def _config_from(cfg: AvoidanceConfig) -> VioNavConfig:
    return VioNavConfig(
        max_speed_mps=cfg.max_speed_mps,
        breadcrumb_spacing_m=cfg.breadcrumb_spacing_m,
        max_breadcrumbs=cfg.max_breadcrumbs,
        vio_min_confidence=cfg.vio_min_confidence,
        optflow_min_quality=cfg.optflow_min_quality,
        dual_fail_grace_s=cfg.dual_fail_grace_s,
    )


def _typed(decision: KitVioNavDecision) -> VioNavDecision:
    return VioNavDecision(
        target_mode=ArbiterMode(decision.target_mode),
        vx_mps=decision.vx_mps,
        vy_mps=decision.vy_mps,
        vz_mps=decision.vz_mps,
        backtracking=decision.backtracking,
        breadcrumb_count=decision.breadcrumb_count,
        reason=decision.reason,
    )


class GpsDeniedNavigator:
    """Contract-typed wrapper over the kit navigator."""

    def __init__(self, cfg: AvoidanceConfig) -> None:
        self._navigator = _KitNavigator(_config_from(cfg))

    @property
    def breadcrumbs(self) -> tuple[Breadcrumb, ...]:
        return self._navigator.breadcrumbs

    def step(
        self,
        *,
        local_pos: tuple[float, float, float],
        utc_ns: int,
        health: NavSensorHealth,
        backtrack_requested: bool = True,
    ) -> VioNavDecision:
        return _typed(
            self._navigator.step(
                local_pos=local_pos,
                utc_ns=utc_ns,
                health=health,
                backtrack_requested=backtrack_requested,
            )
        )
