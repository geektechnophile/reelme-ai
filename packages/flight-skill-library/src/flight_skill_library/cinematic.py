"""6 jerk-bounded MVP cinematic reel skills wired to SafetyProfile & NfzAwareRthPlanner (S6-T2)."""

import math

from drone_contracts.enums import CommandSource, CoordinateFrame
from drone_contracts.skills import (
    ClimbRevealParams,
    DollyPullbackParams,
    FollowBehindParams,
    HoldPositionParams,
    OrbitSubjectParams,
    ReturnToHomeParams,
)
from drone_contracts.telemetry import SafetyProfile, VelocityCommand
from drone_failsafe_monitor.energy_model import EnergyModelParams
from drone_safety_guardrails.geofence import GeofenceEngine
from drone_safety_guardrails.manual_clamp import NfzAwareRthPlanner
from flight_skill_library.base import BaseSkill, SkillContext


def _jerk_bound_step(
    prev: tuple[float, float, float],
    target: tuple[float, float, float],
    dt_s: float,
    max_accel_mps2: float,
) -> tuple[float, float, float]:
    max_dv = max(0.01, max_accel_mps2 * max(0.001, dt_s))
    dx, dy, dz = target[0] - prev[0], target[1] - prev[1], target[2] - prev[2]
    mag = math.sqrt(dx * dx + dy * dy + dz * dz)
    if mag <= max_dv:
        return target
    scale = max_dv / mag
    return (prev[0] + dx * scale, prev[1] + dy * scale, prev[2] + dz * scale)


def _clamp_horiz(vx: float, vy: float, limit: float) -> tuple[float, float]:
    mag = math.hypot(vx, vy)
    if mag <= limit or mag == 0.0:
        return (vx, vy)
    s = limit / mag
    return (vx * s, vy * s)


def _emit_cmd(
    ctx: SkillContext, vel_ned: tuple[float, float, float], yaw_rate_dps: float = 0.0
) -> VelocityCommand:
    return VelocityCommand(
        timestamp=ctx.now_timestamp,
        seq_num=ctx.seq_num,
        source=CommandSource.SKILL_RUNNER,
        priority=4,
        frame_id=CoordinateFrame.WORLD_NED,
        vx_mps=vel_ned[0],
        vy_mps=vel_ned[1],
        vz_mps=vel_ned[2],
        yaw_rate_dps=yaw_rate_dps,
        ttl_ms=ctx.policy.command_ttl_ms,
    )


class FollowBehindSkill(BaseSkill[FollowBehindParams]):
    skill_id = "follow_behind"
    skill_version = "1.0.0"
    params_model = FollowBehindParams

    def __init__(
        self, params: FollowBehindParams, *, duration_s: float, max_speed_mps: float, max_accel_mps2: float
    ) -> None:
        super().__init__(params, duration_s=duration_s, max_speed_mps=max_speed_mps)
        self._max_accel = max_accel_mps2

    def validate_params(self, policy: SafetyProfile) -> None:
        super().validate_params(policy)
        if not (policy.min_safe_alt_agl_m <= self.params.altitude_agl_m <= policy.max_alt_agl_m):
            raise ValueError("follow_behind altitude_agl_m outside policy envelope")

    def estimate_energy_wh(self, energy_params: EnergyModelParams, wind_ned_mps: tuple[float, float]) -> float:
        wind_pen = 1.0 + 0.03 * math.hypot(wind_ned_mps[0], wind_ned_mps[1])
        return energy_params.hover_power_w * wind_pen * (self._duration_s / 3600.0)

    def _compute_command(self, dt_s: float, ctx: SkillContext) -> VelocityCommand:
        desired_n = ctx.target_pos_ned_m[0] - self.params.distance_m
        desired_e = ctx.target_pos_ned_m[1]
        desired_d = ctx.target_pos_ned_m[2] - self.params.altitude_agl_m
        vx, vy = _clamp_horiz(
            desired_n - ctx.drone_pos_ned_m[0],
            desired_e - ctx.drone_pos_ned_m[1],
            min(self._max_speed_mps, ctx.policy.max_speed_mps),
        )
        vz = max(-ctx.policy.max_descent_rate_mps, min(ctx.policy.max_descent_rate_mps, desired_d - ctx.drone_pos_ned_m[2]))
        vel = _jerk_bound_step(self._prev_vel_ned, (vx, vy, vz), dt_s, self._max_accel)
        self._prev_vel_ned = vel
        return _emit_cmd(ctx, vel)


class OrbitSubjectSkill(BaseSkill[OrbitSubjectParams]):
    skill_id = "orbit_subject"
    skill_version = "1.0.0"
    params_model = OrbitSubjectParams

    def __init__(
        self, params: OrbitSubjectParams, *, duration_s: float, max_speed_mps: float, max_accel_mps2: float
    ) -> None:
        super().__init__(params, duration_s=duration_s, max_speed_mps=max_speed_mps)
        self._max_accel = max_accel_mps2

    def validate_params(self, policy: SafetyProfile) -> None:
        super().validate_params(policy)
        if self.params.radius_m < policy.min_clearance_m:
            raise ValueError("orbit_subject radius_m below policy.min_clearance_m")

    def estimate_energy_wh(self, energy_params: EnergyModelParams, wind_ned_mps: tuple[float, float]) -> float:
        wind_pen = 1.0 + 0.04 * math.hypot(wind_ned_mps[0], wind_ned_mps[1])
        return energy_params.hover_power_w * wind_pen * (self._duration_s / 3600.0)

    def _compute_command(self, dt_s: float, ctx: SkillContext) -> VelocityCommand:
        direction = 1.0 if self.params.direction == "right" else -1.0
        arc_len = math.radians(self.params.angle_deg) * self.params.radius_m
        tang_speed = min(self._max_speed_mps, ctx.policy.max_speed_mps, arc_len / max(1.0, self._duration_s))
        theta = direction * math.radians(self.params.angle_deg) * min(1.0, self._elapsed_s / self._duration_s)
        vn = -direction * tang_speed * math.sin(theta)
        ve = direction * tang_speed * math.cos(theta)
        vel = _jerk_bound_step(self._prev_vel_ned, (vn, ve, 0.0), dt_s, self._max_accel)
        self._prev_vel_ned = vel
        yaw_rate = math.degrees(tang_speed / max(1.0, self.params.radius_m)) * direction
        return _emit_cmd(ctx, vel, yaw_rate_dps=yaw_rate)


class ClimbRevealSkill(BaseSkill[ClimbRevealParams]):
    skill_id = "climb_reveal"
    skill_version = "1.0.0"
    params_model = ClimbRevealParams

    def __init__(
        self, params: ClimbRevealParams, *, duration_s: float, max_speed_mps: float, max_accel_mps2: float
    ) -> None:
        super().__init__(params, duration_s=duration_s, max_speed_mps=max_speed_mps)
        self._max_accel = max_accel_mps2

    def validate_params(self, policy: SafetyProfile) -> None:
        super().validate_params(policy)
        if self.params.target_altitude_agl_m > policy.max_alt_agl_m:
            raise ValueError("climb_reveal target_altitude_agl_m exceeds policy.max_alt_agl_m")

    def estimate_energy_wh(self, energy_params: EnergyModelParams, wind_ned_mps: tuple[float, float]) -> float:
        _ = wind_ned_mps
        return energy_params.hover_power_w * energy_params.climb_power_multiplier * (self._duration_s / 3600.0)

    def _compute_command(self, dt_s: float, ctx: SkillContext) -> VelocityCommand:
        target_d = -min(self.params.target_altitude_agl_m, ctx.policy.max_alt_agl_m)
        vz = max(-ctx.policy.max_descent_rate_mps, min(0.0, target_d - ctx.drone_pos_ned_m[2]))
        vx = -min(self._max_speed_mps, self.params.pullback_m / max(1.0, self._duration_s))
        vel = _jerk_bound_step(self._prev_vel_ned, (vx, 0.0, vz), dt_s, self._max_accel)
        self._prev_vel_ned = vel
        return _emit_cmd(ctx, vel)


class DollyPullbackSkill(BaseSkill[DollyPullbackParams]):
    skill_id = "dolly_pullback"
    skill_version = "1.0.0"
    params_model = DollyPullbackParams

    def __init__(
        self, params: DollyPullbackParams, *, duration_s: float, max_speed_mps: float, max_accel_mps2: float
    ) -> None:
        super().__init__(params, duration_s=duration_s, max_speed_mps=max_speed_mps)
        self._max_accel = max_accel_mps2

    def validate_params(self, policy: SafetyProfile) -> None:
        super().validate_params(policy)
        if self.params.end_altitude_agl_m > policy.max_alt_agl_m:
            raise ValueError("dolly_pullback end_altitude_agl_m exceeds policy.max_alt_agl_m")

    def estimate_energy_wh(self, energy_params: EnergyModelParams, wind_ned_mps: tuple[float, float]) -> float:
        _ = wind_ned_mps
        return energy_params.hover_power_w * 1.15 * (self._duration_s / 3600.0)

    def _compute_command(self, dt_s: float, ctx: SkillContext) -> VelocityCommand:
        if ctx.rear_clearance_m < ctx.policy.hard_stop_clearance_m:
            self._prev_vel_ned = (0.0, 0.0, 0.0)
            return _emit_cmd(ctx, (0.0, 0.0, 0.0))
        progress = min(1.0, self._elapsed_s / max(0.1, self._duration_s))
        ease = max(0.15, 1.0 - progress * progress)
        vx = -min(self._max_speed_mps, self.params.pullback_m / max(1.0, self._duration_s)) * ease
        vz = max(-ctx.policy.max_descent_rate_mps, min(ctx.policy.max_descent_rate_mps, (-self.params.end_altitude_agl_m - ctx.drone_pos_ned_m[2])))
        vel = _jerk_bound_step(self._prev_vel_ned, (vx, 0.0, vz), dt_s, self._max_accel)
        self._prev_vel_ned = vel
        return _emit_cmd(ctx, vel)


class HoldPositionSkill(BaseSkill[HoldPositionParams]):
    skill_id = "hold_position"
    skill_version = "1.0.0"
    params_model = HoldPositionParams

    def __init__(
        self, params: HoldPositionParams, *, duration_s: float, max_speed_mps: float, max_accel_mps2: float
    ) -> None:
        super().__init__(params, duration_s=duration_s, max_speed_mps=max_speed_mps)
        self._max_accel = max_accel_mps2

    def estimate_energy_wh(self, energy_params: EnergyModelParams, wind_ned_mps: tuple[float, float]) -> float:
        wind_pen = 1.0 + 0.03 * math.hypot(wind_ned_mps[0], wind_ned_mps[1])
        return energy_params.hover_power_w * wind_pen * (self._duration_s / 3600.0)

    def _compute_command(self, dt_s: float, ctx: SkillContext) -> VelocityCommand:
        vel = _jerk_bound_step(self._prev_vel_ned, (0.0, 0.0, 0.0), dt_s, self._max_accel)
        self._prev_vel_ned = vel
        return _emit_cmd(ctx, vel)


class ReturnToHomeSkill(BaseSkill[ReturnToHomeParams]):
    """Invokes Sprint 5's NfzAwareRthPlanner (never flies blind straight-line RTH)."""

    skill_id = "return_to_home"
    skill_version = "1.0.0"
    params_model = ReturnToHomeParams

    def __init__(
        self,
        params: ReturnToHomeParams,
        *,
        duration_s: float,
        max_speed_mps: float,
        max_accel_mps2: float,
        planner: NfzAwareRthPlanner,
        geofence: GeofenceEngine,
    ) -> None:
        super().__init__(params, duration_s=duration_s, max_speed_mps=max_speed_mps)
        self._max_accel = max_accel_mps2
        self._planner = planner
        self._geofence = geofence
        self._planned_waypoints_enu: tuple[tuple[float, float, float], ...] | None = None
        self._wp_idx = 0

    @property
    def planned_waypoints_enu(self) -> tuple[tuple[float, float, float], ...] | None:
        return self._planned_waypoints_enu

    def estimate_energy_wh(self, energy_params: EnergyModelParams, wind_ned_mps: tuple[float, float]) -> float:
        wind_pen = 1.0 + 0.05 * math.hypot(wind_ned_mps[0], wind_ned_mps[1])
        return energy_params.hover_power_w * wind_pen * (self._duration_s / 3600.0)

    def _compute_command(self, dt_s: float, ctx: SkillContext) -> VelocityCommand:
        cur_enu = (ctx.drone_pos_ned_m[1], ctx.drone_pos_ned_m[0])
        home_enu = (ctx.home_pos_ned_m[1], ctx.home_pos_ned_m[0])
        if self._planned_waypoints_enu is None:
            path = self._planner.plan_path(
                start_enu_m=cur_enu,
                home_enu_m=home_enu,
                start_alt_amsl_m=ctx.current_alt_amsl_m,
                safe_rth_alt_amsl_m=ctx.home_amsl_m + min(self.params.safe_rth_alt_agl_m, ctx.policy.max_alt_agl_m),
                geofence=self._geofence,
            )
            self._planned_waypoints_enu = path.waypoints_enu_m
            self._wp_idx = 1 if len(path.waypoints_enu_m) > 1 else 0

        wp = self._planned_waypoints_enu[self._wp_idx]
        # ENU -> NED delta
        dn = wp[1] - ctx.drone_pos_ned_m[0]
        de = wp[0] - ctx.drone_pos_ned_m[1]
        if math.hypot(dn, de) < 1.0 and self._wp_idx + 1 < len(self._planned_waypoints_enu):
            self._wp_idx += 1
            wp = self._planned_waypoints_enu[self._wp_idx]
            dn = wp[1] - ctx.drone_pos_ned_m[0]
            de = wp[0] - ctx.drone_pos_ned_m[1]
        vx, vy = _clamp_horiz(dn, de, min(self._max_speed_mps, ctx.policy.max_speed_mps))
        alt_err = ctx.current_alt_amsl_m - wp[2]
        vz = max(-ctx.policy.max_descent_rate_mps, min(ctx.policy.max_descent_rate_mps, alt_err))
        vel = _jerk_bound_step(self._prev_vel_ned, (vx, vy, vz), dt_s, self._max_accel)
        self._prev_vel_ned = vel
        return _emit_cmd(ctx, vel)


MVP_CINEMATIC_SKILL_IDS: frozenset[str] = frozenset(
    {
        "follow_behind",
        "orbit_subject",
        "climb_reveal",
        "dolly_pullback",
        "hold_position",
        "return_to_home",
    }
)
