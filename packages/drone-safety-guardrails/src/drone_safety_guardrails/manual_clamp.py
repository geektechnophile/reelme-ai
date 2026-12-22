"""Runtime smooth manual velocity clamper & 2D/3D A* NFZ-aware RTH planner (S5-T3)."""

import heapq
import math
from collections.abc import Sequence
from dataclasses import dataclass

from shapely.geometry import LineString, Point

from drone_contracts.enums import CommandSource, CoordinateFrame
from drone_contracts.telemetry import VelocityCommand
from drone_fc_bridge.transforms import enu_to_ned, ned_to_enu
from drone_safety_guardrails.geofence import AirspaceZone, GeofenceEngine


@dataclass(frozen=True)
class ManualClampConfig:
    """Buffer & planner settings loaded from config (zero magic numbers)."""

    soft_buffer_m: float
    hard_buffer_m: float
    min_safe_alt_agl_m: float
    max_alt_agl_m: float
    grid_resolution_m: float
    max_grid_expansions: int


def _smooth_scale(distance_to_wall_m: float, hard_m: float, soft_m: float) -> float:
    if distance_to_wall_m <= hard_m:
        return 0.0
    if distance_to_wall_m >= soft_m:
        return 1.0
    return (distance_to_wall_m - hard_m) / max(1e-6, soft_m - hard_m)


def _remove_component(vx: float, vy: float, nx: float, ny: float, scale: float) -> tuple[float, float]:
    """Scale only the velocity component pointing along unit normal (nx, ny) > 0."""
    mag = math.hypot(nx, ny)
    if mag < 1e-9:
        return (vx, vy)
    ux, uy = nx / mag, ny / mag
    dot = vx * ux + vy * uy
    if dot <= 0.0:
        return (vx, vy)
    reduce_by = dot * (1.0 - scale)
    return (vx - ux * reduce_by, vy - uy * reduce_by)


class ManualClamper:
    """Clamps manual velocities near 3D NFZ walls, geofence boundary, AGL floor & ceiling.

    Invariant: ONLY dual-confirmed ESTOP motor-cut bypasses kinematic clamping.
    """

    def __init__(self, config: ManualClampConfig) -> None:
        self._cfg = config

    def clamp_velocity(
        self,
        cmd: VelocityCommand,
        *,
        position_enu_m: tuple[float, float],
        alt_amsl_m: float,
        ground_amsl_m: float,
        geofence: GeofenceEngine,
        estop_dual_confirmed: bool = False,
    ) -> VelocityCommand:
        if estop_dual_confirmed and cmd.source == CommandSource.FAILSAFE:
            return cmd

        # Convert velocity into WORLD_ENU for Shapely metric projection
        if cmd.frame_id == CoordinateFrame.WORLD_NED:
            ve, vn, vu = ned_to_enu(cmd.vx_mps, cmd.vy_mps, cmd.vz_mps)
        elif cmd.frame_id == CoordinateFrame.WORLD_ENU:
            ve, vn, vu = cmd.vx_mps, cmd.vy_mps, cmd.vz_mps
        else:
            raise ValueError(f"ManualClamper requires world frame, got {cmd.frame_id.value}")

        pt = Point(position_enu_m[0], position_enu_m[1])
        poly = geofence.operating_polygon

        # 1. Operating fence boundary (handles convex, concave & hole rings via nearest point on boundary)
        b_dist = float(poly.boundary.distance(pt))
        inside = bool(poly.contains(pt) or poly.touches(pt))
        nearest_line_pt = poly.boundary.interpolate(poly.boundary.project(pt))
        if inside:
            # Normal pointing OUTWARD from interior toward nearest boundary
            nx = nearest_line_pt.x - pt.x
            ny = nearest_line_pt.y - pt.y
            scale = _smooth_scale(b_dist, self._cfg.hard_buffer_m, self._cfg.soft_buffer_m)
            ve, vn = _remove_component(ve, vn, nx, ny, scale)
        else:
            # Outside fence -> disallow moving further away from boundary
            nx = pt.x - nearest_line_pt.x
            ny = pt.y - nearest_line_pt.y
            ve, vn = _remove_component(ve, vn, nx, ny, 0.0)

        # 2. 3D NFZ prism walls intersecting current altitude band
        for z in geofence.zones:
            if not (z.min_alt_amsl_m <= alt_amsl_m <= z.max_alt_amsl_m):
                continue
            d_nfz = float(z.polygon_enu.distance(pt))
            z_nearest = z.polygon_enu.boundary.interpolate(z.polygon_enu.boundary.project(pt))
            if z.polygon_enu.contains(pt):
                scale = 0.0
                nx = pt.x - z_nearest.x
                ny = pt.y - z_nearest.y
            else:
                scale = _smooth_scale(d_nfz, self._cfg.hard_buffer_m, self._cfg.soft_buffer_m)
                nx = z_nearest.x - pt.x
                ny = z_nearest.y - pt.y
            ve, vn = _remove_component(ve, vn, nx, ny, scale)

        # 3. AGL terrain floor & airspace ceiling vertical smooth clamp
        agl = alt_amsl_m - ground_amsl_m
        if vu < 0.0:
            floor_scale = _smooth_scale(
                agl - self._cfg.min_safe_alt_agl_m, 0.0, max(0.5, self._cfg.soft_buffer_m * 0.5)
            )
            vu *= floor_scale
        elif vu > 0.0:
            ceil_scale = _smooth_scale(
                self._cfg.max_alt_agl_m - agl, 0.0, max(0.5, self._cfg.soft_buffer_m * 0.5)
            )
            vu *= ceil_scale

        # Convert back to command's exact original frame
        if cmd.frame_id == CoordinateFrame.WORLD_NED:
            out_x, out_y, out_z = enu_to_ned(ve, vn, vu)
        else:
            out_x, out_y, out_z = ve, vn, vu
        return cmd.model_copy(update={"vx_mps": out_x, "vy_mps": out_y, "vz_mps": out_z})


@dataclass(frozen=True)
class RthPath:
    waypoints_enu_m: tuple[tuple[float, float, float], ...]
    strategy: str
    total_length_m: float


class NfzAwareRthPlanner:
    """Lightweight grid A* NFZ- & obstacle-aware RTH planner (never flies blind straight-line)."""

    def __init__(self, config: ManualClampConfig) -> None:
        self._cfg = config

    def _blocked_at_alt(
        self, zones: Sequence[AirspaceZone], alt_amsl_m: float, buffer_m: float
    ) -> list[AirspaceZone]:
        return [z for z in zones if z.min_alt_amsl_m <= alt_amsl_m <= z.max_alt_amsl_m and buffer_m >= 0.0]

    def _segment_clear(
        self,
        p1: tuple[float, float],
        p2: tuple[float, float],
        active_zones: Sequence[AirspaceZone],
    ) -> bool:
        seg = LineString([p1, p2])
        for z in active_zones:
            if z.polygon_enu.buffer(self._cfg.hard_buffer_m).intersects(seg):
                return False
        return True

    def plan_path(
        self,
        *,
        start_enu_m: tuple[float, float],
        home_enu_m: tuple[float, float],
        start_alt_amsl_m: float,
        safe_rth_alt_amsl_m: float,
        geofence: GeofenceEngine,
        extra_obstacles_enu: Sequence[AirspaceZone] = (),
    ) -> RthPath:
        all_zones = (*geofence.zones, *extra_obstacles_enu)
        cruise_alt = max(start_alt_amsl_m, safe_rth_alt_amsl_m)
        active = self._blocked_at_alt(all_zones, cruise_alt, self._cfg.hard_buffer_m)

        if self._segment_clear(start_enu_m, home_enu_m, active):
            length = math.hypot(home_enu_m[0] - start_enu_m[0], home_enu_m[1] - start_enu_m[1]) + abs(
                cruise_alt - start_alt_amsl_m
            )
            wps = (
                (start_enu_m[0], start_enu_m[1], cruise_alt),
                (home_enu_m[0], home_enu_m[1], cruise_alt),
            )
            strategy = "direct_climb_clear" if cruise_alt > start_alt_amsl_m else "direct_clear"
            return RthPath(waypoints_enu_m=wps, strategy=strategy, total_length_m=length)

        # 2D 8-connected grid A* in ENU metric plane around blocking NFZ/building prisms
        res = self._cfg.grid_resolution_m
        buf_geoms = [z.polygon_enu.buffer(self._cfg.hard_buffer_m) for z in active]

        def to_cell(p: tuple[float, float]) -> tuple[int, int]:
            return (round(p[0] / res), round(p[1] / res))

        def to_xy(c: tuple[int, int]) -> tuple[float, float]:
            return (c[0] * res, c[1] * res)

        def is_free(c: tuple[int, int]) -> bool:
            pt = Point(*to_xy(c))
            return all(not g.contains(pt) for g in buf_geoms)

        start_c = to_cell(start_enu_m)
        goal_c = to_cell(home_enu_m)
        heap: list[tuple[float, float, tuple[int, int]]] = [(0.0, 0.0, start_c)]
        came_from: dict[tuple[int, int], tuple[int, int]] = {}
        g_score: dict[tuple[int, int], float] = {start_c: 0.0}
        dirs = [
            (1, 0, 1.0),
            (-1, 0, 1.0),
            (0, 1, 1.0),
            (0, -1, 1.0),
            (1, 1, math.sqrt(2.0)),
            (1, -1, math.sqrt(2.0)),
            (-1, 1, math.sqrt(2.0)),
            (-1, -1, math.sqrt(2.0)),
        ]
        found = False
        expansions = 0
        while heap and expansions < self._cfg.max_grid_expansions:
            _, g, cur = heapq.heappop(heap)
            expansions += 1
            if cur == goal_c:
                found = True
                break
            if g > g_score.get(cur, math.inf):
                continue
            for dx, dy, step_cost in dirs:
                nxt = (cur[0] + dx, cur[1] + dy)
                if nxt != goal_c and not is_free(nxt):
                    continue
                ng = g + step_cost * res
                if ng < g_score.get(nxt, math.inf):
                    g_score[nxt] = ng
                    came_from[nxt] = cur
                    h = math.hypot((goal_c[0] - nxt[0]) * res, (goal_c[1] - nxt[1]) * res)
                    heapq.heappush(heap, (ng + h, ng, nxt))

        if not found:
            raise RuntimeError("No collision-free NFZ-aware RTH path found within grid expansion limit")

        cells: list[tuple[int, int]] = [goal_c]
        cur = goal_c
        while cur in came_from:
            cur = came_from[cur]
            cells.append(cur)
        cells.reverse()

        pts_xy = [start_enu_m, *(to_xy(c) for c in cells[1:-1]), home_enu_m]
        wps_3d = tuple((p[0], p[1], cruise_alt) for p in pts_xy)
        total_len = sum(
            math.hypot(pts_xy[i + 1][0] - pts_xy[i][0], pts_xy[i + 1][1] - pts_xy[i][1])
            for i in range(len(pts_xy) - 1)
        ) + abs(cruise_alt - start_alt_amsl_m)
        return RthPath(waypoints_enu_m=wps_3d, strategy="astar_nfz_detour", total_length_m=total_len)
