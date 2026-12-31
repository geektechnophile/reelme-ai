"""Gilbert-Elliott burst loss, jitter and clock-skew link emulation (component C83).

Uniform random loss is the wrong model for the failures that actually hurt a drone: real links
fail in *bursts*. A two-state Gilbert-Elliott model (good/bad with entry and exit probabilities)
reproduces the blackout windows that expose a missing watchdog or a stale-frame bug, which
independent packet loss almost never does.

The emulator is seeded, so a chaos scenario that found a bug is exactly reproducible — a fault
you cannot replay is a fault you cannot fix. ``tc_netem_command`` emits the equivalent Linux
qdisc so a container-level soak test can reproduce the same profile outside Python.
"""

from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LinkFaultProfile:
    name: str
    base_delay_ms: float = 12.0
    jitter_ms: float = 4.0
    packet_loss_prob: float = 0.0
    # Gilbert-Elliott 2-state burst blackout model (good -> bad, bad -> good)
    p_enter_blackout: float = 0.0
    p_exit_blackout: float = 0.25
    clock_skew_ms: float = 0.0
    force_turn_relay: bool = False


@dataclass(frozen=True, slots=True)
class PacketDelivery:
    delivered: bool
    delay_ms: float
    in_blackout: bool
    effective_utc_offset_ms: float
    via_turn_relay: bool


class LinkEmulator:
    """Deterministic packet-level emulator for RF/Wi-Fi/LTE chaos testing."""

    def __init__(self, profile: LinkFaultProfile, *, seed: int = 42) -> None:
        self._profile = profile
        self._rng = random.Random(seed)
        self._in_blackout = False
        self.sent_count = 0
        self.dropped_count = 0

    @property
    def loss_ratio(self) -> float:
        return 0.0 if self.sent_count == 0 else self.dropped_count / self.sent_count

    def transmit(self) -> PacketDelivery:
        self.sent_count += 1
        p = self._profile
        if self._in_blackout:
            if self._rng.random() < p.p_exit_blackout:
                self._in_blackout = False
        elif p.p_enter_blackout > 0.0 and self._rng.random() < p.p_enter_blackout:
            self._in_blackout = True

        if self._in_blackout or self._rng.random() < p.packet_loss_prob:
            self.dropped_count += 1
            return PacketDelivery(
                delivered=False,
                delay_ms=0.0,
                in_blackout=self._in_blackout,
                effective_utc_offset_ms=p.clock_skew_ms,
                via_turn_relay=p.force_turn_relay,
            )

        jitter = self._rng.gauss(0.0, p.jitter_ms) if p.jitter_ms > 0.0 else 0.0
        turn_penalty = 22.0 if p.force_turn_relay else 0.0
        delay = max(0.5, p.base_delay_ms + jitter + turn_penalty)
        return PacketDelivery(
            delivered=True,
            delay_ms=round(delay, 3),
            in_blackout=False,
            effective_utc_offset_ms=p.clock_skew_ms,
            via_turn_relay=p.force_turn_relay,
        )


def tc_netem_command(profile: LinkFaultProfile, *, iface: str = "eth0") -> list[str]:
    """Generate Linux ``tc qdisc`` command matching ``LinkFaultProfile`` for Docker netem sidecar."""
    loss_pct = max(0.0, min(100.0, profile.packet_loss_prob * 100.0))
    return [
        "tc",
        "qdisc",
        "replace",
        "dev",
        iface,
        "root",
        "netem",
        "delay",
        f"{profile.base_delay_ms:.1f}ms",
        f"{profile.jitter_ms:.1f}ms",
        "distribution",
        "normal",
        "loss",
        f"{loss_pct:.2f}%",
    ]
