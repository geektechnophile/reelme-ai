"""Transport-agnostic async DroneAdapter ABC & shared error/RC-override types (S3-T1)."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass

from drone_contracts.enums import CoordinateFrame
from drone_contracts.telemetry import TelemetryFrame, VelocityCommand


class AdapterError(RuntimeError):
    """Base error raised by FC adapters for connection, command, or safety failures."""


class FrameViolationError(AdapterError):
    """Raised when a command carries an unsupported or mismatched CoordinateFrame."""


class SigningError(AdapterError):
    """Raised when MAVLink2 packet signing verification or key provisioning fails."""


@dataclass(frozen=True)
class RcOverrideState:
    linked: bool
    override_active: bool
    kill_switch_engaged: bool
    rssi_pct: float | None


class DroneAdapter(ABC):
    """Async contract implemented identically by Mock, PX4/MAVSDK, ArduPilot & DJI adapters."""

    @property
    @abstractmethod
    def control_frame(self) -> CoordinateFrame:
        """Expected CoordinateFrame for native velocity commands."""

    @abstractmethod
    async def connect(self) -> None: ...

    @abstractmethod
    async def arm(self) -> None: ...

    @abstractmethod
    async def disarm(self) -> None: ...

    @abstractmethod
    async def takeoff(self, target_alt_agl_m: float) -> None: ...

    @abstractmethod
    async def land(self) -> None: ...

    @abstractmethod
    async def return_to_home(self) -> None: ...

    @abstractmethod
    async def emergency_motor_cut(self) -> None: ...

    @abstractmethod
    async def send_velocity(self, cmd: VelocityCommand) -> None: ...

    @abstractmethod
    async def get_rc_override_state(self) -> RcOverrideState: ...

    @abstractmethod
    def telemetry_stream(self) -> AsyncIterator[TelemetryFrame]: ...

    @abstractmethod
    async def disconnect(self) -> None: ...
