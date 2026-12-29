"""Unit tests for vision-subject-tracker: ±180° ByteTrack, ephemeral Re-ID, fusion & ActionEvents (S12)."""

import numpy as np
import pytest

from drone_contracts.common import DualTimestamp
from drone_contracts.enums import ActionEventType, ClockSource, CoordinateFrame, SubjectClass
from vision_subject_tracker import (
    ActionEventDetector,
    Detection360,
    EphemeralReIdManager,
    LiveVisionPoseProvider,
    ReIdCandidate,
    SubjectKinematicSample,
    VisionObservation,
    VisionTargetPose,
    WrapSafeByteTracker360,
    pad_equirect_seam,
)


def _ts(ns: int) -> DualTimestamp:
    return DualTimestamp(
        monotonic_ns=ns,
        utc_wall_ns=1_700_000_000_000_000_000 + ns,
        clock_source=ClockSource.COMPANION_NTP,
        clock_uncertainty_ms=0.5,
    )


def test_wrap_safe_bytetrack_retains_id_across_180_seam() -> None:
    frame = np.zeros((32, 64, 3), dtype=np.uint8)
    frame[:, 0] = 11
    frame[:, -1] = 22
    padded = pad_equirect_seam(frame, pad_px=4)
    assert padded.shape == (32, 72, 3)
    assert int(padded[0, 3, 0]) == 22 and int(padded[0, -4, 0]) == 11

    tracker = WrapSafeByteTracker360(match_gate_deg=25.0)
    # Person starts near +175° (right edge of 3600px frame)
    t1 = tracker.update(
        [Detection360(SubjectClass.PERSON, 3530, 400, 3570, 700, 0.9)],
        frame_width=3600,
        frame_height=1800,
    )
    assert len(t1) == 1
    orig_id = t1[0].track_id
    tracker.select_subject(orig_id)

    # Crosses rear seam to -175° (left edge) -> MUST keep identical track ID!
    t2 = tracker.update(
        [Detection360(SubjectClass.PERSON, 30, 400, 70, 700, 0.85)],
        frame_width=3600,
        frame_height=1800,
    )
    assert len(t2) == 1 and t2[0].track_id == orig_id
    sel = tracker.get_selected_track()
    assert sel is not None and sel.track_id == orig_id and sel.yaw_deg < -170.0


def test_ephemeral_reid_occlusion_relock_ambiguity_and_purge() -> None:
    reid = EphemeralReIdManager("sess_1")
    reid.enroll((1.0, 0.0, 0.0, 0.0), yaw_deg=10.0)
    assert reid.has_stored_embedding is True

    # Full occlusion behind pillar for 3 s -> HOLD_SEARCH
    hold = reid.resolve([], now_s=1.0)
    assert hold.status == "HOLD_SEARCH"
    # Subject reappears 1.2 s later -> RELOCKED <=2.0 s
    relock = reid.resolve([ReIdCandidate(7, 15.0, (0.98, 0.05, 0.0, 0.0))], now_s=2.2)
    assert relock.status == "RELOCKED" and relock.selected_track_id == 7 and relock.elapsed_occlusion_s <= 2.0

    # Crowd crossing: 2 nearly identical candidates -> AMBIGUOUS_PROMPT_PILOT
    amb = reid.resolve(
        [
            ReIdCandidate(7, 15.0, (0.95, 0.1, 0.0, 0.0)),
            ReIdCandidate(9, 18.0, (0.94, 0.12, 0.0, 0.0)),
        ],
        now_s=3.0,
    )
    assert amb.status == "AMBIGUOUS_PROMPT_PILOT" and amb.selected_track_id is None
    assert set(amb.candidate_ids) == {7, 9}

    # Session close -> DPDP purge erases embedding
    reid.purge()
    assert reid.has_stored_embedding is False
    assert reid.resolve([ReIdCandidate(7, 15.0, (1.0, 0.0, 0.0, 0.0))], now_s=4.0).status == "PURGED"
    with pytest.raises(RuntimeError):
        reid.enroll((1.0, 0.0, 0.0, 0.0), yaw_deg=0.0)


class _DummyBeacon:
    def __init__(self, pose: VisionTargetPose | None) -> None:
        self._pose = pose

    def get_beacon_pose(self, now_monotonic_ns: int) -> VisionTargetPose | None:
        return self._pose


def test_live_vision_beacon_fusion_and_action_events() -> None:
    bcn_pose = VisionTargetPose(_ts(100), CoordinateFrame.BODY_FLU, 5.2, 0.1, 0.0, 0.9, "ble_beacon", range_sigma_m=0.2)
    prov = LiveVisionPoseProvider(beacon=_DummyBeacon(bcn_pose))
    assert prov.provider_name == "live_vision_beacon_fusion"

    # Beacon-only when vision absent
    only_b = prov.get_pose_at(100)
    assert only_b is not None and only_b.source == "ble_beacon"

    # Vision w/ monocular fallback + beacon fusion
    prov.push_vision(VisionObservation(_ts(100), 0.0, 0.0, 120.0, 1080, None, 0.85, 20.0, (1.0, 0.0, 0.0)))
    fused = prov.get_pose_at(100)
    assert fused is not None and fused.source == "fused_vision_beacon" and fused.range_sigma_m < 0.25

    # Dual drop -> None (Arbiter enters HOVER)
    dual_loss = LiveVisionPoseProvider(beacon=_DummyBeacon(None))
    dual_loss.push_vision(VisionObservation(_ts(100), 0.0, 0.0, 120.0, 1080, 5.0, 0.1, 10.0))
    assert dual_loss.get_pose_at(100) is None

    # ActionEvent detector fires JUMP, SPRINT_PEAK, ARM_WAVE, HARD_TURN, SUMMIT_STOP
    det = ActionEventDetector()
    ev1 = det.process(SubjectKinematicSample(0, 12.0, 0.0, 2.5, 0.0, wrist_above_head=True, is_summit_plateau=False))
    types1 = {e.event_type for e in ev1}
    assert {ActionEventType.JUMP, ActionEventType.SPRINT_PEAK, ActionEventType.ARM_WAVE} <= types1

    ev2 = det.process(SubjectKinematicSample(200_000_000, 0.1, 0.0, 0.0, 45.0, is_summit_plateau=True))
    assert ActionEventType.SUMMIT_STOP in {e.event_type for e in ev2}

    det2 = ActionEventDetector()
    det2.process(SubjectKinematicSample(0, 3.0, 0.0, 0.0, 0.0))
    ev3 = det2.process(SubjectKinematicSample(200_000_000, 3.0, 0.0, 0.0, 40.0))
    assert ActionEventType.HARD_TURN in {e.event_type for e in ev3}
