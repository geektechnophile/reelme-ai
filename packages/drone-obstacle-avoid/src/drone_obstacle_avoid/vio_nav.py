"""GPS-denied VIO + downward optical-flow resilience & breadcrumb backtrack (S9-T3, BR-28)."""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

from drone_contracts.enums import ArbiterMode
from drone_obstacle_avoid.config import AvoidanceConfig


@dataclass(frozen=True, slots=True)
class NavSensorHealth:
    gps_healthy: bool
    vio_confidence: float
    optical_flow_quality: float
    agl_valid: bool
    dt_s: float


@dataclass(frozen=True, slots=True)
class Breadcrumb:
    x: float
    y: float
    z: float
    utc_ns: int


@dataclass(frozen=True, slots=True)
class VioNavDecision:
    target_mode: ArbiterMode
    vx_mps: float
    vy_mps: float
    vz_mps: float
    backtracking: bool
    breadcrumb_count: int
    reason: str


class GpsDeniedNavigator:
    """Smoothly bridges GPS loss pockets via VIO_LOCAL_NAV & autonomous breadcrumb backtrack."""

    def __init__(self, cfg: AvoidanceConfig) -> None:
        self._cfg = cfg
        self._breadcrumbs: deque[Breadcrumb] = deque(maxlen=cfg.max_breadcrumbs)
        self._dual_fail_elapsed_s = 0.0
        self._in_vio_mode = False

    @property
    def breadcrumbs(self) -> tuple[Breadcrumb, ...]:
        return tuple(self._breadcrumbs)

    def step(
        self,
        *,
        local_pos: tuple[float, float, float],
        utc_ns: int,
        health: NavSensorHealth,
        backtrack_requested: bool = True,
    ) -> VioNavDecision:
        cfg = self._cfg
        vio_ok = (
            health.vio_confidence >= cfg.vio_min_confidence
            and (health.optical_flow_quality >= cfg.optflow_min_quality or health.agl_valid)
        )

        if health.gps_healthy:
            self._dual_fail_elapsed_s = 0.0
            self._in_vio_mode = False
            self._record_breadcrumb(local_pos, utc_ns)
            return VioNavDecision(
                target_mode=ArbiterMode.AUTO_FOLLOW,
                vx_mps=0.0,
                vy_mps=0.0,
                vz_mps=0.0,
                backtracking=False,
                breadcrumb_count=len(self._breadcrumbs),
                reason="GPS_HEALTHY",
            )

        # Dual failure: GPS lost AND VIO/optical-flow lost beyond grace window -> EMERGENCY_LAND
        if not vio_ok:
            self._dual_fail_elapsed_s += max(0.0, health.dt_s)
            if self._dual_fail_elapsed_s >= cfg.dual_fail_grace_s:
                return VioNavDecision(
                    target_mode=ArbiterMode.EMERGENCY_LAND,
                    vx_mps=0.0,
                    vy_mps=0.0,
                    vz_mps=-0.5,
                    backtracking=False,
                    breadcrumb_count=len(self._breadcrumbs),
                    reason="DUAL_FAILURE_GPS_AND_VIO_LOST",
                )
            return VioNavDecision(
                target_mode=ArbiterMode.VIO_LOCAL_NAV,
                vx_mps=0.0,
                vy_mps=0.0,
                vz_mps=0.0,
                backtracking=False,
                breadcrumb_count=len(self._breadcrumbs),
                reason="VIO_DEGRADED_GRACE_HOLD",
            )

        # GPS lost, VIO healthy -> enter/stay in VIO_LOCAL_NAV
        self._dual_fail_elapsed_s = 0.0
        self._in_vio_mode = True

        if not backtrack_requested or not self._breadcrumbs:
            return VioNavDecision(
                target_mode=ArbiterMode.VIO_LOCAL_NAV,
                vx_mps=0.0,
                vy_mps=0.0,
                vz_mps=0.0,
                backtracking=False,
                breadcrumb_count=len(self._breadcrumbs),
                reason="VIO_LOCAL_HOLD",
            )

        # Follow breadcrumbs in LIFO order back to last healthy GPS point
        target = self._breadcrumbs[-1]
        dx = target.x - local_pos[0]
        dy = target.y - local_pos[1]
        dz = target.z - local_pos[2]
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        if dist <= cfg.breadcrumb_spacing_m * 0.5 and len(self._breadcrumbs) > 1:
            self._breadcrumbs.pop()
            target = self._breadcrumbs[-1]
            dx = target.x - local_pos[0]
            dy = target.y - local_pos[1]
            dz = target.z - local_pos[2]
            dist = math.sqrt(dx * dx + dy * dy + dz * dz)

        if dist < 0.25:
            return VioNavDecision(
                target_mode=ArbiterMode.VIO_LOCAL_NAV,
                vx_mps=0.0,
                vy_mps=0.0,
                vz_mps=0.0,
                backtracking=False,
                breadcrumb_count=len(self._breadcrumbs),
                reason="AT_LAST_GPS_BREADCRUMB_HOLD",
            )

        speed = min(cfg.max_speed_mps * 0.5, 2.0, dist)
        return VioNavDecision(
            target_mode=ArbiterMode.VIO_LOCAL_NAV,
            vx_mps=dx / dist * speed,
            vy_mps=dy / dist * speed,
            vz_mps=dz / dist * speed,
            backtracking=True,
            breadcrumb_count=len(self._breadcrumbs),
            reason="VIO_BREADCRUMB_BACKTRACK",
        )

    def _record_breadcrumb(self, pos: tuple[float, float, float], utc_ns: int) -> None:
        if not self._breadcrumbs:
            self._breadcrumbs.append(Breadcrumb(pos[0], pos[1], pos[2], utc_ns))
            return
        last = self._breadcrumbs[-1]
        if math.sqrt((pos[0] - last.x) ** 2 + (pos[1] - last.y) ** 2 + (pos[2] - last.z) ** 2) >= self._cfg.breadcrumb_spacing_m:
            self._breadcrumbs.append(Breadcrumb(pos[0], pos[1], pos[2], utc_ns))
