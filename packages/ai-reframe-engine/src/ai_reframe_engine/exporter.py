"""Reel preset & export-spec surface (components C39/C40).

The loaders, models and C2PA/probe verification are generic media engineering and live in
``reliability_kit.media.export_specs``. The *data* — which signature presets ship, their YAML,
the platform matrix — is product content and stays here, which is why this module supplies the
default paths and ids and delegates to the kit.
"""

from pathlib import Path

from reliability_kit.media.export_specs import (
    C2paProvenanceManifest,
    ExportRenderJob,
    PlatformExportSpec,
    ReelPreset,
    compute_job_idempotency_key,
    verify_export_probe,
)
from reliability_kit.media.export_specs import build_export_job as _build_export_job
from reliability_kit.media.export_specs import load_all_presets as _load_all_presets
from reliability_kit.media.export_specs import load_export_matrix as _load_export_matrix
from reliability_kit.media.export_specs import load_preset as _load_preset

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


def load_preset(preset_id: str, presets_dir: Path | None = None) -> ReelPreset:
    return _load_preset(preset_id, presets_dir or PRESETS_DIR)


def load_all_presets(presets_dir: Path | None = None) -> dict[str, ReelPreset]:
    return _load_all_presets(SIGNATURE_PRESET_IDS, presets_dir or PRESETS_DIR)


def load_export_matrix(matrix_path: Path | None = None) -> dict[str, PlatformExportSpec]:
    return _load_export_matrix(matrix_path or EXPORT_MATRIX_PATH)


def build_export_job(
    *,
    preset_id: str,
    platform_id: str,
    source_bundle_sha256: str,
    watermark_entitled: bool,
    presets_dir: Path | None = None,
    matrix_path: Path | None = None,
) -> ExportRenderJob:
    """Resolve this product's preset/platform data, then delegate the mechanics to the kit."""
    preset = load_preset(preset_id, presets_dir)
    matrix = load_export_matrix(matrix_path)
    if platform_id not in matrix:
        raise KeyError(f"Unknown export platform '{platform_id}'")
    return _build_export_job(
        preset=preset,
        spec=matrix[platform_id],
        source_bundle_sha256=source_bundle_sha256,
        watermark_entitled=watermark_entitled,
    )


__all__ = [
    "EXPORT_MATRIX_PATH",
    "PRESETS_DIR",
    "SIGNATURE_PRESET_IDS",
    "C2paProvenanceManifest",
    "ExportRenderJob",
    "PlatformExportSpec",
    "ReelPreset",
    "build_export_job",
    "compute_job_idempotency_key",
    "load_all_presets",
    "load_export_matrix",
    "load_preset",
    "verify_export_probe",
]
