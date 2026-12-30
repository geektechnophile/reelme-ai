"""Gateway ports (misalignment #8).

``services/gateway/state.py`` used to import ``services.companion.runtime.CompanionRuntime``
directly, so the HTTP layer could not be constructed without the whole companion stack —
LLM provider, skills, tracker, STT — and every gateway test paid for it. Routes now depend on
this structural :class:`CompanionPort`, and only the composition root (``app.py``) knows the
concrete class. The same seam is what lets the safety kernel live in another process: the
gateway talks to a port, not to a particular in-process object.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol


class CompanionPort(Protocol):
    """The subset of companion behaviour the gateway's HTTP surface actually needs."""

    @property
    def prompts_processed(self) -> int: ...

    @property
    def prompts_blocked(self) -> int: ...

    async def submit_prompt(self, *args: Any, **kwargs: Any) -> Any: ...

    async def apply_plan_control(self, *args: Any, **kwargs: Any) -> Any: ...

    def current_telemetry(self) -> Mapping[str, Any] | None: ...

    async def aclose(self) -> None: ...
