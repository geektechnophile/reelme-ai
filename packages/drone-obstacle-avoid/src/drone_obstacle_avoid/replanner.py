"""Obstacle replanner over the kit's VFH/VO/A* engine (component C27 adapter).

The planning maths lives in ``reliability_kit.planning.replanner``; this module maps the
repo's ``AvoidanceConfig`` onto the kit's numeric parameters and the kit's command sources
onto ``CommandSource``, so the arbiter keeps receiving typed commands.
"""

from __future__ import annotations

from dataclasses import dataclass

from reliability_kit.planning.replanner import DynamicObstacle as DynamicObstacle
from reliability_kit.planning.replanner import FusedObstacleMap as FusedObstacleMap
from reliability_kit.planning.replanner import HybridVfhVoReplanner as _KitReplanner
from reliability_kit.planning.replanner import Point3D as Point3D
from reliability_kit.planning.replanner import ReplanCommand as _KitReplanCommand
from reliability_kit.planning.replanner import ReplannerParams, SensorModality
from reliability_kit.planning.replanner import fuse_sensor_layers as _kit_fuse

from drone_contracts.enums import CommandSource
from drone_obstacle_avoid.config import AvoidanceConfig

__all__ = [
    "DynamicObstacle",
    "FusedObstacleMap",
    "HybridVfhVoReplanner",
    "Point3D",
    "ReplanCommand",
    "SensorModality",
    "fuse_sensor_layers",
]


@dataclass(frozen=True, slots=True)
class ReplanCommand:
    source: CommandSource
    vx_mps: float
    vy_mps: float
    vz_mps: float
    brake_triggered: bool
    used_escape_grid: bool
    thin_wire_active: bool
    nearest_clearance_m: float | None
    reason: str


def _params_from(cfg: AvoidanceConfig) -> ReplannerParams:
    return ReplannerParams(
        min_clearance_m=cfg.min_clearance_m,
        hard_stop_clearance_m=cfg.hard_stop_clearance_m,
        max_speed_mps=cfg.max_speed_mps,
        thin_wire_range_m=cfg.thin_wire_range_m,
        thin_wire_inflation_m=cfg.thin_wire_inflation_m,
        lookahead_s=cfg.lookahead_s,
        sector_count_az=cfg.sector_count_az,
        sector_count_el=cfg.sector_count_el,
        escape_grid_res_m=cfg.escape_grid_res_m,
        escape_grid_radius_m=cfg.escape_grid_radius_m,
        hysteresis_bonus=cfg.hysteresis_bonus,
    )


def _typed(command: _KitReplanCommand) -> ReplanCommand:
    return ReplanCommand(
        source=CommandSource(command.source),
        vx_mps=command.vx_mps,
        vy_mps=command.vy_mps,
        vz_mps=command.vz_mps,
        brake_triggered=command.brake_triggered,
        used_escape_grid=command.used_escape_grid,
        thin_wire_active=command.thin_wire_active,
        nearest_clearance_m=command.nearest_clearance_m,
        reason=command.reason,
    )


def fuse_sensor_layers(
    *,
    drone_pos: tuple[float, float, float],
    lidar_points: list[Point3D],
    short_range_hits: list[Point3D],
    cfg: AvoidanceConfig,
) -> FusedObstacleMap:
    """Fuse 3D LiDAR with short-range stereo/ToF/mmWave hits mitigating thin wires/glass."""
    return _kit_fuse(
        drone_pos=drone_pos,
        lidar_points=lidar_points,
        short_range_hits=short_range_hits,
        cfg=_params_from(cfg),
    )


class HybridVfhVoReplanner:
    """Contract-typed wrapper over the kit replanner."""

    def __init__(self, cfg: AvoidanceConfig) -> None:
        self._replanner = _KitReplanner(_params_from(cfg))

    def plan(
        self,
        *,
        drone_pos: tuple[float, float, float],
        goal_pos: tuple[float, float, float],
        desired_vel: tuple[float, float, float],
        lidar_points: list[Point3D],
        short_range_hits: list[Point3D] | None = None,
        dynamic_obstacles: list[DynamicObstacle] | None = None,
    ) -> ReplanCommand:
        return _typed(
            self._replanner.plan(
                drone_pos=drone_pos,
                goal_pos=goal_pos,
                desired_vel=desired_vel,
                lidar_points=lidar_points,
                short_range_hits=short_range_hits,
                dynamic_obstacles=dynamic_obstacles,
            )
        )
