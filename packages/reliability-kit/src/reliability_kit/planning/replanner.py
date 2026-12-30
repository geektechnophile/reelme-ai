"""Hybrid 3D VFH + velocity-obstacle replanner with escape A* (component C27).

Three layers, because no single local planner survives contact with real obstacles:

* **Velocity obstacles (TTC)** reject any candidate velocity whose closest approach to a static
  or moving obstacle lands inside the clearance bubble within the lookahead horizon. This is
  what makes *moving* obstacles safe rather than just static ones;
* **3D VFH** then scores the remaining azimuth/elevation sectors against the goal, with a
  hysteresis bonus so the aircraft does not oscillate between two equally good corridors;
* **A* escape grid** handles the case VFH cannot: a dead-end where the only way out is behind
  you. A potential-field or pure-VFH planner will happily sit in that local minimum.

Thin wires and glass are handled by inflating short-range stereo/ToF/mmWave hits before fusing,
because a 3D LiDAR frequently misses both.

Command sources are plain strings and thresholds arrive in :class:`ReplannerParams`, so the
planner has no dependency on a particular flight-mode enum or config schema.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass
from typing import Literal

SensorModality = Literal["LIDAR_3D", "STEREO_TOF", "MMWAVE"]


@dataclass(frozen=True, slots=True)
class ReplannerParams:
    """Numeric envelope the planner needs; supplied by the caller's config layer."""

    min_clearance_m: float
    hard_stop_clearance_m: float
    max_speed_mps: float
    thin_wire_range_m: float = 6.0
    thin_wire_inflation_m: float = 0.8
    lookahead_s: float = 3.0
    sector_count_az: int = 36
    sector_count_el: int = 5
    escape_grid_res_m: float = 1.0
    escape_grid_radius_m: float = 10.0
    hysteresis_bonus: float = 0.15


@dataclass(frozen=True, slots=True)
class Point3D:
    x: float
    y: float
    z: float
    source: SensorModality = "LIDAR_3D"
    radius_m: float = 0.25


@dataclass(frozen=True, slots=True)
class DynamicObstacle:
    """Moving obstacle tracked in local ENU frame for Velocity Obstacle (VO) collision checks."""

    obs_id: str
    x: float
    y: float
    z: float
    vx: float
    vy: float
    vz: float
    radius_m: float = 0.6


@dataclass(frozen=True, slots=True)
class FusedObstacleMap:
    points: tuple[Point3D, ...]
    thin_wire_detected: bool
    nearest_distance_m: float | None


@dataclass(frozen=True, slots=True)
class ReplanCommand:
    source: str
    vx_mps: float
    vy_mps: float
    vz_mps: float
    brake_triggered: bool
    used_escape_grid: bool
    thin_wire_active: bool
    nearest_clearance_m: float | None
    reason: str


def fuse_sensor_layers(
    *,
    drone_pos: tuple[float, float, float],
    lidar_points: list[Point3D],
    short_range_hits: list[Point3D],
    cfg: ReplannerParams,
) -> FusedObstacleMap:
    """Fuse 3D LiDAR with short-range stereo/ToF/mmWave hits to catch thin wires and glass."""
    dx0, dy0, dz0 = drone_pos
    merged: list[Point3D] = list(lidar_points)
    thin_wire = False

    for hit in short_range_hits:
        dist = math.sqrt((hit.x - dx0) ** 2 + (hit.y - dy0) ** 2 + (hit.z - dz0) ** 2)
        if dist <= cfg.thin_wire_range_m:
            inflated = Point3D(
                x=hit.x,
                y=hit.y,
                z=hit.z,
                source=hit.source,
                radius_m=max(hit.radius_m, cfg.thin_wire_inflation_m),
            )
            merged.append(inflated)
            if hit.source in ("STEREO_TOF", "MMWAVE"):
                thin_wire = True

    nearest: float | None = None
    for p in merged:
        dist = math.sqrt((p.x - dx0) ** 2 + (p.y - dy0) ** 2 + (p.z - dz0) ** 2) - p.radius_m
        nearest = dist if nearest is None else min(nearest, dist)

    return FusedObstacleMap(
        points=tuple(merged),
        thin_wire_detected=thin_wire,
        nearest_distance_m=nearest,
    )


def _min_ttc_distance(
    drone_pos: tuple[float, float, float],
    cand_vel: tuple[float, float, float],
    obs: DynamicObstacle,
    horizon_s: float,
) -> float:
    """Closest approach distance between drone moving at cand_vel and moving obstacle."""
    rx = obs.x - drone_pos[0]
    ry = obs.y - drone_pos[1]
    rz = obs.z - drone_pos[2]
    rvx = obs.vx - cand_vel[0]
    rvy = obs.vy - cand_vel[1]
    rvz = obs.vz - cand_vel[2]
    rv_sq = rvx * rvx + rvy * rvy + rvz * rvz
    if rv_sq < 1e-6:
        return math.sqrt(rx * rx + ry * ry + rz * rz) - obs.radius_m
    t_star = max(0.0, min(horizon_s, -(rx * rvx + ry * rvy + rz * rvz) / rv_sq))
    cx = rx + rvx * t_star
    cy = ry + rvy * t_star
    cz = rz + rvz * t_star
    return math.sqrt(cx * cx + cy * cy + cz * cz) - obs.radius_m


def _escape_grid_step(
    *,
    drone_pos: tuple[float, float, float],
    goal_pos: tuple[float, float, float],
    obs_map: FusedObstacleMap,
    cfg: ReplannerParams,
) -> tuple[float, float, float] | None:
    """Short-horizon 2.5D A* escape grid planner resolving dead-end/U-turn local minima."""
    res = cfg.escape_grid_res_m
    max_cells = int(cfg.escape_grid_radius_m / res)
    clearance = cfg.min_clearance_m

    def to_cell(px: float, py: float) -> tuple[int, int]:
        return (round((px - drone_pos[0]) / res), round((py - drone_pos[1]) / res))

    def to_world(cell: tuple[int, int]) -> tuple[float, float]:
        return (drone_pos[0] + cell[0] * res, drone_pos[1] + cell[1] * res)

    start = (0, 0)
    gx, gy = to_cell(goal_pos[0], goal_pos[1])
    gx = max(-max_cells, min(max_cells, gx))
    gy = max(-max_cells, min(max_cells, gy))
    goal = (gx, gy)

    def blocked(cell: tuple[int, int]) -> bool:
        wx, wy = to_world(cell)
        for p in obs_map.points:
            if abs(p.z - drone_pos[2]) > max(clearance, 1.5):
                continue
            d = math.hypot(wx - p.x, wy - p.y) - p.radius_m
            if d < clearance:
                return True
        return False

    if blocked(goal):
        # Pick closest unblocked cell near goal inside search box
        best: tuple[float, tuple[int, int]] | None = None
        for ix in range(-max_cells, max_cells + 1):
            for iy in range(-max_cells, max_cells + 1):
                c = (ix, iy)
                if c == start or blocked(c):
                    continue
                d_goal = math.hypot(ix - gx, iy - gy)
                if best is None or d_goal < best[0]:
                    best = (d_goal, c)
        if best is None:
            return None
        goal = best[1]

    pq: list[tuple[float, float, tuple[int, int]]] = [(0.0, 0.0, start)]
    came_from: dict[tuple[int, int], tuple[int, int]] = {}
    g_score: dict[tuple[int, int], float] = {start: 0.0}
    neighbors = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]

    found = False
    while pq:
        _, g_cur, cur = heapq.heappop(pq)
        if cur == goal:
            found = True
            break
        for dx, dy in neighbors:
            nxt = (cur[0] + dx, cur[1] + dy)
            if abs(nxt[0]) > max_cells or abs(nxt[1]) > max_cells:
                continue
            if nxt != start and blocked(nxt):
                continue
            tentative = g_cur + math.hypot(dx, dy)
            if tentative < g_score.get(nxt, math.inf):
                came_from[nxt] = cur
                g_score[nxt] = tentative
                h = math.hypot(goal[0] - nxt[0], goal[1] - nxt[1])
                heapq.heappush(pq, (tentative + h, tentative, nxt))

    if not found or goal == start:
        return None

    step = goal
    while came_from.get(step) not in (None, start):
        step = came_from[step]
    wx, wy = to_world(step)
    vx = wx - drone_pos[0]
    vy = wy - drone_pos[1]
    norm = math.hypot(vx, vy)
    if norm < 1e-6:
        return None
    speed = min(cfg.max_speed_mps, max(0.5, cfg.max_speed_mps * 0.6))
    return (vx / norm * speed, vy / norm * speed, 0.0)


class HybridVfhVoReplanner:
    """Combines 3D VFH sector scoring, VO checks and the escape A* grid."""

    def __init__(self, cfg: ReplannerParams) -> None:
        self._cfg = cfg
        self._last_az_rad: float | None = None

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
        cfg = self._cfg
        obs_map = fuse_sensor_layers(
            drone_pos=drone_pos,
            lidar_points=lidar_points,
            short_range_hits=short_range_hits or [],
            cfg=cfg,
        )
        dyn_obs = dynamic_obstacles or []

        # Hard-stop immediate bubble check -> OBSTACLE_BRAKE
        if obs_map.nearest_distance_m is not None and obs_map.nearest_distance_m < cfg.hard_stop_clearance_m:
            return ReplanCommand(
                source="OBSTACLE_BRAKE",
                vx_mps=0.0,
                vy_mps=0.0,
                vz_mps=0.0,
                brake_triggered=True,
                used_escape_grid=False,
                thin_wire_active=obs_map.thin_wire_detected,
                nearest_clearance_m=obs_map.nearest_distance_m,
                reason="HARD_STOP_CLEARANCE_BREACHED",
            )

        des_speed = min(cfg.max_speed_mps, math.sqrt(sum(c * c for c in desired_vel)))
        if des_speed < 1e-4:
            gdx = goal_pos[0] - drone_pos[0]
            gdy = goal_pos[1] - drone_pos[1]
            gdz = goal_pos[2] - drone_pos[2]
            gn = math.sqrt(gdx * gdx + gdy * gdy + gdz * gdz)
            if gn < 1e-4:
                return ReplanCommand(
                    source="AUTO_FOLLOW",
                    vx_mps=0.0,
                    vy_mps=0.0,
                    vz_mps=0.0,
                    brake_triggered=False,
                    used_escape_grid=False,
                    thin_wire_active=obs_map.thin_wire_detected,
                    nearest_clearance_m=obs_map.nearest_distance_m,
                    reason="AT_GOAL",
                )
            desired_vel = (gdx / gn * cfg.max_speed_mps * 0.5, gdy / gn * cfg.max_speed_mps * 0.5, gdz / gn * cfg.max_speed_mps * 0.5)
            des_speed = min(cfg.max_speed_mps, math.sqrt(sum(c * c for c in desired_vel)))

        # Check direct path clearance against static + dynamic VO
        if self._is_velocity_safe(drone_pos, desired_vel, obs_map, dyn_obs):
            self._last_az_rad = math.atan2(desired_vel[1], desired_vel[0])
            return ReplanCommand(
                source="AUTO_FOLLOW",
                vx_mps=desired_vel[0],
                vy_mps=desired_vel[1],
                vz_mps=desired_vel[2],
                brake_triggered=False,
                used_escape_grid=False,
                thin_wire_active=obs_map.thin_wire_detected,
                nearest_clearance_m=obs_map.nearest_distance_m,
                reason="CLEAR_CORRIDOR",
            )

        # Build 3D VFH candidate sectors (azimuth x elevation)
        goal_az = math.atan2(goal_pos[1] - drone_pos[1], goal_pos[0] - drone_pos[0])
        best_score = -math.inf
        best_vel: tuple[float, float, float] | None = None
        best_az = goal_az
        el_angles = [0.0] if cfg.sector_count_el == 1 else [
            -0.35 + 0.70 * i / (cfg.sector_count_el - 1) for i in range(cfg.sector_count_el)
        ]

        for ai in range(cfg.sector_count_az):
            az = -math.pi + 2.0 * math.pi * ai / cfg.sector_count_az
            for el in el_angles:
                vx = des_speed * math.cos(el) * math.cos(az)
                vy = des_speed * math.cos(el) * math.sin(az)
                vz = des_speed * math.sin(el)
                cand = (vx, vy, vz)
                if not self._is_velocity_safe(drone_pos, cand, obs_map, dyn_obs):
                    continue
                az_err = abs(math.atan2(math.sin(az - goal_az), math.cos(az - goal_az)))
                score = math.cos(az_err) - 0.35 * abs(el)
                if self._last_az_rad is not None:
                    prev_err = abs(math.atan2(math.sin(az - self._last_az_rad), math.cos(az - self._last_az_rad)))
                    score += cfg.hysteresis_bonus * math.cos(prev_err)
                if score > best_score:
                    best_score = score
                    best_vel = cand
                    best_az = az

        # Prefer escape A* grid if goal lies inside a dead-end trap (reverse-heading chosen)
        goal_heading_delta = abs(math.atan2(math.sin(best_az - goal_az), math.cos(best_az - goal_az)))
        if best_vel is None or goal_heading_delta > 2.0:
            esc = _escape_grid_step(
                drone_pos=drone_pos,
                goal_pos=goal_pos,
                obs_map=obs_map,
                cfg=cfg,
            )
            if esc is not None and self._is_velocity_safe(drone_pos, esc, obs_map, dyn_obs):
                self._last_az_rad = math.atan2(esc[1], esc[0])
                return ReplanCommand(
                    source="AUTO_FOLLOW",
                    vx_mps=esc[0],
                    vy_mps=esc[1],
                    vz_mps=esc[2],
                    brake_triggered=False,
                    used_escape_grid=True,
                    thin_wire_active=obs_map.thin_wire_detected,
                    nearest_clearance_m=obs_map.nearest_distance_m,
                    reason="ESCAPE_GRID_DETOUR",
                )

        if best_vel is not None:
            self._last_az_rad = best_az
            return ReplanCommand(
                source="AUTO_FOLLOW",
                vx_mps=best_vel[0],
                vy_mps=best_vel[1],
                vz_mps=best_vel[2],
                brake_triggered=False,
                used_escape_grid=False,
                thin_wire_active=obs_map.thin_wire_detected,
                nearest_clearance_m=obs_map.nearest_distance_m,
                reason="VFH_VO_AVOIDANCE",
            )

        # All corridors blocked -> safe OBSTACLE_BRAKE
        return ReplanCommand(
            source="OBSTACLE_BRAKE",
            vx_mps=0.0,
            vy_mps=0.0,
            vz_mps=0.0,
            brake_triggered=True,
            used_escape_grid=False,
            thin_wire_active=obs_map.thin_wire_detected,
            nearest_clearance_m=obs_map.nearest_distance_m,
            reason="ALL_CORRIDORS_BLOCKED",
        )

    def _is_velocity_safe(
        self,
        drone_pos: tuple[float, float, float],
        vel: tuple[float, float, float],
        obs_map: FusedObstacleMap,
        dyn_obs: list[DynamicObstacle],
    ) -> bool:
        cfg = self._cfg
        # Static clearance along forward lookahead ray (allow escaping away if already inside soft bubble)
        for p in obs_map.points:
            obs = DynamicObstacle(
                obs_id="static",
                x=p.x,
                y=p.y,
                z=p.z,
                vx=0.0,
                vy=0.0,
                vz=0.0,
                radius_m=p.radius_m,
            )
            rx, ry, rz = p.x - drone_pos[0], p.y - drone_pos[1], p.z - drone_pos[2]
            dist_now = math.sqrt(rx * rx + ry * ry + rz * rz) - p.radius_m
            dot_away = -(rx * vel[0] + ry * vel[1] + rz * vel[2])
            if dist_now < cfg.min_clearance_m and dist_now >= cfg.hard_stop_clearance_m and dot_away > 0.0:
                continue
            if _min_ttc_distance(drone_pos, vel, obs, cfg.lookahead_s) < cfg.min_clearance_m:
                return False
        # Dynamic Velocity Obstacle check
        for obs in dyn_obs:
            if _min_ttc_distance(drone_pos, vel, obs, cfg.lookahead_s) < cfg.min_clearance_m:
                return False
        return True
