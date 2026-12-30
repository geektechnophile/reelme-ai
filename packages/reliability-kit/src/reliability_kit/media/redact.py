"""Frame redaction primitives (component C46 → kit `media.redact`).

Blurring unconsented faces / plates / no-capture zones is mechanical media work with no
jurisdiction rule inside it: the *policy* (which subject is consented, which notice applies)
stays in the consuming service, the geometry lives here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True, slots=True)
class PrivacyRegion:
    x1: int
    y1: int
    x2: int
    y2: int
    kind: Literal["FACE", "LICENSE_PLATE", "NO_CAPTURE_ZONE"]
    is_consented_subject: bool = False


def redact_frame(
    frame: NDArray[np.uint8],
    regions: list[PrivacyRegion],
    *,
    blur_block_px: int = 8,
    pad_px: int = 4,
) -> tuple[NDArray[np.uint8], int]:
    """Blur all unconsented faces, license plates & mask no-capture polygons; preserve consented subject."""
    out = frame.copy()
    h, w = out.shape[:2]
    redacted_count = 0

    for reg in regions:
        if reg.is_consented_subject and reg.kind == "FACE":
            continue
        x1 = max(0, reg.x1 - pad_px)
        y1 = max(0, reg.y1 - pad_px)
        x2 = min(w, reg.x2 + pad_px)
        y2 = min(h, reg.y2 + pad_px)
        if x2 <= x1 or y2 <= y1:
            continue
        if reg.kind == "NO_CAPTURE_ZONE":
            out[y1:y2, x1:x2] = 0
        else:
            patch = out[y1:y2, x1:x2].astype(np.float32)
            # Strong block-average anonymization removing facial/plate detail
            ph, pw = patch.shape[:2]
            blk = max(2, min(blur_block_px, ph, pw))
            for by in range(0, ph, blk):
                for bx in range(0, pw, blk):
                    sub = patch[by : by + blk, bx : bx + blk]
                    patch[by : by + blk, bx : bx + blk] = sub.mean(axis=(0, 1))
            out[y1:y2, x1:x2] = np.clip(patch, 0.0, 255.0).astype(np.uint8)
        redacted_count += 1
    return out, redacted_count




def strip_ambient_audio(audio_bytes: bytes | None, *, audio_consent_opted_in: bool) -> bytes | None:
    """Default strips raw bystander speech unless explicit audio-consent flag is set."""
    if not audio_consent_opted_in:
        return None
    return audio_bytes
