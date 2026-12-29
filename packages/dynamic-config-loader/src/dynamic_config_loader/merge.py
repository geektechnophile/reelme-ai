"""Tightest-wins 6-layer safety merge engine & canonical SHA-256 policy hash (BR-18)."""

import hashlib
import json

from drone_contracts.telemetry import AcousticQuietProfile, SafetyProfile
from dynamic_config_loader.models import ConfigBundle, SafetyProfilePatch

# Ceilings (tighten = min)
_CEILING_FIELDS = (
    "max_speed_mps",
    "max_alt_agl_m",
    "max_tilt_deg",
    "max_descent_rate_mps",
    "max_wind_mps",
    "max_hdop",
    "manual_heartbeat_timeout_ms",
    "link_loss_hover_wait_s",
    "command_ttl_ms",
    "telemetry_stale_ms",
    "vlos_max_range_m",
    "retention_ttl_days",
)

# Floors (tighten = max)
_FLOOR_FIELDS = (
    "min_safe_alt_agl_m",
    "min_clearance_m",
    "hard_stop_clearance_m",
    "min_cell_voltage_v",
    "reserve_energy_wh",
    "min_gps_fix",
    "min_sats",
    "min_free_storage_mb",
)


def _apply_patch(base: SafetyProfile, patch: SafetyProfilePatch | None) -> SafetyProfile:
    if patch is None:
        return base

    data = base.model_dump()
    for field in _CEILING_FIELDS:
        override = getattr(patch, field)
        if override is not None:
            data[field] = min(data[field], override)

    for field in _FLOOR_FIELDS:
        override = getattr(patch, field)
        if override is not None:
            data[field] = max(data[field], override)

    if patch.allow_crowd_overflight is not None:
        # False is tighter than True
        data["allow_crowd_overflight"] = data["allow_crowd_overflight"] and patch.allow_crowd_overflight
    if patch.bystander_blur_mandatory is not None:
        # True is tighter than False
        data["bystander_blur_mandatory"] = data["bystander_blur_mandatory"] or patch.bystander_blur_mandatory

    if patch.acoustic_quiet_profile is not None:
        cur = base.acoustic_quiet_profile
        aq = patch.acoustic_quiet_profile
        data["acoustic_quiet_profile"] = AcousticQuietProfile(
            enabled=cur.enabled if aq.enabled is None else (cur.enabled or aq.enabled),
            max_tip_speed_ratio=(
                cur.max_tip_speed_ratio
                if aq.max_tip_speed_ratio is None
                else min(cur.max_tip_speed_ratio, aq.max_tip_speed_ratio)
            ),
            min_standoff_m=(
                cur.min_standoff_m
                if aq.min_standoff_m is None
                else max(cur.min_standoff_m, aq.min_standoff_m)
            ),
        )

    return SafetyProfile.model_validate(data)


def merge_layers(bundle: ConfigBundle) -> tuple[SafetyProfile, str]:
    """Merge Layers 1->5 tightest-wins and return (effective_profile, 'sha256:<hex64>')."""
    effective = bundle.hardware_root
    for patch in (
        bundle.statutory_airspace,
        bundle.dynamic_scene,
        bundle.org_drone_profile,
        bundle.mission_user,
    ):
        effective = _apply_patch(effective, patch)

    canonical = json.dumps(effective.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    policy_hash = f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"
    return effective, policy_hash
