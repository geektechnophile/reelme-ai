"""Wrap-around 360° multi-class tracking with angular wrap-safe association (component C30).

Panoramic perception has one failure mode that ordinary trackers do not: the +/-180 degree seam.
A subject walking across the back of the sphere jumps from +179 to -179, and a Euclidean distance
on those numbers reports a 358-degree move. Every comparison here therefore goes through
``angular_diff_deg``, and frames are seam-padded before detection.

The subject class is a plain string so the tracker works for any taxonomy; the caller supplies
labels and gets them back unchanged.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from numpy.typing import NDArray


def wrap_angle_deg(angle_deg: float) -> float:
    """Normalise an angle into [-180, 180)."""
    return ((angle_deg + 180.0) % 360.0) - 180.0


def angular_diff_deg(target_deg: float, current_deg: float) -> float:
    """Signed shortest angular distance across the +/-180 seam."""
    return ((target_deg - current_deg + 180.0) % 360.0) - 180.0


def bbox_to_spherical_deg(
    *,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    frame_width: int,
    frame_height: int,
) -> tuple[float, float]:
    """Convert normalized/pixel equirectangular bbox centroid to spherical (yaw_deg, pitch_deg)."""
    cx = (x1 + x2) * 0.5
    cy = (y1 + y2) * 0.5
    yaw = wrap_angle_deg((cx / max(1, frame_width) - 0.5) * 360.0)
    pitch = max(-90.0, min(90.0, (0.5 - cy / max(1, frame_height)) * 180.0))
    return (yaw, pitch)


@dataclass(frozen=True, slots=True)
class Detection360:
    subject_class: str
    x1: float
    y1: float
    x2: float
    y2: float
    confidence: float
    appearance_vec: tuple[float, ...] = ()
    range_m: float | None = None


@dataclass(frozen=True, slots=True)
class Track360:
    track_id: int
    subject_class: str
    yaw_deg: float
    pitch_deg: float
    yaw_rate_dps: float
    pitch_rate_dps: float
    confidence: float
    bbox_xyxy: tuple[float, float, float, float]
    range_m: float | None
    age_frames: int
    misses: int


class EquirectDetectorAdapter(Protocol):
    """Pluggable detector interface; the kit never chooses weights."""

    @property
    def weights_uri(self) -> str: ...
    def detect(self, frame: NDArray[np.uint8]) -> list[Detection360]: ...


def pad_equirect_seam(frame: NDArray[np.uint8], pad_px: int = 32) -> NDArray[np.uint8]:
    """Horizontally wrap-pad left/right frame borders to catch subjects straddling ±180° seam."""
    w = min(pad_px, frame.shape[1])
    if w <= 0:
        return frame
    left_wrap = frame[:, -w:, :]
    right_wrap = frame[:, :w, :]
    return np.concatenate([left_wrap, frame, right_wrap], axis=1)


class _AngularTrackState:
    def __init__(self, track_id: int, det: Detection360, yaw_deg: float, pitch_deg: float) -> None:
        self.track_id = track_id
        self.subject_class = det.subject_class
        self.yaw_deg = yaw_deg
        self.pitch_deg = pitch_deg
        self.yaw_rate_dps = 0.0
        self.pitch_rate_dps = 0.0
        self.confidence = det.confidence
        self.bbox = (det.x1, det.y1, det.x2, det.y2)
        self.range_m = det.range_m
        self.age = 1
        self.misses = 0

    def predict(self, dt_s: float) -> None:
        self.yaw_deg = wrap_angle_deg(self.yaw_deg + self.yaw_rate_dps * dt_s)
        self.pitch_deg = max(-90.0, min(90.0, self.pitch_deg + self.pitch_rate_dps * dt_s))

    def update(self, det: Detection360, meas_yaw: float, meas_pitch: float, dt_s: float) -> None:
        err_yaw = angular_diff_deg(meas_yaw, self.yaw_deg)
        err_pitch = meas_pitch - self.pitch_deg
        alpha, beta = 0.65, 0.25
        self.yaw_deg = wrap_angle_deg(self.yaw_deg + alpha * err_yaw)
        self.pitch_deg = max(-90.0, min(90.0, self.pitch_deg + alpha * err_pitch))
        if dt_s > 1e-4:
            self.yaw_rate_dps += beta * (err_yaw / dt_s)
            self.pitch_rate_dps += beta * (err_pitch / dt_s)
        self.subject_class = det.subject_class
        self.confidence = det.confidence
        self.bbox = (det.x1, det.y1, det.x2, det.y2)
        self.range_m = det.range_m
        self.age += 1
        self.misses = 0

    def snapshot(self) -> Track360:
        return Track360(
            track_id=self.track_id,
            subject_class=self.subject_class,
            yaw_deg=self.yaw_deg,
            pitch_deg=self.pitch_deg,
            yaw_rate_dps=self.yaw_rate_dps,
            pitch_rate_dps=self.pitch_rate_dps,
            confidence=self.confidence,
            bbox_xyxy=self.bbox,
            range_m=self.range_m,
            age_frames=self.age,
            misses=self.misses,
        )


class WrapSafeByteTracker360:
    """Two-stage high/low-confidence association on spherical wrap-safe coordinates."""

    def __init__(
        self,
        *,
        high_conf_thresh: float = 0.5,
        low_conf_thresh: float = 0.15,
        match_gate_deg: float = 22.0,
        max_misses: int = 30,
    ) -> None:
        self._high = high_conf_thresh
        self._low = low_conf_thresh
        self._gate_deg = match_gate_deg
        self._max_misses = max_misses
        self._next_id = 1
        self._tracks: dict[int, _AngularTrackState] = {}
        self.selected_track_id: int | None = None

    def select_subject(self, track_id: int | None) -> None:
        """Bind the operator's current subject selection."""
        self.selected_track_id = track_id

    def update(
        self,
        detections: list[Detection360],
        *,
        frame_width: int,
        frame_height: int,
        dt_s: float = 0.1,
    ) -> list[Track360]:
        for tr in self._tracks.values():
            tr.predict(dt_s)

        high_dets = [d for d in detections if d.confidence >= self._high]
        low_dets = [d for d in detections if self._low <= d.confidence < self._high]
        unmatched_ids = set(self._tracks.keys())

        unmatched_high = self._associate(high_dets, unmatched_ids, frame_width, frame_height, dt_s)
        self._associate(low_dets, unmatched_ids, frame_width, frame_height, dt_s)

        for tid in list(unmatched_ids):
            tr = self._tracks[tid]
            tr.misses += 1
            if tr.misses > self._max_misses:
                del self._tracks[tid]

        for det, yaw, pitch in unmatched_high:
            tid = self._next_id
            self._next_id += 1
            self._tracks[tid] = _AngularTrackState(tid, det, yaw, pitch)

        return [tr.snapshot() for tr in sorted(self._tracks.values(), key=lambda t: t.track_id)]

    def get_selected_track(self) -> Track360 | None:
        if self.selected_track_id is None:
            return None
        tr = self._tracks.get(self.selected_track_id)
        return tr.snapshot() if tr is not None else None

    def _associate(
        self,
        dets: list[Detection360],
        unmatched_ids: set[int],
        frame_width: int,
        frame_height: int,
        dt_s: float,
    ) -> list[tuple[Detection360, float, float]]:
        unmatched_dets: list[tuple[Detection360, float, float]] = []
        for det in dets:
            yaw, pitch = bbox_to_spherical_deg(
                x1=det.x1, y1=det.y1, x2=det.x2, y2=det.y2, frame_width=frame_width, frame_height=frame_height
            )
            best_id: int | None = None
            best_dist = math.inf
            for tid in unmatched_ids:
                tr = self._tracks[tid]
                if tr.subject_class != det.subject_class:
                    continue
                d_yaw = angular_diff_deg(yaw, tr.yaw_deg)
                d_pitch = pitch - tr.pitch_deg
                dist = math.hypot(d_yaw, d_pitch)
                if dist <= self._gate_deg and dist < best_dist:
                    best_dist = dist
                    best_id = tid
            if best_id is not None:
                self._tracks[best_id].update(det, yaw, pitch, dt_s)
                unmatched_ids.remove(best_id)
            else:
                unmatched_dets.append((det, yaw, pitch))
        return unmatched_dets
