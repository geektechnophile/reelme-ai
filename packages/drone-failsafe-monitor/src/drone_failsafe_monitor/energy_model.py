"""Compatibility shim — energy model lives in :mod:`reliability_kit.physics.energy`."""

from reliability_kit.physics.energy import (
    EnergyEstimate,
    EnergyModelParams,
    compute_rth_energy_wh,
)

__all__ = ["EnergyEstimate", "EnergyModelParams", "compute_rth_energy_wh"]
