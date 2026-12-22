"""Deterministic 30 Hz WORLD_ENU multi-actor & wearable beacon trajectory generator (S2-T4)."""

import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from drone_contracts import (
    ActionEvent,
    ActionEventType,
    BeaconPose,
    ClockSource,
    CoordinateFrame,
    DualTimestamp,
)


@dataclass(frozen=True)
class ActorSample:
    t_s: float
    timestamp: DualTimestamp
    frame_id: CoordinateFrame
    x_m: float
    y_m: float
    z_m: float
    yaw_deg: float
    bystanders: tuple[tuple[str, float, float, float], ...]
    beacon: BeaconPose | None
    action_events: tuple[ActionEvent, ...]
    gps_denied: bool
    occluded: bool


def load_trajectories(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data


def _in_windows(t_s: float, windows: list[list[float]]) -> bool:
    return any(float(lo) <= t_s <= float(hi) for lo, hi in windows)


def generate_trajectory(
    catalog: dict[str, Any],
    name: str,
    *,
    duration_s: float | None = None,
    seed: int = 42,
    base_utc_ns: int = 1_797_937_200_000_000_000,
) -> list[ActorSample]:
    """Generate smooth, teleport-free 30 Hz WORLD_ENU actor + bystander + beacon poses."""
    spec = catalog["trajectories"][name]
    hz = int(catalog["sample_rate_hz"])
    dt = 1.0 / hz
    total_s = float(duration_s if duration_s is not None else catalog["default_duration_s"])
    steps = round(total_s * hz)
    rng = random.Random(seed)

    kind = spec["kind"]
    z_base = float(spec.get("z_m", 0.0))
    speed = float(spec.get("speed_mps", 1.5))
    dropout_wins: list[list[float]] = spec.get("beacon_dropout_windows_s", [])
    gps_denied_wins: list[list[float]] = spec.get("gps_denied_windows_s", [])
    occ_wins: list[list[float]] = spec.get("occlusion_windows_s", [])
    event_specs: list[dict[str, Any]] = spec.get("action_events", [])
    bystander_specs: list[dict[str, Any]] = spec.get("bystanders", [])

    samples: list[ActorSample] = []
    x = 0.0
    y = 0.0
    prev_x = 0.0
    prev_y = 0.0
    yaw_deg = 0.0
    for i in range(steps):
        t_s = i * dt
        mono_ns = int(t_s * 1_000_000_000)
        ts = DualTimestamp(
            monotonic_ns=mono_ns,
            utc_wall_ns=base_utc_ns + mono_ns,
            clock_source=ClockSource.COMPANION_NTP,
            clock_uncertainty_ms=0.5,
        )

        if kind == "loop_ellipse":
            rx = float(spec["radius_x_m"])
            ry = float(spec["radius_y_m"])
            omega = speed / max(1.0, 0.5 * (rx + ry))
            x = rx * math.cos(omega * t_s)
            y = ry * math.sin(omega * t_s)
        elif kind == "linear_track":
            x = speed * t_s
            y = 0.0
        elif kind == "sine_slalom":
            lam = float(spec["wavelength_m"])
            amp = float(spec["amp_y_m"])
            x = speed * t_s
            y = amp * math.sin((2.0 * math.pi / lam) * x)
        elif kind == "sprint_stop_cycle":
            sprint_s = float(spec["sprint_s"])
            stop_s = float(spec["stop_s"])
            period = sprint_s + stop_s
            phase = t_s % period
            if i > 0 and phase < sprint_s:
                x += speed * dt
        else:
            raise ValueError(f"Unknown trajectory kind: {kind!r}")

        if i > 0:
            dx = x - prev_x
            dy = y - prev_y
            if math.hypot(dx, dy) > 1e-6:
                yaw_deg = math.degrees(math.atan2(dy, dx))
        prev_x, prev_y = x, y

        z = z_base
        fired_events: list[ActionEvent] = []
        for idx, ev in enumerate(event_specs):
            at_s = float(ev["at_s"])
            if abs(t_s - at_s) < 0.5 * dt:
                etype = ActionEventType(ev["event_type"])
                if etype == ActionEventType.JUMP:
                    z += 0.65
                fired_events.append(
                    ActionEvent(
                        event_id=f"{name}_ev_{idx}_{i}",
                        timestamp=ts,
                        event_type=etype,
                        confidence=float(ev["confidence"]),
                        subject_track_id="trk_primary",
                        duration_ms=500,
                    )
                )

        bystanders = tuple(
            (
                str(b["id"]),
                x + float(b.get("offset_x_m", 0.0)),
                y + float(b.get("offset_y_m", 0.0)) + math.sin(t_s * 0.5) * 0.1,
                z_base,
            )
            for b in bystander_specs
        )

        beacon: BeaconPose | None = None
        if not _in_windows(t_s, dropout_wins):
            beacon = BeaconPose(
                beacon_id=str(spec["beacon_id"]),
                timestamp=ts,
                frame_id=CoordinateFrame.WORLD_ENU,
                x_m=x + rng.gauss(0.0, 0.12),
                y_m=y + rng.gauss(0.0, 0.12),
                z_m=z,
                position_sigma_m=0.35,
                rssi_dbm=-60.0 + rng.gauss(0.0, 3.0),
                source="FUSED",
                sos_button_pressed=False,
                battery_pct=max(5.0, 95.0 - 0.01 * t_s),
            )

        samples.append(
            ActorSample(
                t_s=t_s,
                timestamp=ts,
                frame_id=CoordinateFrame.WORLD_ENU,
                x_m=x,
                y_m=y,
                z_m=z,
                yaw_deg=yaw_deg,
                bystanders=bystanders,
                beacon=beacon,
                action_events=tuple(fired_events),
                gps_denied=_in_windows(t_s, gps_denied_wins),
                occluded=_in_windows(t_s, occ_wins),
            )
        )

    return samples
