"""6-face cubemap sync queue, c6x1 compositor, exposure matching & equirectangular projection (S10-T2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from reliability_kit.media.encoders import EncoderAdapter

FaceName = Literal["front", "right", "back", "left", "up", "down"]
C6X1_FACE_ORDER: tuple[FaceName, ...] = ("front", "right", "back", "left", "up", "down")


@dataclass(frozen=True, slots=True)
class FaceFrame:
    face: FaceName
    frame_id: int
    timestamp_ns: int
    image: NDArray[np.uint8]  # shape (H, W, 3)


@dataclass(frozen=True, slots=True)
class SyncedCubemapSet:
    frame_id: int
    faces: dict[FaceName, NDArray[np.uint8]]
    clock_skew_ms: float
    degraded: bool
    warnings: tuple[str, ...]


class FrameSyncQueue:
    """Synchronizes 6 cubemap camera streams within max_skew_ms; degrades visibly if face missing."""

    def __init__(self, *, max_skew_ms: float = 1.0) -> None:
        self._max_skew_ms = max_skew_ms
        self._buffers: dict[int, dict[FaceName, FaceFrame]] = {}

    def push(self, frame: FaceFrame) -> SyncedCubemapSet | None:
        bucket = self._buffers.setdefault(frame.frame_id, {})
        bucket[frame.face] = frame
        if len(bucket) == len(C6X1_FACE_ORDER):
            return self._finalize(frame.frame_id)
        return None

    def flush_incomplete(self, frame_id: int) -> SyncedCubemapSet | None:
        if frame_id not in self._buffers:
            return None
        return self._finalize(frame_id)

    def _finalize(self, frame_id: int) -> SyncedCubemapSet:
        bucket = self._buffers.pop(frame_id)
        warnings: list[str] = []
        timestamps = [f.timestamp_ns for f in bucket.values()]
        skew_ms = ((max(timestamps) - min(timestamps)) / 1_000_000.0) if len(timestamps) >= 2 else 0.0
        if skew_ms > self._max_skew_ms:
            warnings.append(f"CLOCK_SKEW_EXCEEDED:{skew_ms:.3f}ms")

        ref_shape = next(iter(bucket.values())).image.shape
        out_faces: dict[FaceName, NDArray[np.uint8]] = {}
        degraded = False
        for name in C6X1_FACE_ORDER:
            ff = bucket.get(name)
            if ff is None or ff.image.size == 0 or not np.isfinite(ff.image).all():
                degraded = True
                warnings.append(f"MISSING_OR_CORRUPT_FACE:{name}")
                # Neutral gray placeholder (never silent black freeze)
                out_faces[name] = np.full(ref_shape, 128, dtype=np.uint8)
            else:
                out_faces[name] = ff.image
        return SyncedCubemapSet(
            frame_id=frame_id,
            faces=out_faces,
            clock_skew_ms=skew_ms,
            degraded=degraded,
            warnings=tuple(warnings),
        )


def exposure_match_gain(faces: dict[FaceName, NDArray[np.uint8]]) -> dict[FaceName, NDArray[np.uint8]]:
    """Match mean luminance gain across all 6 faces to eliminate visible border exposure seams."""
    means = {name: max(1.0, float(arr.mean())) for name, arr in faces.items()}
    target = float(np.median(list(means.values())))
    matched: dict[FaceName, NDArray[np.uint8]] = {}
    for name, arr in faces.items():
        gain = max(0.5, min(2.0, target / means[name]))
        matched[name] = np.clip(arr.astype(np.float32) * gain, 0.0, 255.0).astype(np.uint8)
    return matched


def feather_seam_blend(strip: NDArray[np.uint8], *, face_size: int, overlap_px: int = 4) -> NDArray[np.uint8]:
    """Apply linear overlap feathering across horizontal face boundaries in a c6x1 strip."""
    out = strip.astype(np.float32).copy()
    w = max(1, min(overlap_px, face_size // 4))
    for i in range(1, len(C6X1_FACE_ORDER)):
        seam_x = i * face_size
        if seam_x - w < 0 or seam_x + w > out.shape[1]:
            continue
        left_edge = out[:, seam_x - w : seam_x, :].copy()
        right_edge = out[:, seam_x : seam_x + w, :].copy()
        alpha = np.linspace(0.0, 1.0, w, dtype=np.float32).reshape(1, w, 1)
        out[:, seam_x - w : seam_x, :] = (1.0 - alpha * 0.5) * left_edge + (alpha * 0.5) * right_edge
        out[:, seam_x : seam_x + w, :] = (0.5 - alpha * 0.5) * left_edge + (0.5 + alpha * 0.5) * right_edge
    return np.clip(out, 0.0, 255.0).astype(np.uint8)


def compose_c6x1(
    synced: SyncedCubemapSet,
    *,
    match_exposure: bool = True,
    feather_px: int = 4,
) -> NDArray[np.uint8]:
    """Compose explicit 6-face c6x1 horizontal cubemap strip (front, right, back, left, up, down)."""
    faces = exposure_match_gain(synced.faces) if match_exposure else synced.faces
    ordered = [faces[name] for name in C6X1_FACE_ORDER]
    strip = np.concatenate(ordered, axis=1)
    if feather_px > 0:
        strip = feather_seam_blend(strip, face_size=ordered[0].shape[1], overlap_px=feather_px)
    return strip


def c6x1_to_equirectangular(
    strip: NDArray[np.uint8],
    *,
    out_width: int = 3840,
    out_height: int = 1920,
) -> NDArray[np.uint8]:
    """Vectorized spherical projection from c6x1 cubemap strip to 2:1 equirectangular frame."""
    face_size = strip.shape[0]
    faces = [strip[:, i * face_size : (i + 1) * face_size, :] for i in range(6)]
    # 0:front(+x), 1:right(-y), 2:back(-x), 3:left(+y), 4:up(+z), 5:down(-z)

    u = (np.arange(out_width, dtype=np.float32) + 0.5) / out_width
    v = (np.arange(out_height, dtype=np.float32) + 0.5) / out_height
    lon = (u - 0.5) * (2.0 * np.pi)
    lat = (0.5 - v) * np.pi

    lon_g, lat_g = np.meshgrid(lon, lat)
    cos_lat = np.cos(lat_g)
    dx = cos_lat * np.cos(lon_g)
    dy = -cos_lat * np.sin(lon_g)
    dz = np.sin(lat_g)

    adx, ady, adz = np.abs(dx), np.abs(dy), np.abs(dz)
    out = np.zeros((out_height, out_width, 3), dtype=np.uint8)

    def _sample(mask: NDArray[np.bool_], face_idx: int, su: NDArray[np.float32], sv: NDArray[np.float32]) -> None:
        if not np.any(mask):
            return
        px = np.clip(((su[mask] + 1.0) * 0.5 * (face_size - 1)).round().astype(np.int32), 0, face_size - 1)
        py = np.clip(((1.0 - sv[mask]) * 0.5 * (face_size - 1)).round().astype(np.int32), 0, face_size - 1)
        out[mask] = faces[face_idx][py, px]

    m_front = (adx >= ady) & (adx >= adz) & (dx > 0)
    _sample(m_front, 0, -dy / np.maximum(adx, 1e-6), dz / np.maximum(adx, 1e-6))

    m_right = (ady > adx) & (ady >= adz) & (dy < 0)
    _sample(m_right, 1, -dx / np.maximum(ady, 1e-6), dz / np.maximum(ady, 1e-6))

    m_back = (adx >= ady) & (adx >= adz) & (dx < 0)
    _sample(m_back, 2, dy / np.maximum(adx, 1e-6), dz / np.maximum(adx, 1e-6))

    m_left = (ady > adx) & (ady >= adz) & (dy > 0)
    _sample(m_left, 3, dx / np.maximum(ady, 1e-6), dz / np.maximum(ady, 1e-6))

    m_up = (adz > adx) & (adz > ady) & (dz > 0)
    _sample(m_up, 4, -dy / np.maximum(adz, 1e-6), -dx / np.maximum(adz, 1e-6))

    m_down = (adz > adx) & (adz > ady) & (dz < 0)
    _sample(m_down, 5, -dy / np.maximum(adz, 1e-6), dx / np.maximum(adz, 1e-6))

    return out


def build_ffmpeg_v360_command(
    *,
    input_c6x1_path: str,
    output_mp4_path: str,
    encoder: EncoderAdapter,
    width: int = 3840,
    height: int = 1920,
    bitrate_mbps: float = 18.0,
) -> list[str]:
    """Generate production FFmpeg command converting c6x1 strip to 3840x1920 BT.709 equirect."""
    return [
        "ffmpeg", "-y",
        "-i", input_c6x1_path,
        "-vf", f"v360=input=c6x1:output=equirect:w={width}:h={height}",
        *encoder.ffmpeg_video_args(bitrate_mbps=bitrate_mbps),
        output_mp4_path,
    ]
