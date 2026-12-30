"""Gateway ports (misalignment #8).

``services/gateway/state.py`` used to import ``services.companion.runtime.CompanionRuntime``
directly, so the HTTP layer could not be constructed without the whole companion stack —
LLM provider, skills, tracker, STT — and every gateway test paid for it. Routes now depend on
this structural :class:`CompanionPort`, and only the composition root (``app.py``) knows the
concrete class. The same seam is what lets the safety kernel live in another process: the
gateway talks to a port, not to a particular in-process object.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol


class BlackBoxLedgerPort(Protocol):
    """Append-only audit ledger as the gateway sees it."""

    def append(
        self,
        *,
        mission_id: str,
        correlation_id: str,
        stage: str,
        actor_id: str,
        payload: dict[str, Any],
    ) -> Any: ...

    def verify_integrity(self) -> tuple[bool, int | None]: ...

    @property
    def entries(self) -> Sequence[Any]: ...


class ExecutionContextPort(Protocol):
    """The identity fields the gateway echoes into audit records.

    Read-only properties: the contract model is frozen, and a mutable protocol attribute
    would reject it purely on invariance.
    """

    @property
    def mission_id(self) -> str: ...

    @property
    def correlation_id(self) -> str: ...


class CompanionPort(Protocol):
    """The subset of companion behaviour the gateway's HTTP surface actually needs."""

    # Read-only properties, not plain attributes: a mutable protocol attribute would demand
    # type *equality* with the concrete class, which is exactly the coupling this seam removes.
    @property
    def ledger(self) -> BlackBoxLedgerPort: ...

    @property
    def context(self) -> ExecutionContextPort: ...

    armed: bool

    @property
    def prompts_processed(self) -> int: ...

    @property
    def prompts_blocked(self) -> int: ...

    async def submit_prompt(self, *args: Any, **kwargs: Any) -> Any: ...

    async def apply_plan_control(self, *args: Any, **kwargs: Any) -> Any: ...

    async def current_telemetry(self) -> Any: ...

    async def aclose(self) -> None: ...
