"""Shared enumerations for drone-reel-me v1.1 contracts (frame, time, control, privacy)."""

from enum import StrEnum


class CoordinateFrame(StrEnum):
    WORLD_NED = "WORLD_NED"
    WORLD_ENU = "WORLD_ENU"
    BODY_FRD = "BODY_FRD"
    BODY_FLU = "BODY_FLU"
    CAMERA_OPTICAL = "CAMERA_OPTICAL"


class AltitudeDatum(StrEnum):
    AMSL_WGS84 = "AMSL_WGS84"
    AMSL_EGM96 = "AMSL_EGM96"
    AGL_RANGEFINDER = "AGL_RANGEFINDER"
    AGL_DEM_FUSED = "AGL_DEM_FUSED"
    REL_HOME = "REL_HOME"


class ClockSource(StrEnum):
    FC_SYNC = "FC_SYNC"
    COMPANION_NTP = "COMPANION_NTP"
    PHONE_EST = "PHONE_EST"


class ArbiterMode(StrEnum):
    """Complete 11-state control machine (HLD v2.1 §4, incl. GPS-denied VIO_LOCAL_NAV)."""

    BOOT = "BOOT"
    IDLE = "IDLE"
    AUTO_FOLLOW = "AUTO_FOLLOW"
    AGENT_CHOREOGRAPHY = "AGENT_CHOREOGRAPHY"
    MANUAL = "MANUAL"
    OBSTACLE_AVOID = "OBSTACLE_AVOID"
    VIO_LOCAL_NAV = "VIO_LOCAL_NAV"
    HOVER = "HOVER"
    RTH = "RTH"
    EMERGENCY_LAND = "EMERGENCY_LAND"
    ESTOP = "ESTOP"


class CommandSource(StrEnum):
    HARDWARE_RC = "HARDWARE_RC"
    FAILSAFE = "FAILSAFE"
    OBSTACLE_BRAKE = "OBSTACLE_BRAKE"
    MANUAL_APP = "MANUAL_APP"
    AGENT_CHOREOGRAPHY = "AGENT_CHOREOGRAPHY"
    AUTO_FOLLOW = "AUTO_FOLLOW"
    SKILL_RUNNER = "SKILL_RUNNER"


class HealthStatus(StrEnum):
    HEALTHY = "HEALTHY"
    WARN = "WARN"
    CRITICAL = "CRITICAL"
    UNKNOWN = "UNKNOWN"


class OperatingMode(StrEnum):
    SOLO_REC_HANDS_FREE = "SOLO_REC_HANDS_FREE"
    SUPERVISED_COMMERCIAL = "SUPERVISED_COMMERCIAL"


class ActivityProfile(StrEnum):
    CASUAL = "casual"
    SPORT_ACTION = "sport_action"


class ActionEventType(StrEnum):
    JUMP = "JUMP"
    SPRINT_PEAK = "SPRINT_PEAK"
    HARD_TURN = "HARD_TURN"
    SUMMIT_STOP = "SUMMIT_STOP"
    ARM_WAVE = "ARM_WAVE"


class SkillStatus(StrEnum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    WAITING_TRIGGER = "WAITING_TRIGGER"
    PAUSED = "PAUSED"
    SKIPPED = "SKIPPED"
    COMPLETED = "COMPLETED"
    ABORTED = "ABORTED"


class PlanFallback(StrEnum):
    HOVER_AND_FOLLOW = "hover_and_follow"
    RTH = "rth"
    EMERGENCY_LAND = "emergency_land"


class GuardrailStatus(StrEnum):
    APPROVE = "APPROVE"
    CLAMP = "CLAMP"
    REJECT = "REJECT"


class AudioSourceType(StrEnum):
    LICENSED_CATALOG = "LICENSED_CATALOG"
    BYO_CUE_HANDOFF = "BYO_CUE_HANDOFF"
    SILENT = "SILENT"


class BundleSourceType(StrEnum):
    SIM_GAZEBO = "SIM_GAZEBO"
    REAL_INSTA360 = "REAL_INSTA360"
    REAL_DUAL_FISHEYE = "REAL_DUAL_FISHEYE"


class ContainerFormat(StrEnum):
    FMP4_SEGMENTED = "FMP4_SEGMENTED"
    MKV_SEGMENTED = "MKV_SEGMENTED"


class WalRecoveryState(StrEnum):
    CLEAN = "CLEAN"
    RECOVERED = "RECOVERED"
    INCOMPLETE = "INCOMPLETE"


class ViolationSeverity(StrEnum):
    INFO = "INFO"
    CLAMPED = "CLAMPED"
    BLOCKING = "BLOCKING"


class RemoteIdStatus(StrEnum):
    OK = "OK"
    DEGRADED = "DEGRADED"
    NOT_REQUIRED = "NOT_REQUIRED"
    OFFLINE = "OFFLINE"


class SubjectClass(StrEnum):
    PERSON = "person"
    GROUP = "group"
    VEHICLE = "vehicle"
    PET = "pet"
