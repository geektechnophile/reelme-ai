"""Contract-typed 360° tracker over the kit's wrap-safe association engine (component C30).

The association maths lives in ``reliability_kit.tracking.tracker360``; this module keeps the
``SubjectClass``-typed detection/track records the rest of the pipeline expects and converts at
the boundary.
"""

from __future__ import annotations

from dataclasses import dataclass

from reliability_kit.tracking.tracker360 import (
    Detection360 as KitDetection360,
)
from reliability_kit.tracking.tracker360 import EquirectDetectorAdapter
from reliability_kit.tracking.tracker360 import Track360 as KitTrack360
from reliability_kit.tracking.tracker360 import (
    WrapSafeByteTracker360 as _KitTracker,
)
from reliability_kit.tracking.tracker360 import angular_diff_deg as angular_diff_deg
from reliability_kit.tracking.tracker360 import (
    bbox_to_spherical_deg as bbox_to_spherical_deg,
)
from reliability_kit.tracking.tracker360 import pad_equirect_seam as pad_equirect_seam
from reliability_kit.tracking.tracker360 import wrap_angle_deg as wrap_angle_deg

from drone_contracts.enums import SubjectClass

__all__ = [
    "Detection360",
    "EquirectDetectorAdapter",
    "Track360",
    "WrapSafeByteTracker360",
    "angular_diff_deg",
    "bbox_to_spherical_deg",
    "pad_equirect_seam",
    "wrap_angle_deg",
]


@dataclass(frozen=True, slots=True)
class Detection360:
    subject_class: SubjectClass
    x1: float
    y1: float
    x2: float
    y2: float
    confidence: float
    appearance_vec: tuple[float, ...] = ()
    range_m: float | None = None

    def to_kit(self) -> KitDetection360:
        return KitDetection360(
            subject_class=str(self.subject_class),
            x1=self.x1,
            y1=self.y1,
            x2=self.x2,
            y2=self.y2,
            confidence=self.confidence,
            appearance_vec=self.appearance_vec,
            range_m=self.range_m,
        )


@dataclass(frozen=True, slots=True)
class Track360:
    track_id: int
    subject_class: SubjectClass
    yaw_deg: float
    pitch_deg: float
    yaw_rate_dps: float
    pitch_rate_dps: float
    confidence: float
    bbox_xyxy: tuple[float, float, float, float]
    range_m: float | None
    age_frames: int
    misses: int

    @classmethod
    def from_kit(cls, track: KitTrack360) -> Track360:
        return cls(
            track_id=track.track_id,
            subject_class=SubjectClass(track.subject_class),
            yaw_deg=track.yaw_deg,
            pitch_deg=track.pitch_deg,
            yaw_rate_dps=track.yaw_rate_dps,
            pitch_rate_dps=track.pitch_rate_dps,
            confidence=track.confidence,
            bbox_xyxy=track.bbox_xyxy,
            range_m=track.range_m,
            age_frames=track.age_frames,
            misses=track.misses,
        )


class WrapSafeByteTracker360:
    """Two-stage high/low-confidence tracker preserving the typed public surface."""

    def __init__(
        self,
        *,
        high_conf_thresh: float = 0.5,
        low_conf_thresh: float = 0.15,
        match_gate_deg: float = 22.0,
        max_misses: int = 30,
    ) -> None:
        self._tracker = _KitTracker(
            high_conf_thresh=high_conf_thresh,
            low_conf_thresh=low_conf_thresh,
            match_gate_deg=match_gate_deg,
            max_misses=max_misses,
        )

    @property
    def selected_track_id(self) -> int | None:
        return self._tracker.selected_track_id

    def select_subject(self, track_id: int | None) -> None:
        """Bind active SubjectSelection ID from Operator PWA."""
        self._tracker.select_subject(track_id)

    def update(
        self,
        detections: list[Detection360],
        *,
        frame_width: int,
        frame_height: int,
        dt_s: float = 0.1,
    ) -> list[Track360]:
        tracks = self._tracker.update(
            [det.to_kit() for det in detections],
            frame_width=frame_width,
            frame_height=frame_height,
            dt_s=dt_s,
        )
        return [Track360.from_kit(track) for track in tracks]

    def get_selected_track(self) -> Track360 | None:
        track = self._tracker.get_selected_track()
        return None if track is None else Track360.from_kit(track)


DetectorProtocol = EquirectDetectorAdapter
