"""Compatibility shim: the ephemeral re-ID store lives in the reliability kit (component C31)."""

from reliability_kit.tracking.reid import EphemeralReIdManager, ReIdCandidate, ReIdDecision

__all__ = ["EphemeralReIdManager", "ReIdCandidate", "ReIdDecision"]
