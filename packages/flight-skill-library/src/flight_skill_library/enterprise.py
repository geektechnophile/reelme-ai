"""Feature-flagged enterprise skills & 4D SwarmDeconflictionService (S6-T3, BR-32)."""

from dataclasses import dataclass
from typing import Literal

from drone_contracts.telemetry import AirspaceSlotReservation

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
