"""Framing maths: the crop window and its ffmpeg expressions."""

from __future__ import annotations

import pytest
from services.reel_studio.angles import (
    ANGLE_LIBRARY,
    TARGET_ASPECT,
    TrackPoint,
    crop_window,
    crop_x_expression,
    crop_y_expression,
    piecewise_expression,
    resample_track,
)
from services.reel_studio.render import slice_track


def test_fit_rect_keeps_nine_by_sixteen_inside_landscape_source() -> None:
    window = crop_window(ANGLE_LIBRARY["wide_establish"], src_w=1920, src_h=1080)
    assert window.width / window.height == pytest.approx(TARGET_ASPECT, rel=1e-3)
    assert window.height == 1080
    assert window.width == pytest.approx(1080 * TARGET_ASPECT, abs=2)


def test_fit_rect_keeps_nine_by_sixteen_inside_portrait_source() -> None:
    window = crop_window(ANGLE_LIBRARY["wide_establish"], src_w=1080, src_h=1920)
    assert window.width == 1080
    assert window.height == 1920
    assert window.x == 0
    assert window.y == 0


def test_tighter_angle_crops_less_of_the_frame_and_stays_in_bounds() -> None:
    wide = crop_window(ANGLE_LIBRARY["wide_establish"], src_w=1920, src_h=1080)
    tight = crop_window(ANGLE_LIBRARY["hero_tight"], src_w=1920, src_h=1080)
    assert tight.width < wide.width
    assert 0 <= tight.x <= 1920 - tight.width
    assert 0 <= tight.y <= 1080 - tight.height


def test_subject_point_moves_the_window_and_clamps_at_the_edges() -> None:
    left = crop_window(ANGLE_LIBRARY["hero_tight"], src_w=1920, src_h=1080, focus_x=0.05)
    right = crop_window(ANGLE_LIBRARY["hero_tight"], src_w=1920, src_h=1080, focus_x=0.95)
    assert left.x == 0
    assert right.x == 1920 - right.width
    assert left.y <= right.y or abs(left.y - right.y) <= 1080


def test_x_bias_shifts_within_the_available_slack() -> None:
    centred = crop_window(ANGLE_LIBRARY["hero_tight"], src_w=1920, src_h=1080)
    lead = crop_window(ANGLE_LIBRARY["lead_room"], src_w=1920, src_h=1080)
    assert lead.x <= centred.x


def test_invalid_source_dimensions_are_rejected() -> None:
    with pytest.raises(ValueError):
        crop_window(ANGLE_LIBRARY["wide_establish"], src_w=0, src_h=1080)


def test_piecewise_expression_interpolates_and_ends_with_the_last_value() -> None:
    expression = piecewise_expression([(0.0, 100.0), (2.0, 140.0)])
    assert expression.startswith("if(lt(t,2.000),100.000+(20.000000)*t,")
    assert expression.endswith("140.000)")
    assert piecewise_expression([(3.0, 42.0)]) == "42.000"
    with pytest.raises(ValueError):
        piecewise_expression([])


def test_resample_track_keeps_the_ends_and_respects_the_limit() -> None:
    points = [TrackPoint(t=index * 0.5, x=0.1 * (index % 5), y=0.5) for index in range(20)]
    thinned = resample_track(points, limit=6)
    assert len(thinned) == 6
    assert thinned[0] == points[0]
    assert thinned[-1] == points[-1]
    assert resample_track(points[:3]) == points[:3]


def test_crop_x_expression_is_static_without_track_or_drift() -> None:
    window = crop_window(ANGLE_LIBRARY["hero_tight"], src_w=1920, src_h=1080)
    assert crop_x_expression(window, [], src_w=1920, duration_s=2.0) == str(window.x)


def test_crop_x_expression_follows_a_subject_track_and_clamps() -> None:
    window = crop_window(ANGLE_LIBRARY["hero_tight"], src_w=1920, src_h=1080)
    track = [
        TrackPoint(t=0.0, x=0.2, y=0.5),
        TrackPoint(t=1.0, x=0.8, y=0.5),
        TrackPoint(t=2.0, x=0.9, y=0.5),
    ]
    expression = crop_x_expression(window, track, src_w=1920, duration_s=2.0)
    assert expression.startswith("min(max(")
    assert expression.endswith(f",{window.slack_x})")
    assert "if(lt(t," in expression


def test_drift_expression_scales_by_segment_duration() -> None:
    window = crop_window(ANGLE_LIBRARY["push_in"], src_w=1920, src_h=1080)
    expression = crop_x_expression(window, [], src_w=1920, duration_s=2.0)
    assert "*t" in expression
    assert expression.startswith("min(max(")


def test_crop_y_expression_stays_static_for_a_horizontal_track() -> None:
    window = crop_window(ANGLE_LIBRARY["hero_tight"], src_w=1920, src_h=1080)
    track = [TrackPoint(t=0.0, x=0.2, y=0.5), TrackPoint(t=2.0, x=0.9, y=0.501)]
    assert crop_y_expression(window, track, src_h=1080) == str(window.y)


def test_crop_y_expression_follows_a_vertical_track() -> None:
    window = crop_window(ANGLE_LIBRARY["hero_tight"], src_w=1920, src_h=1080)
    track = [TrackPoint(t=0.0, x=0.5, y=0.05), TrackPoint(t=2.0, x=0.5, y=0.95)]
    expression = crop_y_expression(window, track, src_h=1080)
    assert expression.startswith("min(max(")
    assert "if(lt(t," in expression


def test_slice_track_rebases_onto_the_segment_timeline() -> None:
    track = (
        TrackPoint(t=0.0, x=0.2, y=0.4),
        TrackPoint(t=2.0, x=0.6, y=0.4),
        TrackPoint(t=4.0, x=0.9, y=0.4),
    )
    sliced = slice_track(track, start_s=1.0, duration_s=2.0)
    assert sliced[0].t == pytest.approx(0.0)
    assert sliced[-1].t == pytest.approx(2.0)
    assert sliced[0].x == pytest.approx(0.4)  # interpolated at t=1.0
    assert all(0.0 <= point.t <= 2.0 for point in sliced)
    assert slice_track((), start_s=0.0, duration_s=1.0) == []
