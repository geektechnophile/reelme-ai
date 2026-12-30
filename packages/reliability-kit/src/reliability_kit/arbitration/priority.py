"""Deterministic command arbitration: freshness, tier selection, dual confirmation (C05).

The safety argument for a priority multiplexer rests on three properties, and each one has to
hold for *any* input set, not just the ones a test happened to construct:

**Freshness.** A command is admissible only if it targets the current control frame, is not
stamped in the future (a clock jump must not authorise a command), and has not exceeded its
TTL. Commands are the one input where "slightly stale" means "possibly describing a world that
no longer exists".

**Determinism.** Selection is a total order: tier, then the command's own priority, then the
newer sequence number, then — for commands that tie on all three (two sources sharing a tier)
— a caller-supplied tie-break. Without that last component the result depends on the order the
input tuple happened to be built in, which is not a property a flight control loop can have.

**Two-person confirmation.** A software emergency stop requires two distinct operator tokens.
Duplicate tokens count as one operator, because the whole point is that a single person cannot
cut the motors alone.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import TypeVar

CommandT = TypeVar("CommandT")


def is_fresh(
    *,
    now_monotonic_ns: int,
    command_monotonic_ns: int,
    ttl_ms: float,
    same_frame: bool,
) -> bool:
    """Admissible if same frame, not from the future, and within TTL."""
    if not same_frame:
        return False
    if now_monotonic_ns < command_monotonic_ns:
        return False
    return (now_monotonic_ns - command_monotonic_ns) <= ttl_ms * 1_000_000


def select_highest_priority(
    candidates: Iterable[CommandT],
    *,
    tier_of: Callable[[CommandT], int],
    priority_of: Callable[[CommandT], int],
    seq_of: Callable[[CommandT], int],
    tie_break_of: Callable[[CommandT], str],
) -> CommandT | None:
    """Return the winning command, or ``None`` for an empty candidate set.

    ``tie_break_of`` must be stable and unique per source (the source name is the natural
    choice); it only ever decides between commands that are otherwise indistinguishable.
    """
    best: CommandT | None = None
    best_key: tuple[int, int, int, str] | None = None
    for candidate in candidates:
        key = (
            tier_of(candidate),
            priority_of(candidate),
            -seq_of(candidate),
            tie_break_of(candidate),
        )
        if best_key is None or key < best_key:
            best_key = key
            best = candidate
    return best


def dual_confirmation(token_a: str | None, token_b: str | None) -> bool:
    """Two *distinct* operator tokens are required; one operator cannot cut motors alone."""
    return bool(token_a and token_b and token_a != token_b)


def tier_precedence(*, sources: Sequence[str], tier_of: Callable[[str], int]) -> tuple[str, ...]:
    """Sources ordered by tier, used by documentation and property tests alike."""
    return tuple(sorted(sources, key=lambda source: (tier_of(source), source)))
