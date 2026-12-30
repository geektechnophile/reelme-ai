"""Pose & velocity-spike action detector over the contract enums (component C33 adapter).

The peak maths lives in ``reliability_kit.media.actions``; this module maps the contract's
``ActionEventType`` onto it so the tracker keeps its typed record surface.
"""

from __future__ import annotations

from dataclasses import dataclass

from reliability_kit.media.actions import ActionPeakDetector, KinematicSample

from drone_contracts.enums import ActionEventType


@dataclass(frozen=True, slots=True)
class SubjectKinematicSample:
    utc_ns: int
    vx_mps: float
    vy_mps: float
    vz_mps: float
    heading_deg: float
    wrist_above_head: bool = False
    is_summit_plateau: bool = False

    def to_kinematic_sample(self) -> KinematicSample:
        return KinematicSample(
            utc_ns=self.utc_ns,
            vx_mps=self.vx_mps,
            vy_mps=self.vy_mps,
            vz_mps=self.vz_mps,
            heading_deg=self.heading_deg,
            wrist_above_head=self.wrist_above_head,
            is_summit_plateau=self.is_summit_plateau,
        )


@dataclass(frozen=True, slots=True)
class ActionEventRecord:
    event_type: ActionEventType
    utc_ns: int
    confidence: float
    reel_hint: str


class ActionEventDetector:
    """Emits JUMP, SPRINT_PEAK, HARD_TURN, SUMMIT_STOP & ARM_WAVE events with hysteresis."""

    def __init__(
        self,
        *,
        jump_vz_mps: float = 2.0,
        sprint_speed_mps: float = 8.0,
        hard_turn_dps: float = 95.0,
        stop_speed_mps: float = 0.4,
    ) -> None:
        self._detector = ActionPeakDetector(
            jump_vz_mps=jump_vz_mps,
            sprint_speed_mps=sprint_speed_mps,
            hard_turn_dps=hard_turn_dps,
            stop_speed_mps=stop_speed_mps,
        )

    def process(self, sample: SubjectKinematicSample) -> list[ActionEventRecord]:
        return [
            ActionEventRecord(
                event_type=ActionEventType(peak.event_type),
                utc_ns=peak.utc_ns,
                confidence=peak.confidence,
                reel_hint=peak.reel_hint,
            )
            for peak in self._detector.process(sample.to_kinematic_sample())
        ]
