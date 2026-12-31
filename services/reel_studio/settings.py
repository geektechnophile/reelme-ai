"""Runtime settings for the reel studio capture→publish slice.

Everything is environment-driven: the studio is a *slice* (phone capture → server render →
downloadable vertical reel), not the multi-tenant control plane, so it deliberately has no
signed config layer. Values here are operational limits, not product thresholds.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DATA_DIR = Path(".reel_studio")
# React UI build (apps/reel-studio-ui/dist). Overridable so tests can serve a fake bundle.
DEFAULT_UI_DIST = Path(__file__).resolve().parents[2] / "apps" / "reel-studio-ui" / "dist"
DEFAULT_CHUNK_SECONDS = 2.0
DEFAULT_MAX_CHUNK_BYTES = 48 * 1024 * 1024
DEFAULT_MAX_SESSION_BYTES = 8 * 1024 * 1024 * 1024
DEFAULT_MAX_FRAME_BYTES = 1024 * 1024
DEFAULT_PORT = 8099


def _env_float(name: str, fallback: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return fallback
    try:
        return float(raw)
    except ValueError as exc:  # pragma: no cover - operator error path
        raise SystemExit(f"{name} must be a number, got {raw!r}") from exc


def _env_int(name: str, fallback: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return fallback
    try:
        return int(raw)
    except ValueError as exc:  # pragma: no cover - operator error path
        raise SystemExit(f"{name} must be an integer, got {raw!r}") from exc


@dataclass(frozen=True, slots=True)
class StudioSettings:
    """Filesystem layout, upload limits and render knobs for one studio instance."""

    data_dir: Path = DEFAULT_DATA_DIR
    chunk_seconds: float = DEFAULT_CHUNK_SECONDS
    max_chunk_bytes: int = DEFAULT_MAX_CHUNK_BYTES
    max_session_bytes: int = DEFAULT_MAX_SESSION_BYTES
    max_frame_bytes: int = DEFAULT_MAX_FRAME_BYTES
    token: str | None = None
    ffmpeg_path: str | None = None
    render_timeout_s: float = 900.0
    ui_dist: Path = DEFAULT_UI_DIST
    tls_cert: Path | None = None
    tls_key: Path | None = None

    @classmethod
    def from_env(cls) -> StudioSettings:
        token = os.environ.get("REEL_STUDIO_TOKEN", "").strip() or None
        ffmpeg = os.environ.get("REEL_STUDIO_FFMPEG", "").strip() or None
        ui_dist = os.environ.get("REEL_STUDIO_UI_DIST", "").strip()
        tls_cert = os.environ.get("REEL_STUDIO_TLS_CERT", "").strip()
        tls_key = os.environ.get("REEL_STUDIO_TLS_KEY", "").strip()
        return cls(
            data_dir=Path(os.environ.get("REEL_STUDIO_DATA", str(DEFAULT_DATA_DIR))).expanduser(),
            chunk_seconds=_env_float("REEL_STUDIO_CHUNK_SECONDS", DEFAULT_CHUNK_SECONDS),
            max_chunk_bytes=_env_int("REEL_STUDIO_MAX_CHUNK_BYTES", DEFAULT_MAX_CHUNK_BYTES),
            max_session_bytes=_env_int("REEL_STUDIO_MAX_SESSION_BYTES", DEFAULT_MAX_SESSION_BYTES),
            max_frame_bytes=_env_int("REEL_STUDIO_MAX_FRAME_BYTES", DEFAULT_MAX_FRAME_BYTES),
            token=token,
            ffmpeg_path=ffmpeg,
            render_timeout_s=_env_float("REEL_STUDIO_RENDER_TIMEOUT_S", 900.0),
            ui_dist=Path(ui_dist).expanduser() if ui_dist else DEFAULT_UI_DIST,
            tls_cert=Path(tls_cert).expanduser() if tls_cert else None,
            tls_key=Path(tls_key).expanduser() if tls_key else None,
        )

    def ensure_dirs(self) -> None:
        for name in ("sessions", "reels"):
            (self.data_dir / name).mkdir(parents=True, exist_ok=True)
