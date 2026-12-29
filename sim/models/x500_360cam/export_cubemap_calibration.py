"""Export exact intrinsics, extrinsics, exposure lock & simulated gimbal IMU track for x500_360cam (S10-T1)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any


def export_cubemap_calibration(
    rig_spec_path: Path | None = None,
    *,
    resolution_px: int = 1024,
    imu_samples: int = 10,
) -> dict[str, Any]:
    spec_path = rig_spec_path or Path(__file__).with_name("cubemap_rig.json")
    raw: dict[str, Any] = json.loads(spec_path.read_text(encoding="utf-8"))
    if resolution_px not in raw["configurable_resolutions_px"]:
        raise ValueError(f"Unsupported cubemap face resolution {resolution_px}")
    half = resolution_px / 2.0
    focal = half / math.tan(math.radians(float(raw["fov_deg"]) / 2.0))
    imu_track = [
        {
            "utc_ns": 1_700_000_000_000_000_000 + i * 5_000_000,
            "qw": 1.0,
            "qx": 0.0,
            "qy": 0.0,
            "qz": 0.0,
        }
        for i in range(imu_samples)
    ]
    return {
        "rig_id": raw["rig_id"],
        "mount_type": raw["mount_type"],
        "resolution_px": resolution_px,
        "fps": raw["fps"],
        "max_clock_skew_ms": raw["max_clock_skew_ms"],
        "exposure_lock": raw["exposure_lock"],
        "realism_plugins": raw["realism_plugins"],
        "intrinsics_fx_fy_cx_cy": [focal, focal, half, half],
        "distortion_coeffs": [0.0, 0.0, 0.0, 0.0, 0.0],
        "faces": raw["faces"],
        "imu_track": imu_track,
    }


def check_face_clock_skew_ms(face_timestamps_ns: dict[str, int], max_skew_ms: float = 1.0) -> tuple[bool, float]:
    if len(face_timestamps_ns) != 6:
        return (False, math.inf)
    vals = list(face_timestamps_ns.values())
    skew_ms = (max(vals) - min(vals)) / 1_000_000.0
    return (skew_ms <= max_skew_ms, skew_ms)
