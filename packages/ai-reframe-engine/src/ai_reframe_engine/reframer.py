"""Spherical equirectangular -> rectilinear 9:16 reframer with IMU horizon leveling (S13-T3)."""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

MountType = Literal["GIMBAL_DAMPED", "RIGID"]


@dataclass(frozen=True, slots=True)
class ReframeKeyframe:
    time_s: float
    yaw_deg: float
    pitch_deg: float
    fov_deg: float = 82.0


def _wrap_diff_deg(b: float, a: float) -> float:
    return ((b - a + 180.0) % 360.0) - 180.0


def interpolate_keyframes(keyframes: list[ReframeKeyframe], time_s: float) -> ReframeKeyframe:
    """Cubic Hermite / smoothstep keyframe easing safe across the ±180° seam."""
    ordered = sorted(keyframes, key=lambda k: k.time_s)
    if time_s <= ordered[0].time_s:
        return ordered[0]
    if time_s >= ordered[-1].time_s:
        return ordered[-1]
    for a, b in itertools.pairwise(ordered):
        if a.time_s <= time_s <= b.time_s:
            u = (time_s - a.time_s) / max(1e-6, b.time_s - a.time_s)
            # Smooth cubic Hermite easing: 3u^2 - 2u^3
            e = u * u * (3.0 - 2.0 * u)
            yaw = ((a.yaw_deg + _wrap_diff_deg(b.yaw_deg, a.yaw_deg) * e + 180.0) % 360.0) - 180.0
            pitch = a.pitch_deg + (b.pitch_deg - a.pitch_deg) * e
            fov = a.fov_deg + (b.fov_deg - a.fov_deg) * e
            return ReframeKeyframe(time_s=time_s, yaw_deg=yaw, pitch_deg=pitch, fov_deg=fov)
    return ordered[-1]


def _euler_to_rot(yaw_deg: float, pitch_deg: float, roll_deg: float) -> NDArray[np.float32]:
    cy, sy = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    cp, sp = math.cos(math.radians(pitch_deg)), math.sin(math.radians(pitch_deg))
    cr, sr = math.cos(math.radians(roll_deg)), math.sin(math.radians(roll_deg))
    rz = np.array([[cy, -sy, 0.0], [sy, cy, 0.0], [0.0, 0.0, 1.0]], dtype=np.float32)
    ry = np.array([[cp, 0.0, sp], [0.0, 1.0, 0.0], [-sp, 0.0, cp]], dtype=np.float32)
    rx = np.array([[1.0, 0.0, 0.0], [0.0, cr, -sr], [0.0, sr, cr]], dtype=np.float32)
    return rz @ ry @ rx


def _quat_to_rot(qw: float, qx: float, qy: float, qz: float) -> NDArray[np.float32]:
    n = math.sqrt(qw * qw + qx * qx + qy * qy + qz * qz)
    if n < 1e-8:
        return np.eye(3, dtype=np.float32)
    w, x, y, z = qw / n, qx / n, qy / n, qz / n
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ],
        dtype=np.float32,
    )


def reframe_equirect_to_9x16(
    equirect: NDArray[np.uint8],
    *,
    keyframe: ReframeKeyframe,
    out_width: int = 1080,
    out_height: int = 1920,
    mount_type: MountType = "GIMBAL_DAMPED",
    imu_quat_wxyz: tuple[float, float, float, float] | None = None,
    fc_roll_pitch_deg: tuple[float, float] = (0.0, 0.0),
    backend: Literal["NUMPY_CPU", "CUDA_GRID_SAMPLE"] = "NUMPY_CPU",
) -> NDArray[np.uint8]:
    """Project equirectangular frame to horizon-leveled rectilinear 9:16 (BT.709-ready uint8)."""
    eh, ew = equirect.shape[:2]
    aspect = out_width / max(1, out_height)
    tan_half_v = math.tan(math.radians(keyframe.fov_deg) * 0.5)
    tan_half_h = tan_half_v * aspect

    nx = (np.arange(out_width, dtype=np.float32) + 0.5) / out_width * 2.0 - 1.0
    ny = 1.0 - (np.arange(out_height, dtype=np.float32) + 0.5) / out_height * 2.0
    gx, gy = np.meshgrid(nx * tan_half_h, ny * tan_half_v)

    # Camera ray pointing along +X
    dirs = np.stack([np.ones_like(gx), -gx, gy], axis=-1)
    norms = np.linalg.norm(dirs, axis=-1, keepdims=True)
    dirs = dirs / np.maximum(norms, 1e-6)

    cam_rot = _euler_to_rot(keyframe.yaw_deg, keyframe.pitch_deg, 0.0)
    # Camera imu_track quaternion always preferred; FC roll/pitch ONLY used when mount == RIGID
    if imu_quat_wxyz is not None:
        stab_rot = _quat_to_rot(*imu_quat_wxyz)
    elif mount_type == "RIGID":
        stab_rot = _euler_to_rot(0.0, fc_roll_pitch_deg[1], fc_roll_pitch_deg[0])
    else:
        stab_rot = np.eye(3, dtype=np.float32)

    rot = stab_rot @ cam_rot
    world_dirs = np.einsum("ij,hwj->hwi", rot, dirs)
    lon = np.arctan2(-world_dirs[..., 1], world_dirs[..., 0])
    lat = np.arcsin(np.clip(world_dirs[..., 2], -1.0, 1.0))

    # Wrap-safe horizontal pixel sampling across ±180° seam
    px = (((lon / (2.0 * np.pi) + 0.5) * ew).astype(np.int32)) % ew
    py = np.clip(((0.5 - lat / np.pi) * (eh - 1)).round().astype(np.int32), 0, eh - 1)
    sampled: NDArray[np.uint8] = equirect[py, px]
    return sampled
