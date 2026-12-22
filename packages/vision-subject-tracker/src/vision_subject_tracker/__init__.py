"""Public API for vision-subject-tracker (Sprint 12)."""

from vision_subject_tracker.action_events import (
    ActionEventDetector,
    ActionEventRecord,
    SubjectKinematicSample,
)
from vision_subject_tracker.live_pose_provider import (
    BeaconPoseProvider,
    LiveVisionPoseProvider,
    VisionObservation,
    VisionTargetPose,
)
from vision_subject_tracker.reid import (
    EphemeralReIdManager,
    ReIdCandidate,
    ReIdDecision,
)
from vision_subject_tracker.tracker360 import (
    Detection360,
    EquirectDetectorAdapter,
    Track360,
    WrapSafeByteTracker360,
    angular_diff_deg,
    bbox_to_spherical_deg,
    pad_equirect_seam,
    wrap_angle_deg,
)

__all__ = [
    "ActionEventDetector",
    "ActionEventRecord",
    "BeaconPoseProvider",
    "Detection360",
    "EphemeralReIdManager",
    "EquirectDetectorAdapter",
    "LiveVisionPoseProvider",
    "ReIdCandidate",
    "ReIdDecision",
    "SubjectKinematicSample",
    "Track360",
    "VisionObservation",
    "VisionTargetPose",
    "WrapSafeByteTracker360",
    "angular_diff_deg",
    "bbox_to_spherical_deg",
    "pad_equirect_seam",
    "wrap_angle_deg",
]
