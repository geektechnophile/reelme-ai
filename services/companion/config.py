"""Composition helpers for :class:`~services.companion.runtime.CompanionRuntime`.

Extracted from the runtime constructor, which previously built the safety profile, energy
model, watchdog, arbiter, validator, skill registry, FC adapter and planner inline. That
made the class a god object and hid three problems:

* the pilot's **home WGS84 coordinates were hardcoded in source** (privacy exposure and an
  undeployable constant) — they now come from validated settings,
* the FC adapter was selected by reading ``os.getenv`` inside a constructor, bypassing any
  validation — it now takes a :class:`~services.platform.settings.Settings`,
* each builder is now independently testable.

Domain safety values (speed/altitude/clearance limits) remain explicit constants here on
purpose: they are safety invariants that must be reviewed in code review, not tuned by an
environment variable. Settings may only supply *deployment* parameters (home datum,
aircraft mass, FC transport).
"""

from __future__ import annotations

from dataclasses import dataclass

from agentic_flight_director.negotiator import GuardrailNegotiator
from agentic_flight_director.planner import (
    DeterministicTemplateProvider,
    LLMProvider,
    PIIScrubber,
    PromptPlanner,
    TenantBudgetLimiter,
)
from drone_contracts.common import ExecutionContext
from drone_contracts.enums import ActivityProfile
from drone_contracts.telemetry import AcousticQuietProfile, SafetyProfile
from drone_failsafe_monitor.energy_model import EnergyModelParams
from drone_failsafe_monitor.monitor import WatchdogConfig
from drone_fc_bridge.adapter import DroneAdapter
from drone_fc_bridge.adapters.mavsdk import MavlinkSigningConfig
from drone_fc_bridge.adapters.mavsdk_live import MavsdkLiveConfig, MavsdkLiveTransport
from drone_fc_bridge.adapters.mock import MockDroneAdapter
from drone_safety_guardrails.validator import GuardrailValidator, ValidatorConfig
from flight_skill_library.base import SignedAllowlist, SkillRegistry
from flight_skill_library.cinematic import (
    MVP_CINEMATIC_SKILL_IDS,
    ClimbRevealSkill,
    DollyPullbackSkill,
    FollowBehindSkill,
    HoldPositionSkill,
    OrbitSubjectSkill,
    ReturnToHomeSkill,
)
from services.platform.settings import Settings, get_settings

AIRCRAFT_MASS_KG = 1.28
_MAVLINK_KEY_MIN_CHARS = 64


@dataclass(frozen=True, slots=True)
class CompanionDeployment:
    """Deployment-specific values that are allowed to vary per host."""

    home_lat_deg: float | None
    home_lon_deg: float | None
    home_amsl_m: float
    aircraft_mass_kg: float = AIRCRAFT_MASS_KG

    @classmethod
    def from_settings(cls, settings: Settings) -> CompanionDeployment:
        return cls(
            home_lat_deg=settings.home_lat_deg,
            home_lon_deg=settings.home_lon_deg,
            home_amsl_m=settings.home_amsl_m,
        )

    @property
    def home_configured(self) -> bool:
        return self.home_lat_deg is not None and self.home_lon_deg is not None

    @property
    def scrubber_origin(self) -> tuple[float, float]:
        """Origin used to convert absolute WGS84 coordinates to local metres.

        When no home datum is configured the scrubber still replaces any GPS pair
        (redaction) but the local offset is computed from a neutral origin, so no
        deployment-specific location is ever committed to source control.
        """
        if self.home_configured:
            assert self.home_lat_deg is not None and self.home_lon_deg is not None
            return (self.home_lat_deg, self.home_lon_deg)
        return (0.0, 0.0)


def build_policy() -> SafetyProfile:
    """Default safety profile (safety invariants reviewed in code, not via env vars)."""
    return SafetyProfile(
        profile_id="companion_default",
        activity_profile=ActivityProfile.CASUAL,
        max_speed_mps=6.0,
        max_alt_agl_m=40.0,
        min_safe_alt_agl_m=1.5,
        max_tilt_deg=35.0,
        max_descent_rate_mps=6.0,
        max_wind_mps=10.0,
        min_clearance_m=2.0,
        hard_stop_clearance_m=1.0,
        min_cell_voltage_v=3.45,
        reserve_energy_wh=10.0,
        min_gps_fix=3,
        min_sats=8,
        max_hdop=2.0,
        manual_heartbeat_timeout_ms=1500,
        link_loss_hover_wait_s=5.0,
        command_ttl_ms=250,
        telemetry_stale_ms=500,
        min_free_storage_mb=2048,
        vlos_max_range_m=300.0,
        allow_crowd_overflight=False,
        bystander_blur_mandatory=True,
        acoustic_quiet_profile=AcousticQuietProfile(
            enabled=False, max_tip_speed_ratio=0.9, min_standoff_m=5.0
        ),
        retention_ttl_days=30,
    )


def build_energy_params(mass_kg: float = AIRCRAFT_MASS_KG) -> EnergyModelParams:
    return EnergyModelParams(
        mass_kg=mass_kg,
        hover_power_w=160.0,
        cruise_speed_mps=6.0,
        climb_speed_mps=2.5,
        descent_speed_mps=2.0,
        climb_power_multiplier=1.35,
        descent_power_multiplier=0.85,
        propulsion_efficiency=0.78,
        cold_temp_threshold_c=5.0,
        cold_temp_penalty_per_c=0.015,
        warn_margin_wh=6.0,
    )


def build_watchdog_config(mass_kg: float = AIRCRAFT_MASS_KG) -> WatchdogConfig:
    return WatchdogConfig(
        energy_params=build_energy_params(mass_kg),
        safe_rth_alt_agl_m=10.0,
        max_ekf_variance=0.4,
        min_rc_rssi_pct=20.0,
        max_battery_temp_c=60.0,
        debounce_ms=200,
        hysteresis_clear_ms=500,
        min_vio_confidence=0.45,
    )


def build_guardrail_validator(*, policy_hash: str, mass_kg: float = AIRCRAFT_MASS_KG) -> GuardrailValidator:
    return GuardrailValidator(
        ValidatorConfig(
            expected_policy_hash=policy_hash,
            energy_params=build_energy_params(mass_kg),
            aircraft_mass_kg=mass_kg,
            max_excess_thrust_n=18.0,
            gravity_mps2=9.81,
            reaction_time_s=0.25,
            sensor_lookahead_m=16.0,
            airspace_ceiling_agl_m=120.0,
            safe_rth_alt_agl_m=15.0,
            step_power_multiplier=1.1,
        )
    )


def build_negotiator(*, policy_hash: str, mass_kg: float = AIRCRAFT_MASS_KG) -> GuardrailNegotiator:
    return GuardrailNegotiator(
        build_guardrail_validator(policy_hash=policy_hash, mass_kg=mass_kg)
    )


def build_skill_registry() -> SkillRegistry:
    allow = SignedAllowlist.from_names(MVP_CINEMATIC_SKILL_IDS, signature_valid=True)
    registry = SkillRegistry(allow)
    for skill in (
        FollowBehindSkill,
        OrbitSubjectSkill,
        ClimbRevealSkill,
        DollyPullbackSkill,
        HoldPositionSkill,
        ReturnToHomeSkill,
    ):
        registry.register(skill)
    return registry


def build_planner(
    *,
    primary_provider: LLMProvider | None,
    registry: SkillRegistry,
    deployment: CompanionDeployment,
) -> PromptPlanner:
    fallback = DeterministicTemplateProvider(
        provider_name="local_template_fallback", model_version="template-v1"
    )
    home_lat, home_lon = deployment.scrubber_origin
    return PromptPlanner(
        primary_provider=primary_provider or fallback,
        fallback_provider=fallback,
        scrubber=PIIScrubber(home_lat_deg=home_lat, home_lon_deg=home_lon),
        registry=registry,
        budget_limiter=TenantBudgetLimiter(max_requests_per_min=120, max_tokens_per_min=120_000),
    )


def build_fc_adapter(
    context: ExecutionContext, settings: Settings | None = None
) -> DroneAdapter:
    """Select the FC transport from validated settings (``mock`` or ``mavsdk``)."""
    resolved = settings or get_settings()
    if resolved.fc_backend == "mavsdk":
        key_hex = resolved.mavlink_key_hex
        key_bytes = bytes.fromhex(key_hex) if len(key_hex) >= _MAVLINK_KEY_MIN_CHARS else None
        return MavsdkLiveTransport(
            context,
            MavsdkLiveConfig(
                system_address=resolved.mavsdk_url,
                signing=MavlinkSigningConfig(
                    link_id=1, secret_key=key_bytes, required=key_bytes is not None
                ),
            ),
        )
    return MockDroneAdapter(context, base_home_amsl_m=resolved.home_amsl_m)
