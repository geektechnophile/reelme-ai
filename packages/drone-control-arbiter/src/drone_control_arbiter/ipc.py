"""Compatibility shim: the IPC primitives live in the reliability kit (component C06)."""

from reliability_kit.ipc import CompanionWatchdog, RingBuffer, UdsCommandChannel

__all__ = ["CompanionWatchdog", "RingBuffer", "UdsCommandChannel"]
