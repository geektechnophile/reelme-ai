"""Virtual-camera framing maths for vertical (9:16) reels.

Honest scope: a single phone lens on the drone cannot produce true parallax. What this module
calls an *angle* is a **framing** — a crop window + drift over one source frame. Real multi-angle
cuts are supported too (see `render.py`: several capture sessions as ffmpeg inputs), but when the
source is one lens these are reframings, not viewpoints. The UI says so.
"""

from __future__ import annotations

from dataclasses import dataclass

TARGET_ASPECT = 9 / 16
TARGET_WIDTH = 1080
TARGET_HEIGHT = 1920
MAX_TRACK_KNOTS = 6


@dataclass(frozen=True, slots=True)
class AngleSpec:
    """One cinematic framing of a source frame."""

    id: str
    label: str
    description: str
    zoom: float
    x_bias: float
    y_bias: float
    drift: float
    vertical_bias: float = 0.0


@dataclass(frozen=True, slots=True)
class CropWindow:
    """Integer crop rectangle in source pixels at t=0, plus horizontal drift in pixels."""

    width: int
    height: int
    x: int
    y: int
    x_drift_px: int
    slack_x: int
    slack_y: int

    def static_expression(self) -> str:
        """ffmpeg `crop` x expression when no drift was requested (drift needs duration)."""
        if self.x_drift_px == 0:
            return str(self.x)
        return f"min(max({self.x}+{self.x_drift_px}*t,0),{self.slack_x})"


ANGLE_LIBRARY: dict[str, AngleSpec] = {
    "hero_tight": AngleSpec(
        id="hero_tight",
        label="Hero tight",
        description="Chest-up, subject centred — the money shot for a talking/presenting subject.",
        zoom=1.75,
        x_bias=0.0,
        y_bias=0.0,
        drift=0.0,
        vertical_bias=-0.08,
    ),
    "wide_establish": AngleSpec(
        id="wide_establish",
        label="Wide establish",
        description="Fullest framing the lens allows; keeps the environment legible.",
        zoom=1.0,
        x_bias=0.0,
        y_bias=0.0,
        drift=0.0,
    ),
    "lead_room": AngleSpec(
        id="lead_room",
        label="Lead room",
        description="Subject pushed to one third so they 'look into' the frame — editorial look.",
        zoom=1.25,
        x_bias=-0.55,
        y_bias=0.0,
        drift=0.0,
    ),
    "low_hero": AngleSpec(
        id="low_hero",
        label="Low hero",
        description="Horizon low in frame, subject high — classic vertical 'power' composition.",
        zoom=1.45,
        x_bias=0.0,
        y_bias=0.35,
        drift=0.0,
    ),
    "push_in": AngleSpec(
        id="push_in",
        label="Push in",
        description="Slow zoom-free lateral drift into the subject — adds motion without gimbal.",
        zoom=1.35,
        x_bias=0.0,
        y_bias=0.0,
        drift=0.35,
    ),
    "drift_out": AngleSpec(
        id="drift_out",
        label="Drift out",
        description="Reverse drift; reads as the camera easing away from the subject.",
        zoom=1.35,
        x_bias=0.0,
        y_bias=0.0,
        drift=-0.35,
    ),
}

DEFAULT_ANGLE_ORDER: tuple[str, ...] = ("wide_establish", "hero_tight", "lead_room")


def _fit_rect(src_w: int, src_h: int) -> tuple[float, float]:
    """Largest TARGET_ASPECT rectangle that fits inside the source without letterboxing."""
    if src_w / src_h >= TARGET_ASPECT:
        height = float(src_h)
        return height * TARGET_ASPECT, height
    width = float(src_w)
    return width, width / TARGET_ASPECT


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def crop_window(
    angle: AngleSpec,
    *,
    src_w: int,
    src_h: int,
    focus_x: float = 0.5,
    focus_y: float = 0.5,
    drift_span_s: float = 1.0,
) -> CropWindow:
    """Resolve an angle + tapped subject point into an integer crop rectangle."""
    if src_w <= 0 or src_h <= 0:
        raise ValueError("source dimensions must be positive")
    base_w, base_h = _fit_rect(src_w, src_h)
    zoom = max(1.0, angle.zoom)
    width = base_w / zoom
    height = base_h / zoom
    if width > src_w:
        width = float(src_w)
    if height > src_h:
        height = float(src_h)
    slack_x = float(src_w) - width
    slack_y = float(src_h) - height
    x = _clamp(
        focus_x * src_w - width / 2 + angle.x_bias * width * 0.25,
        0.0,
        slack_x,
    )
    y = _clamp(
        focus_y * src_h - height / 2
        + angle.y_bias * height * 0.18
        + angle.vertical_bias * height,
        0.0,
        slack_y,
    )
    span = max(0.05, drift_span_s)
    drift_px = round(angle.drift * slack_x * 0.5) if span > 0 else 0
    return CropWindow(
        width=round(width),
        height=round(height),
        x=round(x),
        y=round(y),
        x_drift_px=drift_px,
        slack_x=round(slack_x),
        slack_y=round(slack_y),
    )


@dataclass(frozen=True, slots=True)
class TrackPoint:
    """Subject position tapped (or dragged) on the phone preview, normalised 0..1."""

    t: float
    x: float
    y: float


def resample_track(points: list[TrackPoint], limit: int = MAX_TRACK_KNOTS) -> list[TrackPoint]:
    """Thin a subject track to at most `limit` knots, keeping first/last exactly."""
    if len(points) <= limit:
        return list(points)
    ordered = sorted(points, key=lambda p: p.t)
    if limit <= 2:
        return [ordered[0], ordered[-1]][:limit]
    step = (len(ordered) - 1) / (limit - 1)
    return [ordered[round(i * step)] for i in range(limit)]


def piecewise_expression(knots: list[tuple[float, float]]) -> str:
    """Build a nested ffmpeg `if()` expression interpolating linearly between (t, value) knots."""
    if not knots:
        raise ValueError("at least one knot is required")
    ordered = sorted(knots, key=lambda knot: knot[0])
    if len(ordered) == 1:
        return f"{ordered[0][1]:.3f}"
    expression = f"{ordered[-1][1]:.3f}"
    for index in range(len(ordered) - 2, -1, -1):
        t0, v0 = ordered[index]
        t1, v1 = ordered[index + 1]
        if t1 <= t0:
            continue
        slope = (v1 - v0) / (t1 - t0)
        segment = f"{v0:.3f}+({slope:.6f})*t"
        expression = f"if(lt(t,{t1:.3f}),{segment},{expression})"
    return expression


def crop_x_expression(window: CropWindow, track: list[TrackPoint], *, src_w: int,
                      duration_s: float) -> str:
    """x expression: follows the subject track when present, else static (+drift)."""
    drift = 0.0
    if duration_s > 0 and window.x_drift_px:
        drift = window.x_drift_px / duration_s
    if len(track) < 2:
        if drift:
            return (
                f"min(max({window.x}+{drift:.4f}*t,0),{window.slack_x})"
            )
        return str(window.x)
    knots: list[tuple[float, float]] = []
    for point in resample_track(track):
        centre = point.x * src_w - window.width / 2
        knots.append((point.t, _clamp(centre, 0.0, float(window.slack_x))))
    expr = piecewise_expression(knots)
    if drift:
        expr = f"({expr})+{drift:.4f}*t"
    return f"min(max({expr},0),{window.slack_x})"


def crop_y_expression(window: CropWindow, track: list[TrackPoint], *, src_h: int) -> str:
    """y expression: static unless the operator tracked a clearly vertical subject."""
    if len(track) < 2:
        return str(window.y)
    spans = [point.y * src_h - window.height / 2 for point in resample_track(track)]
    if max(spans) - min(spans) < window.height * 0.02:
        return str(window.y)
    knots = [
        (point.t, _clamp(span, 0.0, float(window.slack_y)))
        for point, span in zip(resample_track(track), spans, strict=True)
    ]
    return f"min(max({piecewise_expression(knots)},0),{window.slack_y})"


def scale_filter() -> str:
    """Target raster: 9:16, square pixels, 30 fps, things that Instagram accepts silently."""
    return (
        f"scale={TARGET_WIDTH}:{TARGET_HEIGHT}:flags=lanczos,"
        "setsar=1,fps=30,format=yuv420p"
    )
