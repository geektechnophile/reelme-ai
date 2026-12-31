"""Feature-flagged enterprise skills & 4D SwarmDeconflictionService (S6-T3, BR-32)."""

import math
from dataclasses import dataclass
from typing import Literal

from pydantic import Field

from drone_contracts.common import StrictModel
from drone_contracts.telemetry import AirspaceSlotReservation, SafetyProfile, VelocityCommand
from drone_failsafe_monitor.energy_model import EnergyModelParams
from flight_skill_library.base import BaseSkill, SkillContext
from flight_skill_library.cinematic import _emit_cmd, _jerk_bound_step

EntitlementTier = Literal["CREATOR_PRO", "ENTERPRISE"]


@dataclass(frozen=True)
class FeatureFlags:
    enterprise_skills: bool = False
    enterprise_fleet: bool = False

    @classmethod
    def for_tier(cls, tier: EntitlementTier) -> "FeatureFlags":
        if tier == "ENTERPRISE":
            return cls(enterprise_skills=True, enterprise_fleet=True)
        return cls(enterprise_skills=False, enterprise_fleet=False)


class FeatureDisabledError(PermissionError):
    """Raised when an enterprise-only skill or fleet feature is invoked under CREATOR_PRO."""


@dataclass(frozen=True)
class GridScanSpec:
    width_m: float
    length_m: float
    lane_spacing_m: float
    altitude_agl_m: float


@dataclass(frozen=True)
class HelicalInspectSpec:
    center_enu_m: tuple[float, float]
    radius_m: float
    start_alt_agl_m: float
    end_alt_agl_m: float
    turns: int


def build_grid_scan_waypoints(spec: GridScanSpec, flags: FeatureFlags) -> tuple[tuple[float, float, float], ...]:
    if not flags.enterprise_skills:
        raise FeatureDisabledError("grid_scan requires enterprise_skills feature flag")
    lanes = max(1, int(spec.width_m / max(1.0, spec.lane_spacing_m)) + 1)
    wps: list[tuple[float, float, float]] = []
    for i in range(lanes):
        x = i * spec.lane_spacing_m
        y0, y1 = (0.0, spec.length_m) if i % 2 == 0 else (spec.length_m, 0.0)
        wps.append((x, y0, spec.altitude_agl_m))
        wps.append((x, y1, spec.altitude_agl_m))
    return tuple(wps)


def build_helical_inspect_spec(spec: HelicalInspectSpec, flags: FeatureFlags) -> HelicalInspectSpec:
    if not flags.enterprise_skills:
        raise FeatureDisabledError("helical_inspect requires enterprise_skills feature flag")
    return spec


def _overlaps_4d(a: AirspaceSlotReservation, b: AirspaceSlotReservation) -> bool:
    if a.frame_id != b.frame_id:
        raise ValueError("Cannot compare 4D reservations across different coordinate frames")
    time_hit = a.start_utc_ns < b.end_utc_ns and b.start_utc_ns < a.end_utc_ns
    if not time_hit:
        return False
    x_hit = a.min_x_m < b.max_x_m and b.min_x_m < a.max_x_m
    y_hit = a.min_y_m < b.max_y_m and b.min_y_m < a.max_y_m
    z_hit = a.min_z_m < b.max_z_m and b.min_z_m < a.max_z_m
    return x_hit and y_hit and z_hit


class SwarmDeconflictionService:
    """Non-overlapping 4D (x, y, z, t) airspace slot reservation manager (enterprise_fleet)."""

    def __init__(self, flags: FeatureFlags) -> None:
        self._flags = flags
        self._reservations: dict[str, AirspaceSlotReservation] = {}

    def _require_enabled(self) -> None:
        if not self._flags.enterprise_fleet:
            raise FeatureDisabledError("SwarmDeconflictionService requires enterprise_fleet feature flag")

    def reserve(self, slot: AirspaceSlotReservation) -> AirspaceSlotReservation:
        self._require_enabled()
        for existing in self._reservations.values():
            if existing.reservation_id != slot.reservation_id and _overlaps_4d(existing, slot):
                raise ValueError(
                    f"4D airspace conflict between '{slot.reservation_id}' and '{existing.reservation_id}'"
                )
        self._reservations[slot.reservation_id] = slot
        return slot

    def release(self, reservation_id: str) -> None:
        self._require_enabled()
        self._reservations.pop(reservation_id, None)

    def active_reservations(self) -> tuple[AirspaceSlotReservation, ...]:
        self._require_enabled()
        return tuple(self._reservations.values())


# ---------------------------------------------------------------------------
# Real enterprise skills (misalignment #12)
# ---------------------------------------------------------------------------
# Before this section "enterprise skills" were *constructs*: a waypoint builder and a
# pass-through `build_helical_inspect_spec` that returned its own input. Nothing implemented
# `BaseSkill`, so the registry could not run them and the skill runner had no enterprise
# manoeuvre at all. These two classes execute real trajectories through the same
# `BaseSkill.step()` contract as the cinematic pack — same jerk bound, same telemetry,
# same bookmark/abort semantics — behind the enterprise feature flag.

class GridScanParams(StrictModel):
    """Lawnmower survey parameters (metres, AGL, and the requested cruise speed)."""

    width_m: float = Field(gt=0, le=500, description="Survey strip width")
    length_m: float = Field(gt=0, le=500, description="Survey strip length")
    lane_spacing_m: float = Field(gt=1, le=50, description="Lane spacing (>= 1 m)")
    altitude_agl_m: float = Field(gt=0, le=120)
    speed_mps: float = Field(gt=0, le=15)


class HelicalInspectParams(StrictModel):
    """Orbiting inspection around a structure, climbing from start to end altitude."""

    center_north_m: float
    center_east_m: float
    radius_m: float = Field(gt=1, le=50)
    start_alt_agl_m: float = Field(gt=0, le=120)
    end_alt_agl_m: float = Field(gt=0, le=120)
    turns: int = Field(ge=1, le=20)


class GridScanSkill(BaseSkill[GridScanParams]):
    """Execute the waypoint grid from :func:`build_grid_scan_waypoints`, lane by lane."""

    skill_id = "grid_scan"
    skill_version = "1.0.0"
    params_model = GridScanParams

    def __init__(
        self,
        params: GridScanParams,
        *,
        duration_s: float,
        max_speed_mps: float,
        max_accel_mps2: float,
        flags: FeatureFlags,
    ) -> None:
        if not flags.enterprise_skills:
            raise FeatureDisabledError("grid_scan requires enterprise_skills feature flag")
        super().__init__(params, duration_s=duration_s, max_speed_mps=max_speed_mps)
        self._max_accel = max_accel_mps2
        self._waypoints = build_grid_scan_waypoints(
            GridScanSpec(
                width_m=params.width_m,
                length_m=params.length_m,
                lane_spacing_m=params.lane_spacing_m,
                altitude_agl_m=params.altitude_agl_m,
            ),
            flags,
        )
        self._index = 0

    @property
    def waypoint_count(self) -> int:
        return len(self._waypoints)

    def validate_params(self, policy: SafetyProfile) -> None:
        super().validate_params(policy)
        if not policy.min_safe_alt_agl_m <= self.params.altitude_agl_m <= policy.max_alt_agl_m:
            raise ValueError("grid_scan altitude_agl_m outside the policy envelope")
        if self.params.speed_mps > self._max_speed_mps:
            raise ValueError("grid_scan speed_mps exceeds the skill's max_speed_mps")

    def estimate_energy_wh(
        self, energy_params: EnergyModelParams, wind_ned_mps: tuple[float, float]
    ) -> float:
        wind_penalty = 1.0 + 0.03 * math.hypot(wind_ned_mps[0], wind_ned_mps[1])
        lanes = max(1, self._index or self.waypoint_count // 2)
        distance_m = lanes * self.params.length_m * 2.0
        cruise_wh = (distance_m / max(0.1, self.params.speed_mps)) * energy_params.hover_power_w / 3600.0
        return cruise_wh * wind_penalty

    def _compute_command(self, dt_s: float, ctx: SkillContext) -> VelocityCommand:
        if self._index >= len(self._waypoints):
            self._prev_vel_ned = (0.0, 0.0, 0.0)
            return _emit_cmd(ctx, (0.0, 0.0, 0.0))
        target_n, target_e, _target_d_agl = self._waypoints[self._index]
        # Waypoints are local ENU offsets (north=x, east=y); NED altitude is negative-up.
        desired = (
            target_n - ctx.drone_pos_ned_m[0],
            target_e - ctx.drone_pos_ned_m[1],
            -(self.params.altitude_agl_m) - ctx.drone_pos_ned_m[2],
        )
        distance = math.sqrt(sum(component * component for component in desired))
        if distance < 1.0:
            self._index += 1
            return _emit_cmd(ctx, self._prev_vel_ned)
        scale = min(self.params.speed_mps, distance / max(0.05, dt_s)) / max(distance, 1e-6)
        clamped = (desired[0] * scale, desired[1] * scale, desired[2] * scale)
        vel = _jerk_bound_step(self._prev_vel_ned, clamped, dt_s, self._max_accel)
        self._prev_vel_ned = vel
        return _emit_cmd(ctx, vel)


class HelicalInspectSkill(BaseSkill[HelicalInspectParams]):
    """Orbit a structure while climbing — the inspection primitive that was only a struct."""

    skill_id = "helical_inspect"
    skill_version = "1.0.0"
    params_model = HelicalInspectParams

    def __init__(
        self,
        params: HelicalInspectParams,
        *,
        duration_s: float,
        max_speed_mps: float,
        max_accel_mps2: float,
        flags: FeatureFlags,
    ) -> None:
        if not flags.enterprise_skills:
            raise FeatureDisabledError("helical_inspect requires enterprise_skills feature flag")
        super().__init__(params, duration_s=duration_s, max_speed_mps=max_speed_mps)
        self._max_accel = max_accel_mps2
        build_helical_inspect_spec(
            HelicalInspectSpec(
                center_enu_m=(params.center_north_m, params.center_east_m),
                radius_m=params.radius_m,
                start_alt_agl_m=params.start_alt_agl_m,
                end_alt_agl_m=params.end_alt_agl_m,
                turns=params.turns,
            ),
            flags,
        )

    def validate_params(self, policy: SafetyProfile) -> None:
        super().validate_params(policy)
        for label, altitude in (
            ("start_alt_agl_m", self.params.start_alt_agl_m),
            ("end_alt_agl_m", self.params.end_alt_agl_m),
        ):
            if not policy.min_safe_alt_agl_m <= altitude <= policy.max_alt_agl_m:
                raise ValueError(f"helical_inspect {label} outside the policy envelope")

    def estimate_energy_wh(
        self, energy_params: EnergyModelParams, wind_ned_mps: tuple[float, float]
    ) -> float:
        wind_penalty = 1.0 + 0.03 * math.hypot(wind_ned_mps[0], wind_ned_mps[1])
        climb_gain = max(0.0, self.params.end_alt_agl_m - self.params.start_alt_agl_m)
        climb_wh = (
            climb_gain
            * energy_params.climb_power_multiplier
            * energy_params.hover_power_w
            / (energy_params.climb_speed_mps * 3600.0)
        )
        return (energy_params.hover_power_w * (self._duration_s / 3600.0) + climb_wh) * wind_penalty

    def _compute_command(self, dt_s: float, ctx: SkillContext) -> VelocityCommand:
        progress = min(1.0, self._elapsed_s / max(0.1, self._duration_s))
        theta = 2.0 * math.pi * self.params.turns * progress
        radius = self.params.radius_m
        tangent_speed = min(
            self._max_speed_mps,
            2.0 * math.pi * radius * self.params.turns / max(0.1, self._duration_s),
        )
        target_n = self.params.center_north_m + radius * math.cos(theta)
        target_e = self.params.center_east_m + radius * math.sin(theta)
        altitude = self.params.start_alt_agl_m + (
            self.params.end_alt_agl_m - self.params.start_alt_agl_m
        ) * progress
        desired = (
            target_n - ctx.drone_pos_ned_m[0],
            target_e - ctx.drone_pos_ned_m[1],
            -altitude - ctx.drone_pos_ned_m[2],
        )
        norm = max(1e-6, math.sqrt(sum(component * component for component in desired)))
        scale = min(tangent_speed, norm / max(0.05, dt_s)) / norm
        clamped = (desired[0] * scale, desired[1] * scale, desired[2] * scale)
        vel = _jerk_bound_step(self._prev_vel_ned, clamped, dt_s, self._max_accel)
        self._prev_vel_ned = vel
        yaw_rate = math.degrees(tangent_speed / max(1.0, radius))
        return _emit_cmd(ctx, vel, yaw_rate_dps=yaw_rate)
