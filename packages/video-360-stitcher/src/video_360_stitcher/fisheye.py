"""Real dual-fisheye adapter interfaces: Insta360 binary isolation & open MEI unwarping (S10-T2)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True, slots=True)
class MeiLensCalibration:
    """Unified omnidirectional (MEI) lens parameters for one fisheye hemisphere."""

    xi: float
    fx: float
    fy: float
    cx: float
    cy: float


@dataclass(frozen=True, slots=True)
class StitchResult:
    ok: bool
    equirectangular: NDArray[np.uint8] | None
    worker_backend: str
    warning: str | None = None


def _quat_to_rot_matrix(qw: float, qx: float, qy: float, qz: float) -> NDArray[np.float32]:
    norm = math.sqrt(qw * qw + qx * qx + qy * qy + qz * qz)
    if norm < 1e-8:
        return np.eye(3, dtype=np.float32)
    w, x, y, z = qw / norm, qx / norm, qy / norm, qz / norm
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ],
        dtype=np.float32,
    )


class Insta360MediaSdkAdapter:
    """Isolated worker boundary keeping proprietary Ubuntu 22.04/Win SDK out of safety kernel."""

    def __init__(self, sdk_binary_path: Path | None = None) -> None:
        self._sdk_binary_path = sdk_binary_path

    def stitch_insv(self, input_path: Path, output_path: Path) -> StitchResult:
        if self._sdk_binary_path is None or not self._sdk_binary_path.is_file():
            return StitchResult(
                ok=False,
                equirectangular=None,
                worker_backend="insta360_media_sdk_isolated",
                warning="SDK_BINARY_UNAVAILABLE_FALLBACK_TO_OPEN_DUAL_FISHEYE",
            )
        return StitchResult(
            ok=True,
            equirectangular=None,
            worker_backend="insta360_media_sdk_isolated",
        )


class OpenDualFisheyeAdapter:
    """Open dual-fisheye stitcher with MEI projection, IMU gravity leveling & rolling-shutter fix."""

    def __init__(
        self,
        front_cal: MeiLensCalibration,
        back_cal: MeiLensCalibration,
        *,
        readout_time_s: float = 0.012,
    ) -> None:
        self._front = front_cal
        self._back = back_cal
        self._readout_time_s = readout_time_s

    def stitch_pair(
        self,
        front_img: NDArray[np.uint8],
        back_img: NDArray[np.uint8],
        *,
        out_width: int = 256,
        out_height: int = 128,
        imu_quat_wxyz: tuple[float, float, float, float] = (1.0, 0.0, 0.0, 0.0),
        angular_rate_pitch_rps: float = 0.0,
    ) -> NDArray[np.uint8]:
        """Project front+back hemispheres into gravity-leveled, RS-corrected equirectangular image."""
        rot = _quat_to_rot_matrix(*imu_quat_wxyz)
        u = (np.arange(out_width, dtype=np.float32) + 0.5) / out_width
        v = (np.arange(out_height, dtype=np.float32) + 0.5) / out_height
        lon = (u - 0.5) * (2.0 * np.pi)
        # Per-scanline rolling-shutter pitch compensation
        rs_pitch = ((v - 0.5) * self._readout_time_s * angular_rate_pitch_rps).reshape(out_height, 1)
        lat = (0.5 - v).reshape(out_height, 1) * np.pi + rs_pitch

        lon_g = np.broadcast_to(lon.reshape(1, out_width), (out_height, out_width))
        cos_lat = np.cos(lat)
        wx = cos_lat * np.cos(lon_g)
        wy = cos_lat * np.sin(lon_g)
        wz = np.broadcast_to(np.sin(lat), (out_height, out_width))

        # Apply IMU gravity leveling rotation
        rx = rot[0, 0] * wx + rot[0, 1] * wy + rot[0, 2] * wz
        ry = rot[1, 0] * wx + rot[1, 1] * wy + rot[1, 2] * wz
        rz = rot[2, 0] * wx + rot[2, 1] * wy + rot[2, 2] * wz

        out = np.zeros((out_height, out_width, 3), dtype=np.uint8)
        fh, fw = front_img.shape[:2]
        bh, bw = back_img.shape[:2]

        def _project(mask: NDArray[np.bool_], img: NDArray[np.uint8], cal: MeiLensCalibration, sign: float, w: int, h: int) -> None:
            if not np.any(mask):
                return
            zc = sign * rx[mask]
            xc = sign * ry[mask]
            yc = -rz[mask]
            denom = np.maximum(zc + cal.xi, 1e-4)
            px = np.clip((cal.fx * (xc / denom) + cal.cx).round().astype(np.int32), 0, w - 1)
            py = np.clip((cal.fy * (yc / denom) + cal.cy).round().astype(np.int32), 0, h - 1)
            out[mask] = img[py, px]

        m_front = rx >= 0.0
        _project(m_front, front_img, self._front, 1.0, fw, fh)
        _project(~m_front, back_img, self._back, -1.0, bw, bh)
        return out
