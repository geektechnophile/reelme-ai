"""Reference-frame and altitude-datum conversions (component C15).

Conventions (the source of most flight-control bugs, so they are stated once, here):

* WORLD_NED: +X North, +Y East, +Z Down   (descent = +vz; yaw 0 = North, positive clockwise)
* WORLD_ENU: +X East,  +Y North, +Z Up    (descent = -vz; yaw 0 = East, positive anticlockwise)
* BODY_FRD : +X Forward, +Y Right, +Z Down
* BODY_FLU : +X Forward, +Y Left,  +Z Up

Datums are plain strings (``AMSL_WGS84``, ``AMSL_EGM96``, ``REL_HOME``, ``AGL_RANGEFINDER``,
``AGL_DEM_FUSED``) so this module carries no enum dependency; a caller with a domain enum
passes ``str(enum_member)``.
"""

from __future__ import annotations

import math

AMSL_WGS84 = "AMSL_WGS84"
AMSL_EGM96 = "AMSL_EGM96"
REL_HOME = "REL_HOME"
AGL_RANGEFINDER = "AGL_RANGEFINDER"
AGL_DEM_FUSED = "AGL_DEM_FUSED"

AGL_DATUMS = frozenset({AGL_RANGEFINDER, AGL_DEM_FUSED})


def wrap_angle_deg(angle_deg: float) -> float:
    """Normalise an angle into [-180, 180)."""
    return ((angle_deg + 180.0) % 360.0) - 180.0


def ned_to_enu(x_n: float, y_e: float, z_d: float) -> tuple[float, float, float]:
    """WORLD_NED (North, East, Down) -> WORLD_ENU (East, North, Up)."""
    return (y_e, x_n, -z_d)


def enu_to_ned(x_e: float, y_n: float, z_u: float) -> tuple[float, float, float]:
    """WORLD_ENU (East, North, Up) -> WORLD_NED (North, East, Down)."""
    return (y_n, x_e, -z_u)


def yaw_ned_to_enu_deg(yaw_ned_deg: float) -> float:
    """NED yaw (0 = North, +CW) -> ENU yaw (0 = East, +CCW)."""
    return wrap_angle_deg(90.0 - yaw_ned_deg)


def yaw_enu_to_ned_deg(yaw_enu_deg: float) -> float:
    """ENU yaw (0 = East, +CCW) -> NED yaw (0 = North, +CW)."""
    return wrap_angle_deg(90.0 - yaw_enu_deg)


def body_flu_to_frd(vx_f: float, vy_l: float, vz_u: float) -> tuple[float, float, float]:
    """BODY_FLU (Forward, Left, Up) -> BODY_FRD (Forward, Right, Down)."""
    return (vx_f, -vy_l, -vz_u)


def body_frd_to_ned(
    vx_f: float, vy_r: float, vz_d: float, yaw_ned_deg: float
) -> tuple[float, float, float]:
    """Rotate horizontal BODY_FRD velocity into WORLD_NED for a given NED yaw."""
    rad = math.radians(yaw_ned_deg)
    c = math.cos(rad)
    s = math.sin(rad)
    vn = vx_f * c - vy_r * s
    ve = vx_f * s + vy_r * c
    return (vn, ve, vz_d)


def velocity_to_ned(
    vx: float,
    vy: float,
    vz: float,
    frame: str,
    yaw_ned_deg: float = 0.0,
) -> tuple[float, float, float]:
    """Convert a velocity from any control frame into WORLD_NED."""
    if frame == "WORLD_NED":
        return (vx, vy, vz)
    if frame == "WORLD_ENU":
        return enu_to_ned(vx, vy, vz)
    if frame == "BODY_FRD":
        return body_frd_to_ned(vx, vy, vz, yaw_ned_deg)
    if frame == "BODY_FLU":
        fx, fy, fz = body_flu_to_frd(vx, vy, vz)
        return body_frd_to_ned(fx, fy, fz, yaw_ned_deg)
    raise ValueError(f"Unsupported aircraft control frame for velocity_to_ned: {frame}")


def convert_altitude(
    alt_m: float,
    from_datum: str,
    to_datum: str,
    *,
    home_amsl_m: float | None = None,
    ground_amsl_m: float | None = None,
    geoid_undulation_m: float = 0.0,
) -> float:
    """Convert altitude between WGS84/EGM96 AMSL, home-relative and AGL datums.

    Two-step by design: source -> AMSL_WGS84 -> target. Doing it in one hop per pair is how
    geoid-undulation sign errors get introduced.
    """
    if from_datum == to_datum:
        return alt_m

    if from_datum == AMSL_WGS84:
        amsl_wgs84 = alt_m
    elif from_datum == AMSL_EGM96:
        amsl_wgs84 = alt_m + geoid_undulation_m
    elif from_datum == REL_HOME:
        if home_amsl_m is None:
            raise ValueError("home_amsl_m is required to convert from REL_HOME")
        amsl_wgs84 = home_amsl_m + alt_m
    elif from_datum in AGL_DATUMS:
        if ground_amsl_m is None:
            raise ValueError(f"ground_amsl_m is required to convert from {from_datum}")
        amsl_wgs84 = ground_amsl_m + alt_m
    else:
        raise ValueError(f"Unsupported source datum: {from_datum}")

    if to_datum == AMSL_WGS84:
        return amsl_wgs84
    if to_datum == AMSL_EGM96:
        return amsl_wgs84 - geoid_undulation_m
    if to_datum == REL_HOME:
        if home_amsl_m is None:
            raise ValueError("home_amsl_m is required to convert to REL_HOME")
        return amsl_wgs84 - home_amsl_m
    if to_datum in AGL_DATUMS:
        if ground_amsl_m is None:
            raise ValueError(f"ground_amsl_m is required to convert to {to_datum}")
        return amsl_wgs84 - ground_amsl_m
    raise ValueError(f"Unsupported target datum: {to_datum}")


__all__ = [
    "AGL_DATUMS",
    "AGL_DEM_FUSED",
    "AGL_RANGEFINDER",
    "AMSL_EGM96",
    "AMSL_WGS84",
    "REL_HOME",
    "body_flu_to_frd",
    "body_frd_to_ned",
    "convert_altitude",
    "enu_to_ned",
    "ned_to_enu",
    "velocity_to_ned",
    "wrap_angle_deg",
    "yaw_enu_to_ned_deg",
    "yaw_ned_to_enu_deg",
]
