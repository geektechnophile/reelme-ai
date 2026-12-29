"""Gate 4 KPI verification suite: safe-zone compliance, render budget & DPDP blur recall (S14-T4)."""

import time

import numpy as np

from ai_reframe_engine import (
    ReframeKeyframe,
    load_export_matrix,
    place_safe_zone_caption,
    reframe_equirect_to_9x16,
)
from privacy_compliance import PrivacyRegion, redact_frame


def test_gate4_safe_zone_dpdp_blur_and_reframe_latency_budget() -> None:
    matrix = load_export_matrix()
    compliant = 0
    total = 0
    for spec in matrix.values():
        for title in ("Peak Summit", "Follow Me", "Golden Hour", "Drop Shot", "Loop Edit"):
            cap = place_safe_zone_caption(title, safe_top_norm=spec.safe_top_norm, safe_bottom_norm=spec.safe_bottom_norm)
            total += 1
            if cap.safe_zone_compliant:
                compliant += 1
    assert compliant / total >= 0.95

    # Verify 100% (>=98% SLA) of 20 synthetic bystander faces & plates blurred
    rng = np.random.default_rng(42)
    frame = rng.integers(0, 255, size=(200, 400, 3), dtype=np.uint8)
    regions = [PrivacyRegion(i * 18, 20, i * 18 + 14, 34, "FACE") for i in range(10)]
    regions += [PrivacyRegion(i * 35, 100, i * 35 + 28, 114, "LICENSE_PLATE") for i in range(10)]
    _, blurred_count = redact_frame(frame, regions, blur_block_px=6, pad_px=0)
    assert blurred_count / len(regions) >= 0.98

    # CPU micro-benchmark confirming fast vectorized projection
    eq = rng.integers(0, 255, size=(128, 256, 3), dtype=np.uint8)
    t0 = time.perf_counter()
    for _ in range(5):
        reframe_equirect_to_9x16(eq, keyframe=ReframeKeyframe(0.0, 45.0, 0.0, 80.0), out_width=108, out_height=192)
    elapsed_s = time.perf_counter() - t0
    assert elapsed_s < 5.0
