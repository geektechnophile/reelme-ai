"""Typed generic BaseSkill[ParamsT], lifecycle hooks & signed-allowlist SkillRegistry (S6-T1)."""

import hashlib
import json
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from importlib.metadata import EntryPoint
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from drone_contracts.common import DualTimestamp
from drone_contracts.enums import SkillStatus
from drone_contracts.telemetry import SafetyProfile, VelocityCommand
from drone_failsafe_monitor.energy_model import EnergyModelParams

ParamsT = TypeVar("ParamsT", bound=BaseModel)


class UntrustedPluginError(PermissionError):
    """Raised when attempting to register or discover a skill outside the signed allowlist."""


@dataclass(frozen=True)
class SkillContext:
    """Read-only runtime snapshot passed to BaseSkill.step()."""

    now_timestamp: DualTimestamp
    drone_pos_ned_m: tuple[float, float, float]
    target_pos_ned_m: tuple[float, float, float]
    wind_ned_mps: tuple[float, float]
    rear_clearance_m: float
    policy: SafetyProfile
    energy_params: EnergyModelParams
    home_pos_ned_m: tuple[float, float, float]
    home_amsl_m: float
    current_alt_amsl_m: float
    seq_num: int


@dataclass(frozen=True)
class SkillBookmark:
    """Partial-clip salvage hint emitted on abort_gracefully() or completion."""

    skill_id: str
    elapsed_s: float
    status: SkillStatus
    reason: str
    reel_tag: str


class BaseSkill(ABC, Generic[ParamsT]):
    """Strictly typed maneuver primitive (zero dict[str, Any] param bags)."""

    skill_id: str
    skill_version: str
    params_model: type[ParamsT]

    def __init__(self, params: ParamsT, *, duration_s: float, max_speed_mps: float) -> None:
        self._params = params
        self._duration_s = duration_s
        self._max_speed_mps = max_speed_mps
        self._elapsed_s = 0.0
        self._status = SkillStatus.PENDING
        self._bookmarks: list[SkillBookmark] = []
        self._prev_vel_ned: tuple[float, float, float] = (0.0, 0.0, 0.0)

    @property
    def params(self) -> ParamsT:
        return self._params

    @property
    def status(self) -> SkillStatus:
        return self._status

    @property
    def elapsed_s(self) -> float:
        return self._elapsed_s

    @property
    def bookmarks(self) -> tuple[SkillBookmark, ...]:
        return tuple(self._bookmarks)

    def validate_params(self, policy: SafetyProfile) -> None:
        """Override to tighten bounds against active SafetyProfile."""
        if self._duration_s <= 0.0:
            raise ValueError("Skill duration_s must be > 0")
        if self._max_speed_mps <= 0.0 or self._max_speed_mps > policy.max_speed_mps:
            raise ValueError(
                f"Skill max_speed_mps ({self._max_speed_mps}) exceeds policy cap ({policy.max_speed_mps})"
            )

    @abstractmethod
    def estimate_energy_wh(self, energy_params: EnergyModelParams, wind_ned_mps: tuple[float, float]) -> float: ...

    @abstractmethod
    def _compute_command(self, dt_s: float, ctx: SkillContext) -> VelocityCommand: ...

    def step(self, dt_s: float, ctx: SkillContext) -> VelocityCommand | None:
        if self._status in (SkillStatus.PAUSED, SkillStatus.SKIPPED, SkillStatus.ABORTED, SkillStatus.COMPLETED):
            return None
        if self._status == SkillStatus.PENDING:
            self._status = SkillStatus.ACTIVE
        cmd = self._compute_command(dt_s, ctx)
        self._elapsed_s += max(0.0, dt_s)
        if self._elapsed_s >= self._duration_s:
            self._status = SkillStatus.COMPLETED
            self._bookmarks.append(
                SkillBookmark(
                    skill_id=self.skill_id,
                    elapsed_s=self._elapsed_s,
                    status=self._status,
                    reason="duration_completed",
                    reel_tag=f"{self.skill_id}_complete",
                )
            )
        return cmd

    def pause(self) -> None:
        if self._status == SkillStatus.ACTIVE:
            self._status = SkillStatus.PAUSED

    def resume(self) -> None:
        if self._status == SkillStatus.PAUSED:
            self._status = SkillStatus.ACTIVE

    def skip(self) -> SkillBookmark:
        self._status = SkillStatus.SKIPPED
        bm = SkillBookmark(
            skill_id=self.skill_id,
            elapsed_s=self._elapsed_s,
            status=self._status,
            reason="operator_skip",
            reel_tag=f"{self.skill_id}_skipped",
        )
        self._bookmarks.append(bm)
        return bm

    def abort_gracefully(self, reason: str = "battery_rth_interrupt") -> SkillBookmark:
        self._status = SkillStatus.ABORTED
        bm = SkillBookmark(
            skill_id=self.skill_id,
            elapsed_s=self._elapsed_s,
            status=self._status,
            reason=reason,
            reel_tag=f"{self.skill_id}_salvage",
        )
        self._bookmarks.append(bm)
        return bm

    def is_complete(self) -> bool:
        return self._status in (SkillStatus.COMPLETED, SkillStatus.SKIPPED, SkillStatus.ABORTED)


@dataclass(frozen=True)
class SignedAllowlist:
    """Signed plugin allowlist constraining runtime entry-point discovery."""

    allowed_skills: frozenset[str]
    signature_valid: bool
    digest_sha256: str

    @classmethod
    def from_names(cls, names: Iterable[str], *, signature_valid: bool = True) -> "SignedAllowlist":
        frozen = frozenset(names)
        payload = json.dumps(sorted(frozen), separators=(",", ":")).encode("utf-8")
        return cls(
            allowed_skills=frozen,
            signature_valid=signature_valid,
            digest_sha256="sha256:" + hashlib.sha256(payload).hexdigest(),
        )


class SkillRegistry:
    """Allowlist-enforced runtime skill registry + strict LLM JSON Schema exporter."""

    def __init__(
        self,
        allowlist: SignedAllowlist,
        *,
        on_security_alert: Callable[[str], None] | None = None,
    ) -> None:
        self._allowlist = allowlist
        self._on_alert = on_security_alert
        self._skills: dict[str, type[BaseSkill[Any]]] = {}
        self._security_alerts: list[str] = []

    @property
    def security_alerts(self) -> tuple[str, ...]:
        return tuple(self._security_alerts)

    def _alert(self, msg: str) -> None:
        self._security_alerts.append(msg)
        if self._on_alert is not None:
            self._on_alert(msg)

    def register(self, skill_cls: type[BaseSkill[Any]]) -> type[BaseSkill[Any]]:
        if not self._allowlist.signature_valid:
            msg = f"Refused skill '{skill_cls.skill_id}': allowlist signature invalid"
            self._alert(msg)
            raise UntrustedPluginError(msg)
        if skill_cls.skill_id not in self._allowlist.allowed_skills:
            msg = f"Security alert: unlisted skill plugin '{skill_cls.skill_id}' blocked"
            self._alert(msg)
            raise UntrustedPluginError(msg)
        self._skills[skill_cls.skill_id] = skill_cls
        return skill_cls

    def register_decorator(self) -> Callable[[type[BaseSkill[Any]]], type[BaseSkill[Any]]]:
        def _wrap(cls: type[BaseSkill[Any]]) -> type[BaseSkill[Any]]:
            return self.register(cls)

        return _wrap

    def discover_entry_points(self, entry_points: Iterable[EntryPoint]) -> list[str]:
        loaded: list[str] = []
        for ep in entry_points:
            if not self._allowlist.signature_valid or ep.name not in self._allowlist.allowed_skills:
                self._alert(f"Security alert: refused entry-point plugin '{ep.name}'")
                continue
            cls = ep.load()
            self.register(cls)
            loaded.append(ep.name)
        return loaded

    def get(self, skill_id: str) -> type[BaseSkill[Any]]:
        if skill_id not in self._skills:
            raise KeyError(f"Skill not registered: {skill_id!r}")
        return self._skills[skill_id]

    def list_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._skills))

    def export_json_schemas(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for sid, cls in sorted(self._skills.items()):
            schema = cls.params_model.model_json_schema()
            schema["additionalProperties"] = False
            out[sid] = {
                "skill_id": sid,
                "skill_version": cls.skill_version,
                "parameters_schema": schema,
            }
        return out
