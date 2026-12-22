"""Fleet Support Admin Console & Component Lifecycle Pre-Flight Blocker (S15-T4-ST5/ST6)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class ComponentLifecycle:
    drone_id: str
    prop_hours: float
    max_prop_hours: float = 50.0
    lipo_cycles: int = 0
    max_lipo_cycles: int = 250
    lipo_soh_pct: float = 100.0
    min_lipo_soh_pct: float = 80.0
    bearing_hours: float = 0.0
    max_bearing_hours: float = 100.0

    def preflight_maintenance_blockers(self) -> list[str]:
        """Return maintenance blockers preventing Pre-Flight arming when components are overdue."""
        blockers: list[str] = []
        if self.prop_hours >= self.max_prop_hours:
            blockers.append("PROPELLER_REPLACEMENT_OVERDUE")
        if self.lipo_cycles >= self.max_lipo_cycles or self.lipo_soh_pct < self.min_lipo_soh_pct:
            blockers.append("LIPO_BATTERY_SOH_OR_CYCLE_LIMIT")
        if self.bearing_hours >= self.max_bearing_hours:
            blockers.append("MOTOR_BEARING_INSPECTION_OVERDUE")
        return blockers


@dataclass(frozen=True, slots=True)
class LostDroneBeacon:
    drone_id: str
    last_lat: float
    last_lon: float
    last_alt_m: float
    battery_pct: float
    utc_iso: str


@dataclass(frozen=True, slots=True)
class RmaTicket:
    ticket_id: str
    drone_id: str
    reason: str
    status: Literal["OPEN", "INSPECTION", "REPLACED", "CLOSED"]
    anon_diag_digest: str


class FleetSupportOpsService:
    """Anonymized diagnostics, lost-drone GPS beacon lookup & RMA workflow."""

    def __init__(self) -> None:
        self._beacons: dict[str, LostDroneBeacon] = {}
        self._rmas: dict[str, RmaTicket] = {}

    def record_beacon(self, beacon: LostDroneBeacon) -> None:
        self._beacons[beacon.drone_id] = beacon

    def get_lost_drone_beacon(self, drone_id: str) -> LostDroneBeacon | None:
        return self._beacons.get(drone_id)

    def build_anonymized_diag_digest(self, *, drone_id: str, user_id: str, error_code: str) -> str:
        # Hash identifiers so support bundles never leak pilot identity
        anon_user = hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:12]
        return hashlib.sha256(f"{drone_id}:{anon_user}:{error_code}".encode()).hexdigest()

    def open_rma(self, *, ticket_id: str, drone_id: str, user_id: str, reason: str) -> RmaTicket:
        digest = self.build_anonymized_diag_digest(drone_id=drone_id, user_id=user_id, error_code=reason)
        ticket = RmaTicket(
            ticket_id=ticket_id,
            drone_id=drone_id,
            reason=reason,
            status="OPEN",
            anon_diag_digest=digest,
        )
        self._rmas[ticket_id] = ticket
        return ticket
