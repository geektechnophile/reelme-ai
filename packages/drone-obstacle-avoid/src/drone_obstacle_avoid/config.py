"""Config loader binding obstacle avoidance parameters strictly to signed SafetyProfile."""

from pydantic import BaseModel, ConfigDict, Field

from drone_contracts.telemetry import SafetyProfile


class AvoidanceConfig(BaseModel):
    """Runtime parameters derived from SafetyProfile (zero hard-coded flight limits)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    min_clearance_m: float = Field(gt=0.0)
    hard_stop_clearance_m: float = Field(gt=0.0)
    max_speed_mps: float = Field(gt=0.0)
    thin_wire_range_m: float = Field(default=6.0, gt=0.0)
    thin_wire_inflation_m: float = Field(default=0.8, gt=0.0)
    lookahead_s: float = Field(default=3.0, gt=0.2)
    sector_count_az: int = Field(default=36, ge=12)
    sector_count_el: int = Field(default=5, ge=1)
    escape_grid_res_m: float = Field(default=1.0, gt=0.1)
    escape_grid_radius_m: float = Field(default=10.0, gt=2.0)
    hysteresis_bonus: float = Field(default=0.15, ge=0.0)
    breadcrumb_spacing_m: float = Field(default=1.5, gt=0.2)
    max_breadcrumbs: int = Field(default=200, ge=10)
    vio_min_confidence: float = Field(default=0.45, ge=0.0, le=1.0)
    optflow_min_quality: float = Field(default=0.35, ge=0.0, le=1.0)
    dual_fail_grace_s: float = Field(default=0.5, ge=0.0)

    @classmethod
    def from_safety_profile(
        cls,
        profile: SafetyProfile,
        *,
        thin_wire_range_m: float = 6.0,
        thin_wire_inflation_m: float = 0.8,
        lookahead_s: float = 3.0,
    ) -> "AvoidanceConfig":
        return cls(
            min_clearance_m=profile.min_clearance_m,
            hard_stop_clearance_m=profile.hard_stop_clearance_m,
            max_speed_mps=profile.max_speed_mps,
            thin_wire_range_m=thin_wire_range_m,
            thin_wire_inflation_m=thin_wire_inflation_m,
            lookahead_s=lookahead_s,
        )
