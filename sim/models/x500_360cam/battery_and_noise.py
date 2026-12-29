"""Deterministic LiPo voltage-sag/temp/SoH discharge & sensor-noise reference model (S2-T2)."""

import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class BatteryState:
    remaining_wh: float
    soc_pct: float
    terminal_voltage_v: float
    per_cell_voltage_v: float
    temp_c: float
    soh_pct: float


def load_airframe_profile(profile_path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    return data


def simulate_battery_step(
    profile: dict[str, Any],
    *,
    remaining_wh: float,
    load_current_a: float,
    dt_s: float,
    ambient_temp_c: float,
    soh_pct: float = 100.0,
) -> BatteryState:
    """Compute energy drain, ohmic climb sag, thermal rise & per-cell voltage."""
    bat = profile["battery"]
    cells = int(bat["cells"])
    cap_wh = float(bat["capacity_wh"]) * (soh_pct / 100.0)
    r_int = float(bat["internal_resistance_ohm"]) * (1.0 + (100.0 - soh_pct) / 100.0)

    nom_v = float(bat["nominal_voltage_v"])
    ocv_total = max(cells * 3.1, nom_v * (0.86 + 0.24 * max(0.0, min(1.0, remaining_wh / cap_wh))))
    sag_v = load_current_a * r_int
    terminal_v = max(cells * 2.8, ocv_total - sag_v)

    drain_wh = (terminal_v * load_current_a * dt_s) / 3600.0
    next_wh = max(0.0, remaining_wh - drain_wh)
    soc_pct = max(0.0, min(100.0, (next_wh / cap_wh) * 100.0)) if cap_wh > 0 else 0.0
    temp_c = ambient_temp_c + min(22.0, 0.045 * (load_current_a**1.4))

    return BatteryState(
        remaining_wh=next_wh,
        soc_pct=soc_pct,
        terminal_voltage_v=terminal_v,
        per_cell_voltage_v=terminal_v / cells,
        temp_c=temp_c,
        soh_pct=soh_pct,
    )


def apply_sensor_noise(
    profile: dict[str, Any],
    *,
    rng: random.Random,
    hdop_base: float = 0.8,
    beacon_rssi_dbm: float = -60.0,
) -> dict[str, float | bool]:
    """Sample GPS multipath/dropout, IMU gyro drift, mag bias & beacon RSSI jitter."""
    noise = profile["noise"]
    gps_dropout = rng.random() < float(noise["gps_dropout_prob"])
    return {
        "gps_dropout": gps_dropout,
        "hdop": 99.0 if gps_dropout else max(0.5, hdop_base + rng.gauss(0.0, float(noise["gps_hdop_std"]))),
        "imu_gyro_bias_rps": rng.gauss(0.0, float(noise["imu_gyro_noise_rps"])),
        "mag_bias_ut": rng.gauss(0.0, float(noise["mag_bias_std_ut"])),
        "beacon_rssi_dbm": beacon_rssi_dbm + rng.gauss(0.0, 4.0),
    }
