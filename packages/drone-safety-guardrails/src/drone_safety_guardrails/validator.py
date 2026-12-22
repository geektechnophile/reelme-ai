"""Kinematic envelope, AGL/DEM terrain & unified energy GuardrailValidator (S5-T2)."""

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass

from drone_contracts.enums import GuardrailStatus, ViolationSeverity
from drone_contracts.skills import (
    ClimbRevealParams,
    DollyPullbackParams,
    FlightPlan,
    FlightSkillCall,
    FollowBehindParams,
    GuardrailDecision,
    OrbitSubjectParams,
    ReturnToHomeParams,
)
from drone_contracts.telemetry import SafetyProfile, Violation
from drone_failsafe_monitor.energy_model import EnergyModelParams, compute_rth_energy_wh
from drone_safety_guardrails.geofence import AirspaceCache, GeofenceEngine


class DemProvider(ABC):
    """Ground elevation AMSL lookup in local metric ENU coordinates."""

    @abstractmethod
    def ground_amsl_m(self, east_m: float, north_m: float) -> float: ...


class ConstantDem(DemProvider):
    def __init__(self, elevation_amsl_m: float) -> None:
        self._elev = elevation_amsl_m

    def ground_amsl_m(self, east_m: float, north_m: float) -> float:
        _ = (east_m, north_m)
        return self._elev


class SlopedPlaneDem(DemProvider):
    """Analytic sloped-terrain DEM for deterministic hillside AGL safety tests."""

    def __init__(self, origin_amsl_m: float, slope_east: float, slope_north: float) -> None:
        self._origin = origin_amsl_m
        self._se = slope_east
        self._sn = slope_north

    def ground_amsl_m(self, east_m: float, north_m: float) -> float:
        return self._origin + self._se * east_m + self._sn * north_m


@dataclass(frozen=True)
class ValidatorConfig:
    """Explicit validator parameters (zero hardcoded flight thresholds)."""

    expected_policy_hash: str
    energy_params: EnergyModelParams
    aircraft_mass_kg: float
    max_excess_thrust_n: float
    gravity_mps2: float
    reaction_time_s: float
    sensor_lookahead_m: float
    airspace_ceiling_agl_m: float
    safe_rth_alt_agl_m: float
    step_power_multiplier: float


@dataclass(frozen=True)
class AircraftState:
    position_enu_m: tuple[float, float, float]
    alt_amsl_m: float
    agl_rangefinder_m: float | None
    wind_ned_mps: tuple[float, float]
    battery_remaining_wh: float
    battery_soh_pct: float
    battery_temp_c: float
    battery_cell_voltages_v: tuple[float, ...]
    home_enu_m: tuple[float, float]
    home_amsl_m: float
    now_utc_ns: int


def max_braking_decel_mps2(
    *, mass_kg: float, max_excess_thrust_n: float, max_tilt_deg: float, gravity_mps2: float
) -> float:
    tilt_decel = gravity_mps2 * math.tan(math.radians(min(70.0, max_tilt_deg)))
    thrust_decel = max_excess_thrust_n / max(0.05, mass_kg)
    return max(0.5, min(tilt_decel, thrust_decel))


def braking_distance_m(
    *,
    v_ground_mps: float,
    v_tailwind_mps: float,
    decel_mps2: float,
    reaction_time_s: float,
) -> float:
    v_eff = max(0.0, v_ground_mps + max(0.0, v_tailwind_mps))
    return (v_eff * v_eff) / (2.0 * max(0.1, decel_mps2)) + v_eff * max(0.0, reaction_time_s)


def solve_max_safe_speed_mps(
    *,
    lookahead_m: float,
    v_tailwind_mps: float,
    decel_mps2: float,
    reaction_time_s: float,
) -> float:
    """Invert d_stop(v) <= lookahead_m to obtain exact maximum safe ground speed."""
    if lookahead_m <= 0.0:
        return 0.0
    a = max(0.1, decel_mps2)
    t_r = max(0.0, reaction_time_s)
    disc = (a * t_r) ** 2 + 2.0 * a * lookahead_m
    v_eff_max = -a * t_r + math.sqrt(disc)
    return max(0.0, v_eff_max - max(0.0, v_tailwind_mps))


def _effective_agl_m(
    state: AircraftState, dem: DemProvider, east_m: float, north_m: float, alt_amsl_m: float
) -> float:
    dem_agl = alt_amsl_m - dem.ground_amsl_m(east_m, north_m)
    if state.agl_rangefinder_m is not None:
        return min(dem_agl, state.agl_rangefinder_m)
    return dem_agl


def _estimate_step_drain_wh(step: FlightSkillCall, params: EnergyModelParams, mult: float) -> float:
    return params.hover_power_w * mult * (step.duration_s / 3600.0)


def _clamp_step_altitude(
    step: FlightSkillCall, min_alt: float, max_alt: float, violations: list[Violation]
) -> tuple[FlightSkillCall, bool]:
    clamped = False
    p = step.params
    if isinstance(p, FollowBehindParams):
        new_alt = min(max_alt, max(min_alt, p.altitude_agl_m))
        if new_alt != p.altitude_agl_m:
            clamped = True
            violations.append(
                Violation(
                    code="ALTITUDE_CLAMPED",
                    severity=ViolationSeverity.CLAMPED,
                    field_path=f"{step.step_id}.params.altitude_agl_m",
                    requested_value=f"{p.altitude_agl_m:.2f} m",
                    enforced_value=f"{new_alt:.2f} m",
                    layer=2,
                    message=f"Clamped altitude from {p.altitude_agl_m:.2f} m to safe AGL [{min_alt:.2f}, {max_alt:.2f}] m.",
                )
            )
            step = step.model_copy(update={"params": p.model_copy(update={"altitude_agl_m": new_alt})})
    elif isinstance(p, ClimbRevealParams):
        new_alt = min(max_alt, max(min_alt, p.target_altitude_agl_m))
        if new_alt != p.target_altitude_agl_m:
            clamped = True
            violations.append(
                Violation(
                    code="ALTITUDE_CLAMPED",
                    severity=ViolationSeverity.CLAMPED,
                    field_path=f"{step.step_id}.params.target_altitude_agl_m",
                    requested_value=f"{p.target_altitude_agl_m:.2f} m",
                    enforced_value=f"{new_alt:.2f} m",
                    layer=2,
                    message=f"Clamped climb reveal altitude from {p.target_altitude_agl_m:.2f} m to {new_alt:.2f} m AGL.",
                )
            )
            step = step.model_copy(update={"params": p.model_copy(update={"target_altitude_agl_m": new_alt})})
    elif isinstance(p, DollyPullbackParams):
        new_alt = min(max_alt, max(min_alt, p.end_altitude_agl_m))
        if new_alt != p.end_altitude_agl_m:
            clamped = True
            violations.append(
                Violation(
                    code="ALTITUDE_CLAMPED",
                    severity=ViolationSeverity.CLAMPED,
                    field_path=f"{step.step_id}.params.end_altitude_agl_m",
                    requested_value=f"{p.end_altitude_agl_m:.2f} m",
                    enforced_value=f"{new_alt:.2f} m",
                    layer=2,
                    message=f"Clamped dolly end altitude from {p.end_altitude_agl_m:.2f} m to {new_alt:.2f} m AGL.",
                )
            )
            step = step.model_copy(update={"params": p.model_copy(update={"end_altitude_agl_m": new_alt})})
    elif isinstance(p, ReturnToHomeParams):
        new_alt = min(max_alt, max(min_alt, p.safe_rth_alt_agl_m))
        if new_alt != p.safe_rth_alt_agl_m:
            clamped = True
            violations.append(
                Violation(
                    code="ALTITUDE_CLAMPED",
                    severity=ViolationSeverity.CLAMPED,
                    field_path=f"{step.step_id}.params.safe_rth_alt_agl_m",
                    requested_value=f"{p.safe_rth_alt_agl_m:.2f} m",
                    enforced_value=f"{new_alt:.2f} m",
                    layer=2,
                    message=f"Clamped RTH altitude from {p.safe_rth_alt_agl_m:.2f} m to {new_alt:.2f} m AGL.",
                )
            )
            step = step.model_copy(update={"params": p.model_copy(update={"safe_rth_alt_agl_m": new_alt})})
    elif isinstance(p, OrbitSubjectParams) and p.radius_m < 1.0:
        clamped = True
        violations.append(
            Violation(
                code="RADIUS_CLAMPED",
                severity=ViolationSeverity.CLAMPED,
                field_path=f"{step.step_id}.params.radius_m",
                requested_value=f"{p.radius_m:.2f} m",
                enforced_value="1.00 m",
                layer=2,
                message="Clamped orbit radius to minimum 1.00 m.",
            )
        )
        step = step.model_copy(update={"params": p.model_copy(update={"radius_m": 1.0})})
    return step, clamped


class GuardrailValidator:
    """Deterministic backstop sharing Sprint 3's exact energy_model.py (zero discrepancy)."""

    def __init__(self, config: ValidatorConfig) -> None:
        self._cfg = config

    def validate_plan(
        self,
        plan: FlightPlan,
        state: AircraftState,
        policy: SafetyProfile,
        dem: DemProvider,
        *,
        airspace_cache: AirspaceCache | None = None,
        geofence: GeofenceEngine | None = None,
        waiver_layer_present: bool = False,
    ) -> GuardrailDecision:
        violations: list[Violation] = []
        blocking = False
        clamped = False

        # 0. Policy hash integrity check
        if plan.policy_hash != self._cfg.expected_policy_hash:
            blocking = True
            violations.append(
                Violation(
                    code="POLICY_HASH_MISMATCH",
                    severity=ViolationSeverity.BLOCKING,
                    field_path="policy_hash",
                    requested_value=plan.policy_hash,
                    enforced_value=self._cfg.expected_policy_hash,
                    layer=1,
                    message="Plan policy_hash does not match active signed policy; plan rejected.",
                )
            )

        # 1. Fail-closed signed airspace cache freshness
        if airspace_cache is not None and not airspace_cache.is_takeoff_allowed(state.now_utc_ns):
            stale = airspace_cache.stale_or_unsigned_providers(state.now_utc_ns)
            blocking = True
            violations.append(
                Violation(
                    code="AIRSPACE_CACHE_STALE",
                    severity=ViolationSeverity.BLOCKING,
                    field_path="airspace_cache",
                    requested_value=",".join(stale),
                    enforced_value="fresh signed feed required",
                    layer=1,
                    message=f"Airspace feed stale or unsigned ({', '.join(stale)}); failing closed.",
                )
            )

        # 2. Geofence, 3D NFZ, VLOS & crowd checks
        east_m, north_m, _ = state.position_enu_m
        effective_ceiling_agl = min(policy.max_alt_agl_m, self._cfg.airspace_ceiling_agl_m)
        if geofence is not None:
            gf = geofence.evaluate_point(
                east_m,
                north_m,
                state.alt_amsl_m,
                vlos_max_range_m=policy.vlos_max_range_m,
                allow_crowd_overflight=policy.allow_crowd_overflight,
                waiver_layer_present=waiver_layer_present,
            )
            if not gf.inside_operating_area:
                blocking = True
                violations.append(
                    Violation(
                        code="OUTSIDE_GEOFENCE",
                        severity=ViolationSeverity.BLOCKING,
                        field_path="state.position_enu_m",
                        requested_value=f"({east_m:.1f}, {north_m:.1f})",
                        enforced_value="inside operating polygon",
                        layer=2,
                        message="Aircraft is outside the permitted operating geofence.",
                    )
                )
            if not gf.within_vlos:
                blocking = True
                violations.append(
                    Violation(
                        code="VLOS_EXCEEDED",
                        severity=ViolationSeverity.BLOCKING,
                        field_path="state.position_enu_m",
                        requested_value=f">{policy.vlos_max_range_m:.1f} m",
                        enforced_value=f"<={policy.vlos_max_range_m:.1f} m",
                        layer=1,
                        message=f"Location exceeds VLOS max range ({policy.vlos_max_range_m:.0f} m).",
                    )
                )
            for z in gf.blocking_zones:
                blocking = True
                violations.append(
                    Violation(
                        code=f"NFZ_{z.kind}",
                        severity=ViolationSeverity.BLOCKING,
                        field_path="airspace.zones",
                        requested_value=z.zone_id,
                        enforced_value="avoid zone",
                        layer=1,
                        message=f"Position intersects restricted {z.kind} zone '{z.zone_id}'.",
                    )
                )
            for z in gf.crowd_zones:
                blocking = True
                violations.append(
                    Violation(
                        code="CROWD_DENSE_BLOCKED",
                        severity=ViolationSeverity.BLOCKING,
                        field_path="airspace.zones",
                        requested_value=z.zone_id,
                        enforced_value="waiver layer required",
                        layer=1,
                        message=f"Dense crowd overflight blocked in zone '{z.zone_id}'.",
                    )
                )
            if gf.yellow_ceiling_agl_m is not None:
                effective_ceiling_agl = min(effective_ceiling_agl, gf.yellow_ceiling_agl_m)

        # 3. Current terrain/rangefinder AGL floor check
        cur_agl = _effective_agl_m(state, dem, east_m, north_m, state.alt_amsl_m)
        if cur_agl < policy.min_safe_alt_agl_m:
            blocking = True
            violations.append(
                Violation(
                    code="TERRAIN_AGL_FLOOR_BREACH",
                    severity=ViolationSeverity.BLOCKING,
                    field_path="state.alt_amsl_m",
                    requested_value=f"{cur_agl:.2f} m AGL",
                    enforced_value=f">={policy.min_safe_alt_agl_m:.2f} m AGL",
                    layer=2,
                    message=f"Current terrain/DEM clearance ({cur_agl:.2f} m AGL) is below floor {policy.min_safe_alt_agl_m:.2f} m.",
                )
            )

        # 4. Wind- & mass-adjusted braking speed cap + altitude clamping per step
        decel = max_braking_decel_mps2(
            mass_kg=self._cfg.aircraft_mass_kg,
            max_excess_thrust_n=self._cfg.max_excess_thrust_n,
            max_tilt_deg=policy.max_tilt_deg,
            gravity_mps2=self._cfg.gravity_mps2,
        )
        wind_mag = math.hypot(state.wind_ned_mps[0], state.wind_ned_mps[1])
        braking_safe_mps = solve_max_safe_speed_mps(
            lookahead_m=self._cfg.sensor_lookahead_m,
            v_tailwind_mps=wind_mag,
            decel_mps2=decel,
            reaction_time_s=self._cfg.reaction_time_s,
        )
        max_allowed_speed = min(policy.max_speed_mps, braking_safe_mps)

        new_steps: list[FlightSkillCall] = []
        plan_drain_wh = 0.0
        for step in plan.steps:
            upd_step, alt_clamped = _clamp_step_altitude(
                step, policy.min_safe_alt_agl_m, effective_ceiling_agl, violations
            )
            clamped = clamped or alt_clamped
            if upd_step.max_speed_mps > max_allowed_speed:
                clamped = True
                violations.append(
                    Violation(
                        code="SPEED_CLAMPED_BRAKING",
                        severity=ViolationSeverity.CLAMPED,
                        field_path=f"{upd_step.step_id}.max_speed_mps",
                        requested_value=f"{upd_step.max_speed_mps:.2f} m/s",
                        enforced_value=f"{max_allowed_speed:.2f} m/s",
                        layer=2,
                        message=(
                            f"Clamped speed from {upd_step.max_speed_mps:.2f} to {max_allowed_speed:.2f} m/s "
                            f"(wind={wind_mag:.1f} m/s, lookahead={self._cfg.sensor_lookahead_m:.1f} m)."
                        ),
                    )
                )
                upd_step = upd_step.model_copy(update={"max_speed_mps": max(0.1, max_allowed_speed)})
            plan_drain_wh += _estimate_step_drain_wh(
                upd_step, self._cfg.energy_params, self._cfg.step_power_multiplier
            )
            new_steps.append(upd_step)

        # 5. Unified dynamic RTH energy model (exact Sprint 3 shared energy_model.py!)
        home_delta_ned = (state.home_enu_m[1] - north_m, state.home_enu_m[0] - east_m)
        rth_energy = compute_rth_energy_wh(
            current_alt_agl_m=max(0.0, cur_agl),
            rth_alt_agl_m=self._cfg.safe_rth_alt_agl_m,
            home_delta_ned_m=home_delta_ned,
            wind_ned_mps=state.wind_ned_mps,
            battery_soh_pct=state.battery_soh_pct,
            battery_temp_c=state.battery_temp_c,
            base_reserve_wh=policy.reserve_energy_wh,
            params=self._cfg.energy_params,
        )
        total_needed_wh = plan_drain_wh + rth_energy.e_needed_wh
        min_cell = min(state.battery_cell_voltages_v) if state.battery_cell_voltages_v else 0.0
        if min_cell < policy.min_cell_voltage_v:
            blocking = True
            violations.append(
                Violation(
                    code="CELL_VOLTAGE_BELOW_FLOOR",
                    severity=ViolationSeverity.BLOCKING,
                    field_path="state.battery_cell_voltages_v",
                    requested_value=f"{min_cell:.2f} V",
                    enforced_value=f">={policy.min_cell_voltage_v:.2f} V",
                    layer=2,
                    message=f"Minimum cell voltage ({min_cell:.2f} V) is below safety floor ({policy.min_cell_voltage_v:.2f} V).",
                )
            )
        if state.battery_remaining_wh < total_needed_wh:
            blocking = True
            violations.append(
                Violation(
                    code="INSUFFICIENT_ENERGY_FOR_PLAN_PLUS_RTH",
                    severity=ViolationSeverity.BLOCKING,
                    field_path="state.battery_remaining_wh",
                    requested_value=f"{state.battery_remaining_wh:.2f} Wh",
                    enforced_value=f">={total_needed_wh:.2f} Wh",
                    layer=2,
                    message=(
                        f"Battery ({state.battery_remaining_wh:.2f} Wh) is insufficient for plan "
                        f"({plan_drain_wh:.2f} Wh) + worst-case RTH reserve ({rth_energy.e_needed_wh:.2f} Wh)."
                    ),
                )
            )

        if blocking:
            summary = "; ".join(v.message for v in violations if v.severity == ViolationSeverity.BLOCKING)
            return GuardrailDecision(
                status=GuardrailStatus.REJECT,
                policy_hash=self._cfg.expected_policy_hash,
                original_plan=plan,
                approved_plan=None,
                violations=violations,
                energy_estimate_wh=total_needed_wh,
                rth_reserve_wh=rth_energy.e_needed_wh,
                user_message=f"Plan rejected for safety: {summary}",
                decided_utc_ns=state.now_utc_ns,
            )

        approved = plan.model_copy(update={"steps": new_steps})
        status = GuardrailStatus.CLAMP if clamped else GuardrailStatus.APPROVE
        msg = (
            "Plan approved as requested."
            if status == GuardrailStatus.APPROVE
            else "Plan clamped to stay within policy envelope: "
            + "; ".join(v.message for v in violations)
        )
        return GuardrailDecision(
            status=status,
            policy_hash=self._cfg.expected_policy_hash,
            original_plan=plan,
            approved_plan=approved,
            violations=violations,
            energy_estimate_wh=total_needed_wh,
            rth_reserve_wh=rth_energy.e_needed_wh,
            user_message=msg,
            decided_utc_ns=state.now_utc_ns,
        )
