"""Single source of truth for NED/ENU/FRD/FLU transforms & altitude datum conversions (S3-T1).

Conventions:
  - WORLD_NED: +X North, +Y East, +Z Down  (descent = +vz, climb = -vz; yaw 0=North, +CW from above)
  - WORLD_ENU: +X East,  +Y North, +Z Up   (descent = -vz, climb = +vz; yaw 0=East,  +CCW from above)
  - BODY_FRD : +X Forward, +Y Right, +Z Down
  - BODY_FLU : +X Forward, +Y Left,  +Z Up
"""

import math

from drone_contracts.enums import AltitudeDatum, CoordinateFrame


def wrap_angle_deg(angle_deg: float) -> float:
    """Normalize angle into [-180, 180)."""
    return ((angle_deg + 180.0) % 360.0) - 180.0


def ned_to_enu(x_n: float, y_e: float, z_d: float) -> tuple[float, float, float]:
    """Convert WORLD_NED vector (North, East, Down) -> WORLD_ENU (East, North, Up)."""
    return (y_e, x_n, -z_d)


def enu_to_ned(x_e: float, y_n: float, z_u: float) -> tuple[float, float, float]:
    """Convert WORLD_ENU vector (East, North, Up) -> WORLD_NED (North, East, Down)."""
    return (y_n, x_e, -z_u)


def yaw_ned_to_enu_deg(yaw_ned_deg: float) -> float:
    """Convert NED yaw (0=N, +CW) to ENU yaw (0=E, +CCW)."""
    return wrap_angle_deg(90.0 - yaw_ned_deg)


def yaw_enu_to_ned_deg(yaw_enu_deg: float) -> float:
    """Convert ENU yaw (0=E, +CCW) to NED yaw (0=N, +CW)."""
    return wrap_angle_deg(90.0 - yaw_enu_deg)


def body_flu_to_frd(vx_f: float, vy_l: float, vz_u: float) -> tuple[float, float, float]:
    """Convert BODY_FLU (Forward, Left, Up) -> BODY_FRD (Forward, Right, Down)."""
    return (vx_f, -vy_l, -vz_u)


def body_frd_to_ned(
    vx_f: float,
    vy_r: float,
    vz_d: float,
    yaw_ned_deg: float,
) -> tuple[float, float, float]:
    """Rotate horizontal BODY_FRD velocity into WORLD_NED given NED yaw (deg, 0=North, +CW)."""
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
    frame_id: CoordinateFrame,
    yaw_ned_deg: float = 0.0,
) -> tuple[float, float, float]:
    """Convert a velocity vector from any aircraft control frame into WORLD_NED."""
    if frame_id == CoordinateFrame.WORLD_NED:
        return (vx, vy, vz)
    if frame_id == CoordinateFrame.WORLD_ENU:
        return enu_to_ned(vx, vy, vz)
    if frame_id == CoordinateFrame.BODY_FRD:
        return body_frd_to_ned(vx, vy, vz, yaw_ned_deg)
    if frame_id == CoordinateFrame.BODY_FLU:
        fx, fy, fz = body_flu_to_frd(vx, vy, vz)
        return body_frd_to_ned(fx, fy, fz, yaw_ned_deg)
    raise ValueError(f"Unsupported aircraft control frame for velocity_to_ned: {frame_id.value}")


def altitude_datum_convert(
    alt_m: float,
    from_datum: AltitudeDatum,
    to_datum: AltitudeDatum,
    *,
    home_amsl_m: float | None = None,
    ground_amsl_m: float | None = None,
    geoid_undulation_m: float = 0.0,
) -> float:
    """Convert altitude between AMSL_WGS84, AMSL_EGM96, REL_HOME, and AGL datums."""
    if from_datum == to_datum:
        return alt_m

    # Step 1: normalize source -> AMSL_WGS84
    if from_datum == AltitudeDatum.AMSL_WGS84:
        amsl_wgs84 = alt_m
    elif from_datum == AltitudeDatum.AMSL_EGM96:
        amsl_wgs84 = alt_m + geoid_undulation_m
    elif from_datum == AltitudeDatum.REL_HOME:
        if home_amsl_m is None:
            raise ValueError("home_amsl_m is required to convert from REL_HOME")
        amsl_wgs84 = home_amsl_m + alt_m
    elif from_datum in (AltitudeDatum.AGL_RANGEFINDER, AltitudeDatum.AGL_DEM_FUSED):
        if ground_amsl_m is None:
            raise ValueError(f"ground_amsl_m is required to convert from {from_datum.value}")
        amsl_wgs84 = ground_amsl_m + alt_m
    else:
        raise ValueError(f"Unsupported source datum: {from_datum}")

    # Step 2: AMSL_WGS84 -> target datum
    if to_datum == AltitudeDatum.AMSL_WGS84:
        return amsl_wgs84
    if to_datum == AltitudeDatum.AMSL_EGM96:
        return amsl_wgs84 - geoid_undulation_m
    if to_datum == AltitudeDatum.REL_HOME:
        if home_amsl_m is None:
            raise ValueError("home_amsl_m is required to convert to REL_HOME")
        return amsl_wgs84 - home_amsl_m
    if to_datum in (AltitudeDatum.AGL_RANGEFINDER, AltitudeDatum.AGL_DEM_FUSED):
        if ground_amsl_m is None:
            raise ValueError(f"ground_amsl_m is required to convert to {to_datum.value}")
        return amsl_wgs84 - ground_amsl_m
    raise ValueError(f"Unsupported target datum: {to_datum}")
