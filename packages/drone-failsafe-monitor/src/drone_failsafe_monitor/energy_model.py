"""Single shared dynamic Wh RTH energy feasibility model (consumed by FailsafeMonitor & Guardrails)."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class EnergyModelParams:
    """Physics parameters loaded from airframe profile YAML (zero magic numbers in logic)."""

    mass_kg: float
    hover_power_w: float
    cruise_speed_mps: float
    climb_speed_mps: float
    descent_speed_mps: float
    climb_power_multiplier: float
    descent_power_multiplier: float
    propulsion_efficiency: float
    cold_temp_threshold_c: float
    cold_temp_penalty_per_c: float
    warn_margin_wh: float


@dataclass(frozen=True)
class EnergyEstimate:
    e_climb_wh: float
    e_cruise_wh: float
    e_descend_wh: float
    e_reserve_wh: float
    e_needed_wh: float
    warn_threshold_wh: float


def compute_rth_energy_wh(
    *,
    current_alt_agl_m: float,
    rth_alt_agl_m: float,
    home_delta_ned_m: tuple[float, float],
    wind_ned_mps: tuple[float, float] | None,
    battery_soh_pct: float,
    battery_temp_c: float,
    base_reserve_wh: float,
    params: EnergyModelParams,
) -> EnergyEstimate:
    """Compute exact Wh needed to climb -> cruise home against wind -> descend -> keep reserve."""
    # 1. Climb to safe RTH altitude
    climb_m = max(0.0, rth_alt_agl_m - current_alt_agl_m)
    climb_time_h = (climb_m / max(0.5, params.climb_speed_mps)) / 3600.0
    e_climb_wh = params.hover_power_w * params.climb_power_multiplier * climb_time_h

    # 2. Horizontal return cruise adjusted for headwind/tailwind vector along home vector
    dn, de = home_delta_ned_m
    dist_m = math.hypot(dn, de)
    if dist_m > 1e-6:
        ux, uy = dn / dist_m, de / dist_m
        wn, we = wind_ned_mps or (0.0, 0.0)
        # Wind blowing along home direction is tailwind (+), opposing home is headwind (-)
        wind_along = wn * ux + we * uy
        ground_speed_mps = max(1.0, params.cruise_speed_mps + wind_along)
        cruise_time_h = (dist_m / ground_speed_mps) / 3600.0
        # Airspeed drag penalty scales when fighting a headwind
        headwind_factor = 1.0 + max(0.0, -wind_along) / max(1.0, params.cruise_speed_mps)
        e_cruise_wh = (
            params.hover_power_w
            * (1.0 + 0.15 * headwind_factor)
            * cruise_time_h
            / max(0.3, params.propulsion_efficiency)
        )
    else:
        e_cruise_wh = 0.0

    # 3. Controlled descent from max(current, rth) to 0 m AGL
    descend_m = max(current_alt_agl_m, rth_alt_agl_m)
    descend_time_h = (descend_m / max(0.5, params.descent_speed_mps)) / 3600.0
    e_descend_wh = params.hover_power_w * params.descent_power_multiplier * descend_time_h

    # 4. Reserve adjusted for SoH degradation and cold-battery capacity drop
    soh_factor = 100.0 / max(50.0, min(100.0, battery_soh_pct))
    cold_deg = max(0.0, params.cold_temp_threshold_c - battery_temp_c)
    temp_factor = 1.0 + cold_deg * params.cold_temp_penalty_per_c
    e_reserve_wh = base_reserve_wh * soh_factor * temp_factor

    e_needed_wh = e_climb_wh + e_cruise_wh + e_descend_wh + e_reserve_wh
    return EnergyEstimate(
        e_climb_wh=e_climb_wh,
        e_cruise_wh=e_cruise_wh,
        e_descend_wh=e_descend_wh,
        e_reserve_wh=e_reserve_wh,
        e_needed_wh=e_needed_wh,
        warn_threshold_wh=e_needed_wh + params.warn_margin_wh,
    )
