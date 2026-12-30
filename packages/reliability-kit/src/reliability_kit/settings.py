"""Typed environment parsing with aggregated, actionable errors (component C51).

Every service used to hand-roll its own ``_read_int``/``_read_bool`` helpers and either raised
on the first bad variable or silently fell back to a default. This module is the single
implementation:

* parsing never raises — problems are *collected* so a startup failure names every bad
  variable at once (an operator fixing one typo per restart is not acceptable);
* the collected problems raise one :class:`ConfigError` with a stable message list;
* nothing here knows a service's variable names, so the same code serves the gateway, the
  cloud API and any future worker.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final

TRUE_VALUES: Final[frozenset[str]] = frozenset({"1", "true", "yes", "on"})
FALSE_VALUES: Final[frozenset[str]] = frozenset({"0", "false", "no", "off"})


class ConfigError(ValueError):
    """Raised once, with every configuration problem, after parsing completes."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems: tuple[str, ...] = tuple(problems)
        super().__init__("invalid configuration: " + "; ".join(self.problems))


@dataclass(slots=True)
class EnvReader:
    """Reads and coerces environment values, collecting problems instead of raising."""

    env: Mapping[str, str]
    problems: list[str] = field(default_factory=list)

    def text(self, key: str, default: str = "") -> str:
        return self.env.get(key, default).strip()

    def integer(self, key: str, default: int) -> int:
        raw = self.text(key)
        if not raw:
            return default
        try:
            return int(raw)
        except ValueError:
            self.problems.append(f"{key} must be an integer")
            return default

    def number(self, key: str, default: float) -> float:
        raw = self.text(key)
        if not raw:
            return default
        try:
            return float(raw)
        except ValueError:
            self.problems.append(f"{key} must be a number")
            return default

    def optional_number(self, key: str) -> float | None:
        raw = self.text(key)
        if not raw:
            return None
        try:
            return float(raw)
        except ValueError:
            self.problems.append(f"{key} must be a number")
            return None

    def boolean(self, key: str, default: bool) -> bool:
        raw = self.text(key).lower()
        if not raw:
            return default
        if raw in TRUE_VALUES:
            return True
        if raw in FALSE_VALUES:
            return False
        self.problems.append(f"{key} must be a boolean (true/false)")
        return default

    def csv(self, key: str, default: tuple[str, ...]) -> tuple[str, ...]:
        raw = self.text(key)
        if not raw:
            return default
        values = tuple(part.strip() for part in raw.split(",") if part.strip())
        if not values:
            self.problems.append(f"{key} must list at least one value")
            return default
        return values

    def raise_if_invalid(self) -> None:
        if self.problems:
            raise ConfigError(self.problems)
