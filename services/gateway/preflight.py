"""Software-enforced pre-flight Go/No-Go gate & signed PreflightAttestation (S8-T4)."""

import hashlib
import json
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from drone_contracts.enums import OperatingMode


class PreflightSubmission(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    operating_mode: OperatingMode
    # 1. Airspace & NPNT
    airspace_cache_fresh: bool
    police_ban_clear: bool
    npnt_artifact_valid: bool | None = None
    # 2. Weather & wind
    wind_mps: float = Field(ge=0.0)
    max_safe_wind_mps: float = Field(gt=0.0)
    precipitation_detected: bool
    drone_ip_rating_ok: bool
    ambient_temp_c: float
    # 3. Hardware health
    battery_soh_pct: float = Field(ge=0.0, le=100.0)
    battery_cell_delta_v: float = Field(ge=0.0)
    min_cell_voltage_v: float = Field(gt=0.0)
    imu_calibrated: bool
    compass_calibrated: bool
    agl_sensor_healthy: bool
    maintenance_ok: bool
    free_storage_mb: int = Field(ge=0)
    min_free_storage_mb: int = Field(gt=0)
    # 4. Legal/admin & RF/beacon link
    uin_recorded: bool
    rpl_recorded: bool
    insurance_valid: bool
    waiver_accepted: bool
    dpdp_privacy_notice_ack: bool
    rf_link_verified: bool
    beacon_link_verified: bool


@dataclass(frozen=True)
class PreflightAttestation:
    attestation_id: str
    passed: bool
    blocking_items: tuple[str, ...]
    summary_card_status: str  # "GREEN" | "FIX_1_ITEM" | "NO_GO"
    summary_message: str
    digest_sha256: str
    issued_utc_ns: int


class PreflightGate:
    """Server-side arm() gate — zero checks bypassed for repeat solo operators."""

    def __init__(self, *, min_cell_floor_v: float = 3.6, max_cell_delta_v: float = 0.15, min_soh_pct: float = 75.0) -> None:
        self._min_cell_floor = min_cell_floor_v
        self._max_delta_v = max_cell_delta_v
        self._min_soh = min_soh_pct
        self._latest: PreflightAttestation | None = None

    @property
    def latest_attestation(self) -> PreflightAttestation | None:
        return self._latest

    def evaluate(self, sub: PreflightSubmission, *, now_utc_ns: int) -> PreflightAttestation:
        blockers: list[str] = []
        if not sub.airspace_cache_fresh:
            blockers.append("Airspace cache stale or unsigned")
        if not sub.police_ban_clear:
            blockers.append("Local district/police corridor ban active")
        if sub.npnt_artifact_valid is False:
            blockers.append("NPNT flight permission artifact invalid")
        if sub.wind_mps > sub.max_safe_wind_mps:
            blockers.append(f"Wind {sub.wind_mps:.1f} m/s exceeds safe limit {sub.max_safe_wind_mps:.1f} m/s")
        if sub.precipitation_detected and not sub.drone_ip_rating_ok:
            blockers.append("Precipitation detected outside aircraft IP rating")
        if not (-10.0 <= sub.ambient_temp_c <= 45.0):
            blockers.append(f"Ambient temp {sub.ambient_temp_c:.1f} C outside LiPo spec")
        if sub.battery_soh_pct < self._min_soh:
            blockers.append(f"Battery SoH {sub.battery_soh_pct:.0f}% below {self._min_soh:.0f}%")
        if sub.min_cell_voltage_v < self._min_cell_floor:
            blockers.append(f"Min cell voltage {sub.min_cell_voltage_v:.2f} V below pre-flight floor {self._min_cell_floor:.2f} V")
        if sub.battery_cell_delta_v > self._max_delta_v:
            blockers.append(f"Cell imbalance dV={sub.battery_cell_delta_v:.2f} V exceeds {self._max_delta_v:.2f} V")
        if not sub.imu_calibrated:
            blockers.append("IMU calibration required")
        if not sub.compass_calibrated:
            blockers.append("Compass calibration required")
        if not sub.agl_sensor_healthy:
            blockers.append("AGL rangefinder unhealthy")
        if not sub.maintenance_ok:
            blockers.append("Maintenance/prop check incomplete")
        if sub.free_storage_mb < sub.min_free_storage_mb:
            blockers.append(f"Free storage {sub.free_storage_mb} MB below {sub.min_free_storage_mb} MB")
        if not sub.waiver_accepted:
            blockers.append("Versioned safety waiver not accepted")
        if not sub.dpdp_privacy_notice_ack:
            blockers.append("DPDP bystander privacy notice not acknowledged")
        if not sub.rf_link_verified:
            blockers.append("Independent RF RC kill-switch link not verified")
        if not sub.beacon_link_verified:
            blockers.append("Subject wearable beacon link not verified")
        if sub.operating_mode == OperatingMode.SUPERVISED_COMMERCIAL:
            if not sub.uin_recorded:
                blockers.append("Commercial Mode B requires recorded UIN")
            if not sub.rpl_recorded:
                blockers.append("Commercial Mode B requires valid RPL")
            if not sub.insurance_valid:
                blockers.append("Commercial Mode B requires active insurance")

        passed = len(blockers) == 0
        card = "GREEN" if passed else ("FIX_1_ITEM" if len(blockers) == 1 else "NO_GO")
        msg = "All pre-flight safety checks passed — cleared to arm." if passed else (
            f"Fix 1 item to launch: {blockers[0]}" if len(blockers) == 1 else f"{len(blockers)} blocking checks: {'; '.join(blockers)}"
        )
        canonical = json.dumps({"sub": sub.model_dump(mode="json"), "blockers": blockers, "ts": now_utc_ns}, sort_keys=True)
        digest = "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        att = PreflightAttestation(
            attestation_id=f"pf_{digest[7:19]}",
            passed=passed,
            blocking_items=tuple(blockers),
            summary_card_status=card,
            summary_message=msg,
            digest_sha256=digest,
            issued_utc_ns=now_utc_ns,
        )
        self._latest = att
        return att

    def require_cleared_for_arm(self) -> PreflightAttestation:
        if self._latest is None:
            raise PermissionError("arm() blocked: no PreflightAttestation submitted")
        if not self._latest.passed:
            raise PermissionError(f"arm() blocked: {self._latest.summary_message}")
        return self._latest
