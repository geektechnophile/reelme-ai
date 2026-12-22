"""Data models for layered Ed25519-signed policy bundles (BR-18)."""

from enum import IntEnum

from pydantic import Field

from drone_contracts.common import StrictModel
from drone_contracts.telemetry import SafetyProfile


class PolicyLayer(IntEnum):
    """Bottom-to-top layers (lower number = higher authority; top layers may only tighten)."""

    HARDWARE_ROOT = 1
    STATUTORY_AIRSPACE = 2
    DYNAMIC_SCENE = 3
    ORG_DRONE_PROFILE = 4
    MISSION_USER = 5


class AcousticOverride(StrictModel):
    enabled: bool | None = None
    max_tip_speed_ratio: float | None = Field(default=None, gt=0.0, le=1.0)
    min_standoff_m: float | None = Field(default=None, gt=0.0)


class SafetyProfilePatch(StrictModel):
    """Partial layer override merged under tightest-wins semantics."""

    max_speed_mps: float | None = Field(default=None, gt=0.0)
    max_alt_agl_m: float | None = Field(default=None, gt=0.0)
    min_safe_alt_agl_m: float | None = Field(default=None, ge=0.0)
    max_tilt_deg: float | None = Field(default=None, gt=0.0, le=75.0)
    max_descent_rate_mps: float | None = Field(default=None, gt=0.0)
    max_wind_mps: float | None = Field(default=None, gt=0.0)
    min_clearance_m: float | None = Field(default=None, gt=0.0)
    hard_stop_clearance_m: float | None = Field(default=None, gt=0.0)
    min_cell_voltage_v: float | None = Field(default=None, gt=2.5, le=4.2)
    reserve_energy_wh: float | None = Field(default=None, ge=0.0)
    min_gps_fix: int | None = Field(default=None, ge=0, le=6)
    min_sats: int | None = Field(default=None, ge=0)
    max_hdop: float | None = Field(default=None, gt=0.0)
    manual_heartbeat_timeout_ms: int | None = Field(default=None, gt=0)
    link_loss_hover_wait_s: float | None = Field(default=None, ge=0.0)
    command_ttl_ms: int | None = Field(default=None, gt=0)
    telemetry_stale_ms: int | None = Field(default=None, gt=0)
    min_free_storage_mb: int | None = Field(default=None, gt=0)
    vlos_max_range_m: float | None = Field(default=None, gt=0.0)
    allow_crowd_overflight: bool | None = None
    bystander_blur_mandatory: bool | None = None
    retention_ttl_days: int | None = Field(default=None, gt=0)
    acoustic_quiet_profile: AcousticOverride | None = None


class ConfigBundle(StrictModel):
    """Canonical layered configuration bundle containing base SafetyProfile + upper patches."""

    bundle_id: str = Field(min_length=1)
    config_version: int = Field(ge=1)
    issued_utc_s: int = Field(gt=0)
    expires_utc_s: int = Field(gt=0)
    grace_ttl_s: int = Field(default=0, ge=0)
    hardware_root: SafetyProfile
    statutory_airspace: SafetyProfilePatch | None = None
    dynamic_scene: SafetyProfilePatch | None = None
    org_drone_profile: SafetyProfilePatch | None = None
    mission_user: SafetyProfilePatch | None = None


class SignedConfigEnvelope(StrictModel):
    """Detached Ed25519 signature envelope over raw UTF-8 YAML/JSON bytes."""

    payload_yaml: str = Field(min_length=1)
    signature_b64: str | None = None
    key_id: str = Field(min_length=1)


class EffectivePolicySnapshot(StrictModel):
    """Immutable atomic snapshot exposed to Arbiter, Guardrails & read-only LLM proxy."""

    bundle_id: str
    config_version: int
    effective_policy_hash: str
    effective_profile: SafetyProfile
    expires_utc_s: int
    grace_ttl_s: int
    verified_signature: bool
    key_id: str
