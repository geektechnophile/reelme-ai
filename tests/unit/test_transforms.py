"""Exhaustive sign-convention & datum-conversion tests for transforms.py (S3-T1)."""

import math

import pytest

from drone_contracts.enums import AltitudeDatum, CoordinateFrame
from drone_fc_bridge.transforms import (
    altitude_datum_convert,
    body_flu_to_frd,
    body_frd_to_ned,
    enu_to_ned,
    ned_to_enu,
    velocity_to_ned,
    wrap_angle_deg,
    yaw_enu_to_ned_deg,
    yaw_ned_to_enu_deg,
)


def test_ned_enu_roundtrip_and_vertical_signs() -> None:
    # NED descent is +vz; ENU descent is -vz
    assert ned_to_enu(3.0, 4.0, 5.0) == (4.0, 3.0, -5.0)
    assert enu_to_ned(4.0, 3.0, -5.0) == (3.0, 4.0, 5.0)
    assert velocity_to_ned(0.0, 0.0, -6.0, CoordinateFrame.WORLD_ENU)[2] == 6.0
    assert velocity_to_ned(0.0, 0.0, 6.0, CoordinateFrame.WORLD_NED)[2] == 6.0


def test_yaw_conversions_and_wrapping() -> None:
    # North=0 NED <-> East=90 ENU; East=90 NED <-> 0 ENU; South=180 NED <-> -90 ENU
    assert yaw_ned_to_enu_deg(0.0) == pytest.approx(90.0)
    assert yaw_ned_to_enu_deg(90.0) == pytest.approx(0.0)
    assert yaw_ned_to_enu_deg(180.0) == pytest.approx(-90.0)
    assert yaw_enu_to_ned_deg(90.0) == pytest.approx(0.0)
    assert yaw_enu_to_ned_deg(0.0) == pytest.approx(90.0)
    assert wrap_angle_deg(190.0) == pytest.approx(-170.0)
    assert wrap_angle_deg(-190.0) == pytest.approx(170.0)


def test_body_frd_and_flu_rotations() -> None:
    # Facing North (0 deg): +X forward -> +N
    vn, ve, vd = body_frd_to_ned(2.0, 1.0, 0.5, yaw_ned_deg=0.0)
    assert (vn, ve, vd) == pytest.approx((2.0, 1.0, 0.5))
    # Facing East (90 deg): +X forward -> +E, +Y right -> -N
    vn, ve, vd = body_frd_to_ned(2.0, 1.0, 0.5, yaw_ned_deg=90.0)
    assert (vn, ve, vd) == pytest.approx((-1.0, 2.0, 0.5))
    # Facing South (180 deg)
    vn, ve, vd = body_frd_to_ned(2.0, 0.0, 0.0, yaw_ned_deg=180.0)
    assert (vn, ve, vd) == pytest.approx((-2.0, 0.0, 0.0))

    assert body_flu_to_frd(1.0, 2.0, 3.0) == (1.0, -2.0, -3.0)
    assert velocity_to_ned(1.0, 2.0, 3.0, CoordinateFrame.BODY_FRD, 0.0) == pytest.approx((1.0, 2.0, 3.0))
    assert velocity_to_ned(1.0, 2.0, 3.0, CoordinateFrame.BODY_FLU, 0.0) == pytest.approx((1.0, -2.0, -3.0))

    with pytest.raises(ValueError, match="Unsupported aircraft control frame"):
        velocity_to_ned(0.0, 0.0, 0.0, CoordinateFrame.CAMERA_OPTICAL)

    assert math.isfinite(yaw_ned_to_enu_deg(270.0))


def test_altitude_datum_conversions() -> None:
    assert altitude_datum_convert(100.0, AltitudeDatum.AMSL_WGS84, AltitudeDatum.AMSL_WGS84) == 100.0
    assert (
        altitude_datum_convert(100.0, AltitudeDatum.AMSL_WGS84, AltitudeDatum.AMSL_EGM96, geoid_undulation_m=-85.0)
        == 185.0
    )
    assert (
        altitude_datum_convert(185.0, AltitudeDatum.AMSL_EGM96, AltitudeDatum.AMSL_WGS84, geoid_undulation_m=-85.0)
        == 100.0
    )
    assert (
        altitude_datum_convert(10.0, AltitudeDatum.REL_HOME, AltitudeDatum.AMSL_WGS84, home_amsl_m=160.0)
        == 170.0
    )
    assert (
        altitude_datum_convert(170.0, AltitudeDatum.AMSL_WGS84, AltitudeDatum.REL_HOME, home_amsl_m=160.0)
        == 10.0
    )
    assert (
        altitude_datum_convert(
            5.0, AltitudeDatum.AGL_RANGEFINDER, AltitudeDatum.AGL_DEM_FUSED, ground_amsl_m=164.0
        )
        == 5.0
    )
    assert (
        altitude_datum_convert(
            169.0, AltitudeDatum.AMSL_WGS84, AltitudeDatum.AGL_DEM_FUSED, ground_amsl_m=164.0
        )
        == 5.0
    )

    with pytest.raises(ValueError, match="home_amsl_m"):
        altitude_datum_convert(10.0, AltitudeDatum.REL_HOME, AltitudeDatum.AMSL_WGS84)
    with pytest.raises(ValueError, match="home_amsl_m"):
        altitude_datum_convert(170.0, AltitudeDatum.AMSL_WGS84, AltitudeDatum.REL_HOME)
    with pytest.raises(ValueError, match="ground_amsl_m"):
        altitude_datum_convert(5.0, AltitudeDatum.AGL_RANGEFINDER, AltitudeDatum.AMSL_WGS84)
    with pytest.raises(ValueError, match="ground_amsl_m"):
        altitude_datum_convert(169.0, AltitudeDatum.AMSL_WGS84, AltitudeDatum.AGL_RANGEFINDER)
