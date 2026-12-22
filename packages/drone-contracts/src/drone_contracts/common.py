"""Base frozen Pydantic v2 contracts, dual timestamps, and multi-tenant context."""

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from drone_contracts.enums import ClockSource

CONTRACT_SCHEMA_VERSION = "1.1.0"
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
_SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$|^sha256:[0-9a-f]+\.{3}[0-9a-f]+$")


class StrictModel(BaseModel):
    """Immutable strict base contract: frozen=True, extra='forbid'."""

    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)


class VersionedRootModel(StrictModel):
    """Root payload carrying explicit semantic schema_version."""

    schema_version: str = Field(default=CONTRACT_SCHEMA_VERSION)

    @field_validator("schema_version")
    @classmethod
    def _validate_semver(cls, value: str) -> str:
        if not _SEMVER_RE.match(value):
            raise ValueError(f"schema_version must be valid semver, got {value!r}")
        return value


class DualTimestamp(StrictModel):
    """Separates monotonic ordering (same clock domain) from UTC wall sync/audit."""

    monotonic_ns: int = Field(ge=0)
    utc_wall_ns: int = Field(gt=0)
    clock_source: ClockSource
    clock_uncertainty_ms: float = Field(ge=0.0)


def check_same_clock_domain(a: DualTimestamp, b: DualTimestamp) -> None:
    """Reject comparing raw monotonic_ns across distinct hardware/clock domains."""
    if a.clock_source != b.clock_source:
        raise ValueError(
            f"Cannot compare monotonic_ns across different clock domains: "
            f"{a.clock_source.value} vs {b.clock_source.value}"
        )


def monotonic_elapsed_ms(start: DualTimestamp, end: DualTimestamp) -> float:
    """Compute elapsed milliseconds safely within a single clock domain."""
    check_same_clock_domain(start, end)
    delta_ns = end.monotonic_ns - start.monotonic_ns
    if delta_ns < 0:
        raise ValueError(f"Monotonic clock moved backwards: {delta_ns} ns")
    return delta_ns / 1_000_000.0


def validate_policy_hash(value: str) -> str:
    """Validate canonical SHA-256 policy hash (or abbreviated doc form disallowed in prod)."""
    if not re.match(r"^sha256:[0-9a-f]{64}$", value):
        raise ValueError(f"policy_hash must match 'sha256:<64 hex chars>', got {value!r}")
    return value


class ExecutionContext(StrictModel):
    """Multi-tenant correlation, pilot/UIN identity, and audit envelope."""

    tenant_id: str = Field(min_length=1)
    org_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    pilot_rpl_id: str | None = None
    drone_id: str = Field(min_length=1)
    uin: str | None = None
    session_id: str = Field(min_length=1)
    mission_id: str = Field(min_length=1)
    plan_id: str | None = None
    command_id: str = Field(min_length=1)
    correlation_id: str = Field(min_length=1)


__all__ = [
    "CONTRACT_SCHEMA_VERSION",
    "_SHA256_RE",
    "DualTimestamp",
    "ExecutionContext",
    "StrictModel",
    "VersionedRootModel",
    "check_same_clock_domain",
    "monotonic_elapsed_ms",
    "validate_policy_hash",
]
