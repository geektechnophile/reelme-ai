"""6 signature YAML presets, platform export matrix loader, C2PA metadata & loudness spec (S14-T1)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from ai_reframe_engine.polish import PolishConfig

_PKG_DIR = Path(__file__).parent
PRESETS_DIR = _PKG_DIR / "presets"
EXPORT_MATRIX_PATH = _PKG_DIR / "export_matrix.yaml"

SIGNATURE_PRESET_IDS = (
    "horizon_flip",
    "beat_sync_cuts",
    "negative_space_hero",
    "fake_fpv_dive",
    "split_reality_dual",
    "world_anchored_loop",
)


class ReelPreset(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    preset_id: str = Field(min_length=1)
    display_name: str
    fov_start_deg: float = Field(gt=20.0, lt=160.0)
    fov_end_deg: float = Field(gt=20.0, lt=160.0)
    roll_flip_deg: float = 0.0
    shader_mode: str = "rectilinear"
    polish: PolishConfig


class PlatformExportSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    platform_id: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    fps: int = Field(gt=0)
    max_duration_s: int = Field(gt=0)
    video_bitrate_mbps: float = Field(gt=0.0)
    colorspace: str = "bt709"
    target_lufs: float = -14.0
    true_peak_dbtp: float = -1.0
    safe_top_norm: float = Field(ge=0.0, lt=0.5)
    safe_bottom_norm: float = Field(gt=0.5, le=1.0)
    watermark_free_tier: bool = True


class C2paProvenanceManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    c2pa_version: str = "2.1"
    ai_edited: bool = True
    generator: str = "drone-reel-me-ai-reframe-engine"
    preset_id: str
    platform_id: str
    source_bundle_sha256: str
    actions: tuple[str, ...]


class ExportRenderJob(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    preset: ReelPreset
    platform: PlatformExportSpec
    apply_watermark: bool
    ffmpeg_args: tuple[str, ...]
    c2pa: C2paProvenanceManifest


def load_preset(preset_id: str, presets_dir: Path | None = None) -> ReelPreset:
    root = presets_dir or PRESETS_DIR
    path = root / f"{preset_id}.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"Unknown preset '{preset_id}' ({path})")
    return ReelPreset.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def load_all_presets(presets_dir: Path | None = None) -> dict[str, ReelPreset]:
    return {pid: load_preset(pid, presets_dir) for pid in SIGNATURE_PRESET_IDS}


def load_export_matrix(matrix_path: Path | None = None) -> dict[str, PlatformExportSpec]:
    path = matrix_path or EXPORT_MATRIX_PATH
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {k: PlatformExportSpec.model_validate(v) for k, v in raw["platforms"].items()}


def build_export_job(
    *,
    preset_id: str,
    platform_id: str,
    source_bundle_sha256: str,
    watermark_entitled: bool,
) -> ExportRenderJob:
    preset = load_preset(preset_id)
    matrix = load_export_matrix()
    if platform_id not in matrix:
        raise KeyError(f"Unknown export platform '{platform_id}'")
    spec = matrix[platform_id]
    apply_wm = spec.watermark_free_tier and not watermark_entitled
    af_filter = f"loudnorm=I={spec.target_lufs}:TP={spec.true_peak_dbtp}:LRA=11"
    args = (
        "-s", f"{spec.width}x{spec.height}",
        "-r", str(spec.fps),
        "-b:v", f"{spec.video_bitrate_mbps:.1f}M",
        "-colorspace", spec.colorspace,
        "-pix_fmt", "yuv420p",
        "-af", af_filter,
    )
    c2pa = C2paProvenanceManifest(
        preset_id=preset.preset_id,
        platform_id=spec.platform_id,
        source_bundle_sha256=source_bundle_sha256,
        actions=("reframe_9x16", f"preset:{preset.preset_id}", "loudnorm_-14lufs", "dpdp_blur"),
    )
    return ExportRenderJob(
        preset=preset,
        platform=spec,
        apply_watermark=apply_wm,
        ffmpeg_args=args,
        c2pa=c2pa,
    )


def verify_export_probe(probe_json: dict[str, Any], spec: PlatformExportSpec, c2pa: C2paProvenanceManifest) -> list[str]:
    """Validate simulated/real ffprobe output + loudness + C2PA metadata against platform spec."""
    errs: list[str] = []
    if probe_json.get("width") != spec.width or probe_json.get("height") != spec.height:
        errs.append("resolution_mismatch")
    if probe_json.get("colorspace") != spec.colorspace:
        errs.append("colorspace_mismatch")
    if abs(float(probe_json.get("integrated_lufs", 0.0)) - spec.target_lufs) > 1.0:
        errs.append("loudness_out_of_tolerance")
    if float(probe_json.get("true_peak_dbtp", 0.0)) > spec.true_peak_dbtp + 0.1:
        errs.append("true_peak_exceeded")
    if not probe_json.get("c2pa_present") or not c2pa.ai_edited:
        errs.append("c2pa_missing")
    return errs


def compute_job_idempotency_key(
    *,
    bundle_id: str,
    preset_id: str,
    platform_id: str,
    cut_plan_hash: str,
) -> str:
    raw = f"{bundle_id}:{preset_id}:{platform_id}:{cut_plan_hash}"
    return f"render_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:24]}"
