"""Dynamic, frame-safe health & anomaly watchdog with debounce hysteresis (S3-T3)."""

import math
from dataclasses import dataclass

from drone_contracts.enums import ArbiterMode, HealthStatus
from drone_contracts.telemetry import SafetyEvent, SafetyProfile, TelemetryFrame
from drone_failsafe_monitor.energy_model import EnergyModelParams, compute_rth_energy_wh
from drone_fc_bridge.transforms import velocity_to_ned


@dataclass(frozen=True)
class WatchdogConfig:
    """Supplemental rule parameters loaded from signed config (zero magic numbers in code)."""

    energy_params: EnergyModelParams
    safe_rth_alt_agl_m: float
    max_ekf_variance: float
    min_rc_rssi_pct: float
    max_battery_temp_c: float
    debounce_ms: int
    hysteresis_clear_ms: int
    min_vio_confidence: float


@dataclass
class _RuleState:
    active: bool = False
    first_breach_ns: int | None = None
    first_clear_ns: int | None = None


class FailsafeMonitor:
    """Pure-Python failsafe evaluator (zero ML/LLM/Web imports, zero hardcoded thresholds)."""

    def __init__(self, config: WatchdogConfig) -> None:
        self._cfg = config
        self._states: dict[str, _RuleState] = {}
        self._event_seq = 0

    def _next_id(self, code: str) -> str:
        self._event_seq += 1
        return f"fe_{code.lower()}_{self._event_seq}"

    def _debounce(self, code: str, breached: bool, now_monotonic_ns: int, *, immediate: bool = False) -> bool:
        st = self._states.setdefault(code, _RuleState())
        if immediate and breached:
            st.active = True
            st.first_breach_ns = now_monotonic_ns
            st.first_clear_ns = None
            return True

        if breached:
            st.first_clear_ns = None
            if st.active:
                return True
            if st.first_breach_ns is None:
                st.first_breach_ns = now_monotonic_ns
            elapsed_ms = (now_monotonic_ns - st.first_breach_ns) / 1_000_000.0
            if elapsed_ms >= self._cfg.debounce_ms:
                st.active = True
                return True
            return False

        # Condition cleared -> require hysteresis_clear_ms before dropping active alert
        st.first_breach_ns = None
        if not st.active:
            return False
        if st.first_clear_ns is None:
            st.first_clear_ns = now_monotonic_ns
        clear_ms = (now_monotonic_ns - st.first_clear_ns) / 1_000_000.0
        if clear_ms >= self._cfg.hysteresis_clear_ms:
            st.active = False
            st.first_clear_ns = None
            return False
        return True

    def evaluate(
        self,
        frame: TelemetryFrame,
        policy: SafetyProfile,
        home_delta_ned_m: tuple[float, float],
        now_monotonic_ns: int,
    ) -> list[SafetyEvent]:
        events: list[SafetyEvent] = []

        def emit(
            code: str,
            severity: HealthStatus,
            details: str,
            *,
            recommended_mode: ArbiterMode | None = None,
            metric: float | None = None,
            threshold: float | None = None,
        ) -> None:
            events.append(
                SafetyEvent(
                    event_id=self._next_id(code),
                    timestamp=frame.timestamp,
                    code=code,
                    severity=severity,
                    recommended_mode=recommended_mode,
                    details=details,
                    metric_value=metric,
                    threshold_value=threshold,
                )
            )

        # 1. Monotonic staleness check (immune to UTC wall-clock jumps!)
        age_ms = (now_monotonic_ns - frame.timestamp.monotonic_ns) / 1_000_000.0
        if self._debounce("TELEMETRY_STALE", age_ms > policy.telemetry_stale_ms, now_monotonic_ns, immediate=True):
            emit(
                "TELEMETRY_STALE",
                HealthStatus.CRITICAL,
                f"Telemetry age {age_ms:.1f} ms exceeded {policy.telemetry_stale_ms} ms",
                recommended_mode=ArbiterMode.HOVER,
                metric=age_ms,
                threshold=float(policy.telemetry_stale_ms),
            )

        # 2. Frame-safe NED descent & attitude anomaly check (+Z is DOWN in WORLD_NED!)
        _, _, vz_ned = velocity_to_ned(frame.vx_mps, frame.vy_mps, frame.vz_mps, frame.frame_id, frame.yaw_deg)
        rapid_descent = vz_ned > policy.max_descent_rate_mps
        if self._debounce("RAPID_DESCENT", rapid_descent, now_monotonic_ns, immediate=True):
            emit(
                "RAPID_DESCENT",
                HealthStatus.CRITICAL,
                f"NED descent {vz_ned:.2f} m/s exceeded {policy.max_descent_rate_mps:.2f} m/s",
                recommended_mode=ArbiterMode.EMERGENCY_LAND,
                metric=vz_ned,
                threshold=policy.max_descent_rate_mps,
            )

        tilt_deg = max(abs(frame.roll_deg), abs(frame.pitch_deg))
        if self._debounce("ATTITUDE_CRITICAL", tilt_deg > policy.max_tilt_deg, now_monotonic_ns, immediate=True):
            emit(
                "ATTITUDE_CRITICAL",
                HealthStatus.CRITICAL,
                f"Tilt {tilt_deg:.1f} deg exceeded {policy.max_tilt_deg:.1f} deg",
                recommended_mode=ArbiterMode.HOVER,
                metric=tilt_deg,
                threshold=policy.max_tilt_deg,
            )

        # 3. Unified dynamic Wh RTH energy feasibility + per-cell voltage sag floor
        alt_agl = frame.agl_m if frame.agl_m is not None else max(0.0, frame.alt_m)
        energy = compute_rth_energy_wh(
            current_alt_agl_m=alt_agl,
            rth_alt_agl_m=self._cfg.safe_rth_alt_agl_m,
            home_delta_ned_m=home_delta_ned_m,
            wind_ned_mps=frame.wind_est_vx_vy_mps,
            battery_soh_pct=frame.battery_soh_pct,
            battery_temp_c=frame.battery_temp_c,
            base_reserve_wh=policy.reserve_energy_wh,
            params=self._cfg.energy_params,
        )
        min_cell_v = min(frame.battery_cell_voltages_v)
        crit_energy = frame.energy_remaining_wh <= energy.e_needed_wh or min_cell_v < policy.min_cell_voltage_v
        if self._debounce("CRITICAL_BATTERY_RTH", crit_energy, now_monotonic_ns, immediate=True):
            emit(
                "CRITICAL_BATTERY_RTH",
                HealthStatus.CRITICAL,
                f"rem={frame.energy_remaining_wh:.2f} Wh (need {energy.e_needed_wh:.2f} Wh), "
                f"min_cell={min_cell_v:.2f} V (floor {policy.min_cell_voltage_v:.2f} V)",
                recommended_mode=ArbiterMode.RTH,
                metric=min(frame.energy_remaining_wh, min_cell_v),
                threshold=energy.e_needed_wh,
            )
        else:
            warn_energy = frame.energy_remaining_wh <= energy.warn_threshold_wh
            if self._debounce("LOW_BATTERY_WARN", warn_energy, now_monotonic_ns):
                emit(
                    "LOW_BATTERY_WARN",
                    HealthStatus.WARN,
                    f"Energy {frame.energy_remaining_wh:.2f} Wh approaching warn threshold {energy.warn_threshold_wh:.2f} Wh",
                    recommended_mode=ArbiterMode.RTH,
                    metric=frame.energy_remaining_wh,
                    threshold=energy.warn_threshold_wh,
                )

        # 4. GPS / EKF / Compass watchdogs (VIO_LOCAL_NAV preferred when VIO healthy; EMERGENCY_LAND if both fail)
        gps_bad = (
            frame.gps_fix_type < policy.min_gps_fix
            or frame.satellites < policy.min_sats
            or frame.hdop > policy.max_hdop
        )
        if self._debounce("GPS_DEGRADED", gps_bad, now_monotonic_ns):
            vio_ok = (
                frame.vio_confidence is not None
                and frame.vio_confidence >= self._cfg.min_vio_confidence
            )
            rec = ArbiterMode.VIO_LOCAL_NAV if vio_ok else ArbiterMode.EMERGENCY_LAND
            sev = HealthStatus.WARN if vio_ok else HealthStatus.CRITICAL
            emit(
                "GPS_DEGRADED",
                sev,
                f"GPS fix={frame.gps_fix_type} sats={frame.satellites} hdop={frame.hdop:.2f}",
                recommended_mode=rec,
                metric=frame.hdop,
                threshold=policy.max_hdop,
            )

        if self._debounce("EKF_UNHEALTHY", frame.ekf_variance > self._cfg.max_ekf_variance, now_monotonic_ns):
            emit(
                "EKF_UNHEALTHY",
                HealthStatus.CRITICAL,
                f"EKF variance {frame.ekf_variance:.3f} exceeded {self._cfg.max_ekf_variance:.3f}",
                recommended_mode=ArbiterMode.HOVER,
                metric=frame.ekf_variance,
                threshold=self._cfg.max_ekf_variance,
            )

        compass_bad = frame.compass_health in (HealthStatus.CRITICAL, HealthStatus.WARN)
        if self._debounce("COMPASS_INTERFERENCE", compass_bad, now_monotonic_ns):
            emit(
                "COMPASS_INTERFERENCE",
                HealthStatus.WARN,
                f"Compass health reported {frame.compass_health.value}",
                recommended_mode=ArbiterMode.HOVER,
            )

        # 5. Wind, RC link, storage & thermal watchdogs
        wind_mag = 0.0
        if frame.wind_est_vx_vy_mps is not None:
            wind_mag = math.hypot(frame.wind_est_vx_vy_mps[0], frame.wind_est_vx_vy_mps[1])
        if self._debounce("WIND_EXCEEDS_ENVELOPE", wind_mag > policy.max_wind_mps, now_monotonic_ns):
            emit(
                "WIND_EXCEEDS_ENVELOPE",
                HealthStatus.WARN,
                f"Wind {wind_mag:.2f} m/s exceeded {policy.max_wind_mps:.2f} m/s",
                recommended_mode=ArbiterMode.RTH,
                metric=wind_mag,
                threshold=policy.max_wind_mps,
            )

        rc_bad = frame.rc_rssi_pct is not None and frame.rc_rssi_pct < self._cfg.min_rc_rssi_pct
        if self._debounce("RC_LINK_DEGRADED", rc_bad, now_monotonic_ns):
            emit(
                "RC_LINK_DEGRADED",
                HealthStatus.WARN,
                f"RC RSSI {frame.rc_rssi_pct}% below {self._cfg.min_rc_rssi_pct}%",
                recommended_mode=ArbiterMode.HOVER,
                metric=frame.rc_rssi_pct,
                threshold=self._cfg.min_rc_rssi_pct,
            )

        if self._debounce("STORAGE_LOW", frame.free_storage_mb < policy.min_free_storage_mb, now_monotonic_ns):
            emit(
                "STORAGE_LOW",
                HealthStatus.WARN,
                f"Free storage {frame.free_storage_mb} MB below {policy.min_free_storage_mb} MB",
                metric=float(frame.free_storage_mb),
                threshold=float(policy.min_free_storage_mb),
            )

        if self._debounce("THERMAL_THROTTLE", frame.battery_temp_c > self._cfg.max_battery_temp_c, now_monotonic_ns):
            emit(
                "THERMAL_THROTTLE",
                HealthStatus.WARN,
                f"Battery temp {frame.battery_temp_c:.1f} C exceeded {self._cfg.max_battery_temp_c:.1f} C",
                recommended_mode=ArbiterMode.RTH,
                metric=frame.battery_temp_c,
                threshold=self._cfg.max_battery_temp_c,
            )

        return events
