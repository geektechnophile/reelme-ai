"""Compatibility shim → :mod:`reliability_kit.media.encoders` (component C36).

The encoder adapters are capability-based and carry no product logic, so they now live in
``regulated-robotics-reliability-kit``. This module re-exports the public surface so existing
imports (``video_360_stitcher.encoder`` and the package ``__init__``) keep working while the
in-repo call sites migrate.
"""

from reliability_kit.media.encoders import (
    CloudOffloadEncoderAdapter,
    CpuX264EncoderAdapter,
    EncoderAdapter,
    EncoderSpec,
    HardwareProfile,
    NvencEncoderAdapter,
    select_encoder,
)

__all__ = [
    "CloudOffloadEncoderAdapter",
    "CpuX264EncoderAdapter",
    "EncoderAdapter",
    "EncoderSpec",
    "HardwareProfile",
    "NvencEncoderAdapter",
    "select_encoder",
]
