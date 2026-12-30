"""Compatibility shim: the link fault emulator lives in the reliability kit (component C83)."""

from reliability_kit.chaos.netem import (
    LinkEmulator,
    LinkFaultProfile,
    PacketDelivery,
    tc_netem_command,
)

__all__ = ["LinkEmulator", "LinkFaultProfile", "PacketDelivery", "tc_netem_command"]
