"""Kinematic action-peak detection for cut points (component C33).

The detector is pure signal processing over a pose/velocity stream: a jump spike, a sprint
peak, a hard turn (angular rate over a minimum speed, so a stationary pan does not count), an
arm wave and a summit stop (speed crossing down while on a plateau). Event names are strings
and confidences are fixed per detector, which is what lets the same detector drive cut points
in a reel editor and highlight detection in a sports product.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class KinematicSample:
    """One subject pose/velocity observation."""

    utc_ns: int
    vx_mps: float
    vy_mps: float
    vz_mps: float
    heading_deg: float
    wrist_above_head: bool = False
    is_summit_plateau: bool = False


@dataclass(frozen=True, slots=True)
class ActionPeak:
    """A detected moment worth cutting on."""

    event_type: str
    utc_ns: int
    confidence: float
    reel_hint: str


class ActionPeakDetector:
    """Emits jump / sprint / hard-turn / summit-stop / arm-wave peaks with hysteresis."""

    def __init__(
        self,
        *,
        jump_vz_mps: float = 2.0,
        sprint_speed_mps: float = 8.0,
        hard_turn_dps: float = 95.0,
        stop_speed_mps: float = 0.4,
    ) -> None:
        if min(jump_vz_mps, sprint_speed_mps, hard_turn_dps, stop_speed_mps) <= 0.0:
            raise ValueError("Action peak thresholds must be positive")
        self._jump_vz = jump_vz_mps
        self._sprint_v = sprint_speed_mps
        self._turn_dps = hard_turn_dps
        self._stop_v = stop_speed_mps
        self._prev: KinematicSample | None = None

    def process(self, sample: KinematicSample) -> list[ActionPeak]:
        events: list[ActionPeak] = []
        speed = math.hypot(sample.vx_mps, sample.vy_mps)

        if sample.vz_mps >= self._jump_vz:
            events.append(ActionPeak("JUMP", sample.utc_ns, 0.92, "slow_mo_ramp"))
        if speed >= self._sprint_v:
            events.append(ActionPeak("SPRINT_PEAK", sample.utc_ns, 0.90, "speed_whip"))
        if sample.wrist_above_head:
            events.append(ActionPeak("ARM_WAVE", sample.utc_ns, 0.88, "hero_hold"))

        if self._prev is not None:
            dt_s = max(1e-3, (sample.utc_ns - self._prev.utc_ns) / 1_000_000_000.0)
            dh = abs(((sample.heading_deg - self._prev.heading_deg + 180.0) % 360.0) - 180.0)
            if dh / dt_s >= self._turn_dps and speed >= 1.0:
                events.append(ActionPeak("HARD_TURN", sample.utc_ns, 0.86, "whip_pan"))
            prev_speed = math.hypot(self._prev.vx_mps, self._prev.vy_mps)
            if sample.is_summit_plateau and prev_speed > self._stop_v and speed <= self._stop_v:
                events.append(ActionPeak("SUMMIT_STOP", sample.utc_ns, 0.94, "climb_reveal"))

        self._prev = sample
        return events
