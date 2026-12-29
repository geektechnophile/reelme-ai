"""Live closed-loop 360° vision + wearable BLE/UWB/GPS beacon TargetPoseProvider (S12-T3)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

from drone_contracts.common import DualTimestamp
from drone_contracts.enums import CoordinateFrame


@dataclass(frozen=True, slots=True)
class VisionTargetPose:
    """Structural match to apps.drone_reel_me.follow_controller.TargetPose (zero layer leak)."""

    timestamp: DualTimestamp
    frame_id: CoordinateFrame
    x_m: float
    y_m: float
    z_m: float
    confidence: float
    source: str
    range_sigma_m: float = 0.5
    fallback_hover: bool = False


class BeaconPoseProvider(Protocol):
    def get_beacon_pose(self, now_monotonic_ns: int) -> VisionTargetPose | None: ...


@dataclass(frozen=True, slots=True)
class VisionObservation:
    timestamp: DualTimestamp
    yaw_deg: float
    pitch_deg: float
    bbox_height_px: float
    frame_height_px: int
    depth_range_m: float | None
    confidence: float
    inference_latency_ms: float
    est_vel_xyz_mps: tuple[float, float, float] = (0.0, 0.0, 0.0)


class LiveVisionPoseProvider:
    """Replaces /sim/subject_gt by fusing spherical vision, range/mono fallback & optional beacon."""

    def __init__(
        self,
        *,
        camera_extrinsic_xyz_m: tuple[float, float, float] = (0.0, 0.0, 0.08),
        ref_subject_height_m: float = 1.72,
        confidence_floor: float = 0.35,
        beacon: BeaconPoseProvider | None = None,
    ) -> None:
        self._extrinsic = camera_extrinsic_xyz_m
        self._ref_height_m = ref_subject_height_m
        self._conf_floor = confidence_floor
        self._beacon = beacon
        self._latest_vision: VisionObservation | None = None

    @property
    def provider_name(self) -> str:
        return "live_vision_beacon_fusion"

    def push_vision(self, obs: VisionObservation) -> None:
        self._latest_vision = obs

    def get_pose_at(self, now_monotonic_ns: int) -> VisionTargetPose | None:
        vis_pose = self._vision_to_body_pose()
        bcn_pose = self._beacon.get_beacon_pose(now_monotonic_ns) if self._beacon else None

        vis_ok = vis_pose is not None and vis_pose.confidence >= self._conf_floor
        bcn_ok = bcn_pose is not None and bcn_pose.confidence >= self._conf_floor

        if not vis_ok and not bcn_ok:
            return None
        if vis_ok and not bcn_ok:
            return vis_pose
        if bcn_ok and not vis_ok:
            return bcn_pose

        assert vis_pose is not None and bcn_pose is not None
        # Inverse-variance weighted fusion favoring tighter range estimate
        wv = 1.0 / max(0.05, vis_pose.range_sigma_m**2)
        wb = 1.0 / max(0.05, bcn_pose.range_sigma_m**2)
        wt = wv + wb
        return VisionTargetPose(
            timestamp=vis_pose.timestamp,
            frame_id=CoordinateFrame.BODY_FLU,
            x_m=(wv * vis_pose.x_m + wb * bcn_pose.x_m) / wt,
            y_m=(wv * vis_pose.y_m + wb * bcn_pose.y_m) / wt,
            z_m=(wv * vis_pose.z_m + wb * bcn_pose.z_m) / wt,
            confidence=min(1.0, (vis_pose.confidence * wv + bcn_pose.confidence * wb) / wt),
            source="fused_vision_beacon",
            range_sigma_m=math.sqrt(1.0 / wt),
        )

    def _vision_to_body_pose(self) -> VisionTargetPose | None:
        obs = self._latest_vision
        if obs is None:
            return None
        if obs.depth_range_m is not None and obs.depth_range_m > 0.2:
            rng = obs.depth_range_m
            sigma = 0.25
        else:
            # Calibrated monocular pinhole height fallback with explicit uncertainty sigma
            angular_h = max(0.02, (obs.bbox_height_px / max(1, obs.frame_height_px)) * math.pi)
            rng = max(0.5, min(40.0, self._ref_height_m / angular_h))
            sigma = rng * 0.25

        yaw = math.radians(obs.yaw_deg)
        pitch = math.radians(obs.pitch_deg)
        dt_s = max(0.0, obs.inference_latency_ms / 1000.0)
        ex, ey, ez = self._extrinsic
        cx = rng * math.cos(pitch) * math.cos(yaw) + ex + obs.est_vel_xyz_mps[0] * dt_s
        cy = rng * math.cos(pitch) * math.sin(yaw) + ey + obs.est_vel_xyz_mps[1] * dt_s
        cz = rng * math.sin(pitch) + ez + obs.est_vel_xyz_mps[2] * dt_s
        return VisionTargetPose(
            timestamp=obs.timestamp,
            frame_id=CoordinateFrame.BODY_FLU,
            x_m=cx,
            y_m=cy,
            z_m=cz,
            confidence=obs.confidence,
            source="live_vision_360",
            range_sigma_m=sigma,
        )
