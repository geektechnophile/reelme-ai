"""Reel rendering: plan validation, ffmpeg argv construction, and one real encode."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from services.reel_studio.angles import ANGLE_LIBRARY, TrackPoint
from services.reel_studio.ffmpeg import (
    FfmpegUnavailable,
    RenderFailed,
    ffmpeg_available,
    probe_media,
    resolve_ffmpeg,
    resolve_font,
    run_ffmpeg,
)
from services.reel_studio.render import (
    InvalidPlan,
    ReelPlan,
    SegmentRequest,
    clamp_segments,
    concat_args,
    make_segment,
    poster_args,
    quote_expression,
    render,
    segment_args,
    segment_filter,
)
from services.reel_studio.store import Probe
from tests.unit._media_factory import ffmpeg_or_skip, make_source_webm

PROBE = Probe(duration_s=6.0, width=1280, height=720, has_audio=True)


def test_unknown_angle_is_an_invalid_plan() -> None:
    with pytest.raises(InvalidPlan) as error:
        make_segment("no_such_angle", start_s=0.0, duration_s=2.0)
    assert "known:" in str(error.value)


def test_clamp_segments_keeps_cuts_inside_the_source() -> None:
    segments = [
        SegmentRequest(angle=ANGLE_LIBRARY["hero_tight"], start_s=0.0, duration_s=2.0),
        SegmentRequest(angle=ANGLE_LIBRARY["wide_establish"], start_s=5.5, duration_s=9.0),
    ]
    clamped = clamp_segments(segments, PROBE)
    assert clamped[0].duration_s == 2.0
    assert clamped[1].start_s == 5.5
    assert clamped[1].duration_s == pytest.approx(0.5)


def test_clamp_segments_drops_slivers_and_rejects_empty_timelines() -> None:
    assert [s.duration_s for s in clamp_segments(
        [SegmentRequest(angle=ANGLE_LIBRARY["wide_establish"], start_s=0.0, duration_s=5.0)],
        PROBE,
    )] == [5.0]
    with pytest.raises(InvalidPlan):
        clamp_segments(
            [SegmentRequest(angle=ANGLE_LIBRARY["wide_establish"], start_s=5.9, duration_s=0.1)],
            PROBE,
        )


def test_segment_filter_crops_scales_and_can_burn_a_caption() -> None:
    expression = segment_filter(
        probe=PROBE,
        segment=make_segment("hero_tight", start_s=1.0, duration_s=2.0),
        track=(TrackPoint(t=0.0, x=0.5, y=0.5), TrackPoint(t=2.0, x=0.6, y=0.5)),
        font_path="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        caption_textfile="caption.txt",
    )
    assert expression.startswith("crop=")
    assert "scale=1080:1920" in expression
    assert "fps=30" in expression
    assert "format=yuv420p" in expression
    assert "drawtext=textfile=caption.txt" in expression
    assert "fontsize=54" in expression


def test_segment_filter_skips_drawtext_without_a_font() -> None:
    expression = segment_filter(
        probe=PROBE,
        segment=make_segment("wide_establish", start_s=0.0, duration_s=2.0),
        track=(),
        font_path=None,
        caption_textfile="caption.txt",
    )
    assert "drawtext" not in expression


def test_commas_in_expressions_are_quoted_for_the_filtergraph() -> None:
    nested = "if(lt(t,1.000),10+5*t,if(lt(t,2.000),20,30))"
    assert quote_expression(nested) == f"'{nested}'"
    assert quote_expression("12") == "12"
    clamped = "min(max(3+1*t,0),40)"
    assert quote_expression(clamped) == f"'{clamped}'"
    assert quote_expression("3+1*t") == "3+1*t"


def test_segment_args_carry_the_trim_audio_and_faststart_flags() -> None:
    args = segment_args(
        source=Path("in.webm"),
        output=Path("seg.mp4"),
        filter_expr="crop=1:1:0:0",
        segment=make_segment("hero_tight", start_s=1.5, duration_s=2.5),
        has_audio=True,
    )
    assert args[args.index("-ss") + 1] == "1.500"
    assert args[args.index("-t") + 1] == "2.500"
    assert "libx264" in args
    assert args[args.index("-crf") + 1] == "18"
    assert "aac" in args
    assert args[-2:] == ["+faststart", "seg.mp4"]


def test_segment_args_drop_audio_when_the_source_is_silent() -> None:
    args = segment_args(
        source=Path("in.webm"),
        output=Path("seg.mp4"),
        filter_expr="crop=1:1:0:0",
        segment=make_segment("hero_tight", start_s=0.0, duration_s=1.0),
        has_audio=False,
    )
    assert "-an" in args
    assert "aac" not in args


def test_concat_args_apply_the_vertical_loudness_target() -> None:
    args = concat_args(
        list_file=Path("segments.txt"), output=Path("reel.mp4"), has_audio=True, duration_s=6.0
    )
    loudnorm = args[args.index("-af") + 1]
    assert "loudnorm=I=-14.0" in loudnorm
    assert "TP=-1.0" in loudnorm
    assert args[args.index("-t") + 1] == "6.000"


def test_poster_args_grab_one_frame() -> None:
    args = poster_args(video=Path("reel.mp4"), output=Path("poster.jpg"), at_s=1.5)
    assert args[args.index("-frames:v") + 1] == "1"
    assert args[-1] == "poster.jpg"


def test_ffmpeg_resolution_reports_its_source() -> None:
    if not ffmpeg_available():
        pytest.skip("no ffmpeg binary on this host")
    binary = resolve_ffmpeg()
    assert binary.source in {"PATH", "imageio-ffmpeg", "REEL_STUDIO_FFMPEG"}
    assert Path(binary.path).exists()


def test_missing_explicit_binary_falls_back_or_fails_loudly() -> None:
    try:
        binary = resolve_ffmpeg("/nonexistent/ffmpeg-binary")
    except FfmpegUnavailable as error:
        assert "tried:" in str(error)
    else:  # pragma: no cover - only when a system/bundled ffmpeg exists
        assert binary.source != "REEL_STUDIO_FFMPEG"


def test_probe_media_reads_duration_and_dimensions(tmp_path: Path) -> None:
    source = make_source_webm(tmp_path / "source.webm", seconds=3.0)
    probe = probe_media(resolve_ffmpeg(), source)
    assert probe.width == 1280
    assert probe.height == 720
    assert probe.duration_s == pytest.approx(3.0, abs=0.35)
    assert probe.has_audio is True


def test_probe_of_a_non_media_file_raises(tmp_path: Path) -> None:
    junk = tmp_path / "junk.bin"
    junk.write_bytes(b"not a video")
    with pytest.raises(RenderFailed):
        probe_media(resolve_ffmpeg(), junk)


def test_run_ffmpeg_raises_render_failed_on_a_bad_filter(tmp_path: Path) -> None:
    source = make_source_webm(tmp_path / "source.webm", seconds=1.0)
    with pytest.raises(RenderFailed):
        run_ffmpeg(
            resolve_ffmpeg(),
            ["-i", str(source), "-vf", "crop=notanumber", str(tmp_path / "out.mp4")],
            timeout_s=120,
        )


def test_render_accepts_a_source_path_relative_to_the_caller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: ffmpeg runs with cwd=workdir, so relative sources must be absolutised."""
    source = make_source_webm(tmp_path / "rel_source.webm", seconds=2.0)
    monkeypatch.chdir(source.parent)
    binary = resolve_ffmpeg()
    plan = ReelPlan(
        source=Path("rel_source.webm"),
        probe=probe_media(binary, source),
        segments=(make_segment("wide_establish", start_s=0.0, duration_s=2.0),),
        caption=None,
        track=(),
    )
    outcome = render(
        plan, workdir=Path("job"), binary=binary, timeout_s=300, font_path=None
    )
    assert outcome.video.exists()
    assert outcome.video.is_absolute()  # artifacts are reported as real paths, not job-relative
    assert outcome.duration_s == pytest.approx(2.0, abs=0.2)


def test_render_produces_a_1080x1920_reel_with_a_poster(tmp_path: Path) -> None:
    ffmpeg_or_skip()
    source = make_source_webm(tmp_path / "source.webm", seconds=6.0)
    binary = resolve_ffmpeg()
    probe = probe_media(binary, source)
    plan = ReelPlan(
        source=source,
        probe=probe,
        segments=(
            make_segment("wide_establish", start_s=0.0, duration_s=2.0),
            make_segment("hero_tight", start_s=2.0, duration_s=2.0),
            make_segment("push_in", start_s=4.0, duration_s=2.0),
        ),
        caption="test caption",
        track=(TrackPoint(t=0.0, x=0.4, y=0.5), TrackPoint(t=6.0, x=0.6, y=0.5)),
    )
    outcome = render(
        plan,
        workdir=tmp_path / "job",
        binary=binary,
        timeout_s=600,
        font_path=resolve_font(),
    )
    assert outcome.video.exists() and outcome.video.stat().st_size > 10_000
    assert outcome.poster.exists()
    assert outcome.duration_s == pytest.approx(6.0, abs=0.1)
    encoded = probe_media(binary, outcome.video)
    assert (encoded.width, encoded.height) == (1080, 1920)
    assert encoded.duration_s == pytest.approx(6.0, abs=0.2)
    assert encoded.has_audio is True
    assert subprocess.run(
        [binary.path, "-v", "error", "-i", str(outcome.video), "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=False,
    ).stderr.strip() == ""
