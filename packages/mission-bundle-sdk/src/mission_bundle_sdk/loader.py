"""MissionBundleLoader with yaw-wrap-safe SLERP pose interpolation & <30ms sync check (S11-T2)."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from drone_contracts.bundle import MissionBundleManifest, validate_bundle_integrity


def slerp_angle_deg(a_deg: float, b_deg: float, t: float) -> float:
    """Shortest-arc angular interpolation handling ±180 degree wrap discontinuity."""
    delta = (b_deg - a_deg + 180.0) % 360.0 - 180.0
    wrapped = a_deg + delta * t
    return ((wrapped + 180.0) % 360.0) - 180.0


def slerp_quaternion(
    q1: tuple[float, float, float, float],
    q2: tuple[float, float, float, float],
    t: float,
) -> tuple[float, float, float, float]:
    """Unit-quaternion spherical linear interpolation (shortest path)."""
    dot = sum(a * b for a, b in zip(q1, q2, strict=True))
    if dot < 0.0:
        q2 = (-q2[0], -q2[1], -q2[2], -q2[3])
        dot = -dot
    if dot > 0.9995:
        out = tuple(a + t * (b - a) for a, b in zip(q1, q2, strict=True))
        n = math.sqrt(sum(c * c for c in out))
        return (out[0] / n, out[1] / n, out[2] / n, out[3] / n)
    theta_0 = math.acos(max(-1.0, min(1.0, dot)))
    theta = theta_0 * t
    sin_0 = math.sin(theta_0)
    s0 = math.cos(theta) - dot * math.sin(theta) / sin_0
    s1 = math.sin(theta) / sin_0
    return (
        s0 * q1[0] + s1 * q2[0],
        s0 * q1[1] + s1 * q2[1],
        s0 * q1[2] + s1 * q2[2],
        s0 * q1[3] + s1 * q2[3],
    )


@dataclass(frozen=True, slots=True)
class SyncReport:
    ok: bool
    sample_count: int
    max_skew_ms: float
    mean_skew_ms: float
    threshold_ms: float


class MissionBundleLoader:
    """Validates checksums/retention, interpolates poses safely & asserts <30ms sync skew."""

    def __init__(self, bundle_dir: Path) -> None:
        self._dir = bundle_dir
        manifest_file = bundle_dir / "manifest.json"
        self.manifest = MissionBundleManifest.model_validate_json(
            manifest_file.read_text(encoding="utf-8")
        )
        self._telemetry: list[dict[str, Any]] = self._load_jsonl(bundle_dir / self.manifest.telemetry_path)
        self._telemetry.sort(key=lambda r: int(r["utc_wall_ns"]))

    def validate_integrity(self, now_utc: datetime | None = None) -> list[str]:
        return validate_bundle_integrity(self.manifest, self._dir, now_utc=now_utc)

    def interpolate_pose(self, utc_wall_ns: int) -> dict[str, Any]:
        """Linear position + wrap-safe angular yaw interpolation between bracketing 50 Hz samples."""
        if not self._telemetry:
            raise ValueError("Bundle telemetry is empty")
        if utc_wall_ns <= int(self._telemetry[0]["utc_wall_ns"]):
            return self._telemetry[0]
        if utc_wall_ns >= int(self._telemetry[-1]["utc_wall_ns"]):
            return self._telemetry[-1]
        lo, hi = 0, len(self._telemetry) - 1
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if int(self._telemetry[mid]["utc_wall_ns"]) <= utc_wall_ns:
                lo = mid
            else:
                hi = mid
        a, b = self._telemetry[lo], self._telemetry[hi]
        ta, tb = int(a["utc_wall_ns"]), int(b["utc_wall_ns"])
        t = (utc_wall_ns - ta) / max(1, tb - ta)
        pos_a, pos_b = a["pos_xyz_m"], b["pos_xyz_m"]
        return {
            "utc_wall_ns": utc_wall_ns,
            "yaw_deg": slerp_angle_deg(float(a["yaw_deg"]), float(b["yaw_deg"]), t),
            "pitch_deg": slerp_angle_deg(float(a["pitch_deg"]), float(b["pitch_deg"]), t),
            "roll_deg": slerp_angle_deg(float(a["roll_deg"]), float(b["roll_deg"]), t),
            "pos_xyz_m": [
                float(pos_a[i]) + t * (float(pos_b[i]) - float(pos_a[i])) for i in range(3)
            ],
        }

    def verify_sync(self, *, max_allowed_skew_ms: float = 30.0) -> SyncReport:
        """Assert frame-to-telemetry timestamp skew remains strictly under threshold."""
        if not self._telemetry:
            return SyncReport(ok=False, sample_count=0, max_skew_ms=math.inf, mean_skew_ms=math.inf, threshold_ms=max_allowed_skew_ms)
        skews = [
            abs(int(r["frame_utc_ns"]) - int(r["utc_wall_ns"])) / 1_000_000.0
            for r in self._telemetry
        ]
        max_skew = max(skews)
        mean_skew = sum(skews) / len(skews)
        return SyncReport(
            ok=max_skew < max_allowed_skew_ms,
            sample_count=len(skews),
            max_skew_ms=max_skew,
            mean_skew_ms=mean_skew,
            threshold_ms=max_allowed_skew_ms,
        )

    @staticmethod
    def _load_jsonl(path: Path) -> list[dict[str, Any]]:
        if not path.is_file():
            return []
        rows: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
        return rows
