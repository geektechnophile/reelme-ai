"""Frame/datum transforms over the contract enums (component C15 mechanism, kit-backed).

The maths lives in ``reliability_kit.geometry.frames`` so other robotics services can reuse it
without the drone contracts. This module is the enum-typed adapter: it maps
``CoordinateFrame``/``AltitudeDatum`` members onto the kit's string vocabulary and keeps the
historical function names and error messages.
"""

import math

from reliability_kit.geometry.frames import (
    body_flu_to_frd,
    body_frd_to_ned,
    convert_altitude,
    enu_to_ned,
    ned_to_enu,
    wrap_angle_deg,
    yaw_enu_to_ned_deg,
    yaw_ned_to_enu_deg,
)

from drone_contracts.enums import AltitudeDatum, CoordinateFrame

__all__ = [
    "altitude_datum_convert",
    "body_flu_to_frd",
    "body_frd_to_ned",
    "enu_to_ned",
    "ned_to_enu",
    "velocity_to_ned",
    "wrap_angle_deg",
    "yaw_enu_to_ned_deg",
    "yaw_ned_to_enu_deg",
]

_MATH = math  # kept for backwards compatibility with modules that poked at this name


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
    """Convert altitude between AMSL_WGS84, AMSL_EGM96, REL_HOME and AGL datums."""
    return convert_altitude(
        alt_m,
        str(from_datum),
        str(to_datum),
        home_amsl_m=home_amsl_m,
        ground_amsl_m=ground_amsl_m,
        geoid_undulation_m=geoid_undulation_m,
    )
