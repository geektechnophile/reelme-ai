"""Debounce and hysteresis latching for rule-based monitors (component C07).

A threshold monitor that raises on a single sample flaps: one noisy battery reading triggers a
return-to-home, the next sample cancels it, and the aircraft does a pointless round trip. Two
parameters fix that, and they are not symmetric:

* **debounce** — a breach must persist for ``debounce_ms`` before it latches;
* **hysteresis clear** — once latched, it takes ``hysteresis_clear_ms`` of *continuous* clear
  before it unlatches.

The asymmetry is deliberate: latching late is a risk, unlatching late is merely cautious. A
clear sample restarts the debounce window from zero, so intermittent noise can never accumulate
across separate bursts into a spurious latch.

Some rules must not be smoothed at all (a geofence breach is true the instant it happens), which
is what ``immediate`` is for.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass
class _RuleState:
    active: bool = False
    first_breach_ns: int | None = None
    first_clear_ns: int | None = None


class DebouncedLatch:
    """Debounce-on-breach, hysteresis-on-clear latching for a named rule."""

    def __init__(self, *, debounce_ms: float, hysteresis_clear_ms: float) -> None:
        if debounce_ms < 0.0 or hysteresis_clear_ms < 0.0:
            raise ValueError("debounce_ms and hysteresis_clear_ms must be non-negative")
        self._debounce_ms = debounce_ms
        self._hysteresis_clear_ms = hysteresis_clear_ms
        self._state = _RuleState()

    @property
    def active(self) -> bool:
        return self._state.active

    def update(
        self,
        breached: bool,
        now_monotonic_ns: int,
        *,
        immediate: bool = False,
    ) -> bool:
        """Return whether the rule is currently considered breached (latched)."""
        st = self._state
        if immediate and breached:
            st.active = True
            st.first_breach_ns = now_monotonic_ns
            st.first_clear_ns = None
            return True

        if breached:
            st.first_clear_ns = None
            if st.active:
                return True
            if st.first_breach_ns is None:
                st.first_breach_ns = now_monotonic_ns
            if (now_monotonic_ns - st.first_breach_ns) / 1_000_000.0 >= self._debounce_ms:
                st.active = True
                return True
            return False

        st.first_breach_ns = None
        if not st.active:
            return False
        if st.first_clear_ns is None:
            st.first_clear_ns = now_monotonic_ns
        if (now_monotonic_ns - st.first_clear_ns) / 1_000_000.0 >= self._hysteresis_clear_ms:
            st.active = False
            st.first_clear_ns = None
            return False
        return True


class RuleLatchBank:
    """One :class:`DebouncedLatch` per rule code, created on first use."""

    def __init__(self, *, debounce_ms: float, hysteresis_clear_ms: float) -> None:
        self._debounce_ms = debounce_ms
        self._hysteresis_clear_ms = hysteresis_clear_ms
        self._latches: dict[str, DebouncedLatch] = {}

    @property
    def latches(self) -> Mapping[str, DebouncedLatch]:
        return dict(self._latches)

    def update(
        self,
        code: str,
        breached: bool,
        now_monotonic_ns: int,
        *,
        immediate: bool = False,
    ) -> bool:
        latch = self._latches.get(code)
        if latch is None:
            latch = DebouncedLatch(
                debounce_ms=self._debounce_ms,
                hysteresis_clear_ms=self._hysteresis_clear_ms,
            )
            self._latches[code] = latch
        return latch.update(breached, now_monotonic_ns, immediate=immediate)

    def active_codes(self) -> tuple[str, ...]:
        return tuple(sorted(code for code, latch in self._latches.items() if latch.active))
