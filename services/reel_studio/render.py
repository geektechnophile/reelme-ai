"""Reel assembly: cut a capture into a vertical 9:16 sequence of framings and encode it.

Pipeline per render:
  1. one ffmpeg pass per segment (`-ss`/`-t` seek, virtual-camera crop, scale to 1080x1920),
  2. concat demuxer pass that re-encodes once, applies `loudnorm` (-14 LUFS) and `+faststart`,
  3. poster frame for the gallery.

Segment encodes run at CRF 18 and the concat pass at CRF 20 so the second generation stays
visually clean; everything is square-pixel yuv420p 30 fps, which is what Instagram accepts
without a silent re-transcode.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from pathlib import Path

from services.reel_studio.angles import (
    ANGLE_LIBRARY,
    AngleSpec,
    TrackPoint,
    crop_window,
    crop_x_expression,
    crop_y_expression,
    scale_filter,
)
from services.reel_studio.ffmpeg import FfmpegBinary, run_ffmpeg
from services.reel_studio.store import Probe

MIN_SEGMENT_S = 0.4
TARGET_LUFS = -14.0
TARGET_TRUE_PEAK = -1.0
CAPTION_FONT_SIZE = 54
CAPTION_MARGIN_FRAC = 0.18
POSTER_AT_FRAC = 0.25


class InvalidPlan(ValueError):
    """The requested edit cannot be rendered (unknown angle, empty timeline, …)."""


@dataclass(frozen=True, slots=True)
class SegmentRequest:
    angle: AngleSpec
    start_s: float
    duration_s: float


@dataclass(frozen=True, slots=True)
class ReelPlan:
    source: Path
    probe: Probe
    segments: tuple[SegmentRequest, ...]
    caption: str | None
    track: tuple[TrackPoint, ...]


@dataclass(frozen=True, slots=True)
class RenderOutcome:
    video: Path
    poster: Path
    duration_s: float


def make_segment(angle_id: str, *, start_s: float, duration_s: float) -> SegmentRequest:
    try:
        angle = ANGLE_LIBRARY[angle_id]
    except KeyError as exc:
        known = ", ".join(sorted(ANGLE_LIBRARY))
        raise InvalidPlan(f"unknown angle {angle_id!r}; known: {known}") from exc
    return SegmentRequest(angle=angle, start_s=start_s, duration_s=duration_s)


def clamp_segments(
    segments: list[SegmentRequest], probe: Probe
) -> list[SegmentRequest]:
    """Keep every segment inside the source and drop ones that become too short to cut."""
    clamped: list[SegmentRequest] = []
    for segment in segments:
        start = max(0.0, min(segment.start_s, max(0.0, probe.duration_s - MIN_SEGMENT_S)))
        duration = min(segment.duration_s, probe.duration_s - start)
        if duration < MIN_SEGMENT_S:
            continue
        clamped.append(
            SegmentRequest(angle=segment.angle, start_s=round(start, 3),
                           duration_s=round(duration, 3))
        )
    if not clamped:
        raise InvalidPlan(
            f"no usable segment: source is {probe.duration_s:.2f}s, minimum is {MIN_SEGMENT_S}s"
        )
    return clamped


def slice_track(
    track: tuple[TrackPoint, ...], *, start_s: float, duration_s: float
) -> list[TrackPoint]:
    """Rebase the subject track onto a segment's own timeline (0..duration)."""
    if len(track) < 2:
        return []
    end_s = start_s + duration_s
    points = [TrackPoint(t=p.t - start_s, x=p.x, y=p.y) for p in track
              if start_s <= p.t <= end_s]
    points.append(TrackPoint(t=0.0, x=_interp(track, start_s)[0], y=_interp(track, start_s)[1]))
    tail = _interp(track, end_s)
    points.append(TrackPoint(t=duration_s, x=tail[0], y=tail[1]))
    points.sort(key=lambda p: p.t)
    return [p for p in points if 0.0 <= p.t <= duration_s]


def _interp(track: tuple[TrackPoint, ...], time_s: float) -> tuple[float, float]:
    ordered = sorted(track, key=lambda p: p.t)
    if time_s <= ordered[0].t:
        return ordered[0].x, ordered[0].y
    if time_s >= ordered[-1].t:
        return ordered[-1].x, ordered[-1].y
    for left, right in itertools.pairwise(ordered):
        if left.t <= time_s <= right.t:
            span = right.t - left.t
            ratio = 0.0 if span <= 0 else (time_s - left.t) / span
            return (
                left.x + (right.x - left.x) * ratio,
                left.y + (right.y - left.y) * ratio,
            )
    return ordered[-1].x, ordered[-1].y  # pragma: no cover - unreachable


def focus_at(track: tuple[TrackPoint, ...], time_s: float) -> tuple[float, float]:
    if not track:
        return 0.5, 0.5
    return _interp(track, time_s)


def quote_expression(expression: str) -> str:
    """Wrap an ffmpeg expression that contains commas so the graph parser keeps it intact."""
    if "," in expression and not expression.startswith("'"):
        return f"'{expression}'"
    return expression


def segment_filter(
    *,
    probe: Probe,
    segment: SegmentRequest,
    track: tuple[TrackPoint, ...],
    font_path: str | None,
    caption_textfile: str | None,
) -> str:
    """Build the -vf expression for one segment (crop → scale → optional caption burn-in)."""
    local_track = slice_track(track, start_s=segment.start_s, duration_s=segment.duration_s)
    focus_x, focus_y = focus_at(track, segment.start_s + segment.duration_s / 2)
    window = crop_window(
        segment.angle,
        src_w=probe.width,
        src_h=probe.height,
        focus_x=focus_x,
        focus_y=focus_y,
        drift_span_s=segment.duration_s,
    )
    x_expr = crop_x_expression(
        window, local_track, src_w=probe.width, duration_s=segment.duration_s
    )
    y_expr = crop_y_expression(window, local_track, src_h=probe.height)
    filters = [
        (
            f"crop={window.width}:{window.height}:"
            f"x={quote_expression(x_expr)}:y={quote_expression(y_expr)}"
        ),
        scale_filter(),
    ]
    if caption_textfile and font_path:
        filters.append(
            "drawtext=textfile="
            f"{caption_textfile}:fontfile={font_path}:fontcolor=white:fontsize={CAPTION_FONT_SIZE}"
            ":borderw=2:bordercolor=black@0.85:box=1:boxcolor=black@0.30:boxborderw=18"
            f":x=(w-text_w)/2:y=h-text_h-h*{CAPTION_MARGIN_FRAC}"
        )
    return ",".join(filters)


def segment_args(
    *,
    source: Path,
    output: Path,
    filter_expr: str,
    segment: SegmentRequest,
    has_audio: bool,
) -> list[str]:
    args = [
        "-ss",
        f"{segment.start_s:.3f}",
        "-t",
        f"{segment.duration_s:.3f}",
        "-i",
        str(source),
        "-vf",
        filter_expr,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-r",
        "30",
    ]
    if has_audio:
        args += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
    else:
        args += ["-an"]
    args += ["-movflags", "+faststart", str(output)]
    return args


def concat_args(
    *, list_file: Path, output: Path, has_audio: bool, duration_s: float
) -> list[str]:
    args = [
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(list_file),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-r",
        "30",
    ]
    if has_audio:
        # Vertical short-form loudness target; keeps the source audio, normalised.
        args += [
            "-af",
            f"loudnorm=I={TARGET_LUFS}:TP={TARGET_TRUE_PEAK}:LRA=11",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
        ]
    else:
        args += ["-an"]
    args += ["-movflags", "+faststart", "-t", f"{duration_s:.3f}", str(output)]
    return args


def poster_args(*, video: Path, output: Path, at_s: float) -> list[str]:
    return [
        "-ss",
        f"{max(0.0, at_s):.3f}",
        "-i",
        str(video),
        "-frames:v",
        "1",
        "-q:v",
        "3",
        str(output),
    ]


def render(
    plan: ReelPlan,
    *,
    workdir: Path,
    binary: FfmpegBinary,
    timeout_s: float,
    font_path: str | None,
) -> RenderOutcome:
    """Render one reel and its poster, returning absolute artifact paths."""
    workdir = workdir.resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    # ffmpeg runs with cwd=workdir (so the caption textfile and the concat list can use bare
    # filenames and need no escaping). That makes every *other* path relative to the job
    # directory unless it is absolute, so source and outputs are absolutised here.
    source = plan.source.resolve()
    segments = clamp_segments(list(plan.segments), plan.probe)
    caption_file: str | None = None
    if plan.caption and font_path:
        path = workdir / "caption.txt"
        path.write_text(plan.caption.strip()[:180], encoding="utf-8")
        caption_file = path.name  # ffmpeg cwd is workdir → no path escaping needed

    segment_paths: list[Path] = []
    for index, segment in enumerate(segments):
        output = (workdir / f"seg_{index:02d}.mp4").resolve()
        expression = segment_filter(
            probe=plan.probe,
            segment=segment,
            track=plan.track,
            font_path=font_path,
            caption_textfile=caption_file,
        )
        run_ffmpeg(
            binary,
            segment_args(
                source=source,
                output=output,
                filter_expr=expression,
                segment=segment,
                has_audio=plan.probe.has_audio,
            ),
            timeout_s=timeout_s,
            cwd=workdir,
        )
        segment_paths.append(output)

    list_file = workdir / "segments.txt"
    list_file.write_text(
        "".join(f"file '{path.name}'\n" for path in segment_paths), encoding="utf-8"
    )
    total_s = round(sum(s.duration_s for s in segments), 3)
    video = (workdir / "reel.mp4").resolve()
    run_ffmpeg(
        binary,
        concat_args(
            list_file=list_file,
            output=video,
            has_audio=plan.probe.has_audio,
            duration_s=total_s,
        ),
        timeout_s=timeout_s,
        cwd=workdir,
    )
    poster = (workdir / "poster.jpg").resolve()
    run_ffmpeg(
        binary,
        poster_args(video=video, output=poster, at_s=total_s * POSTER_AT_FRAC),
        timeout_s=timeout_s,
        cwd=workdir,
    )
    return RenderOutcome(video=video, poster=poster, duration_s=total_s)
