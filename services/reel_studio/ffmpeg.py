"""ffmpeg discovery, probing and process execution.

This sandbox (and many CI images) has no system ffmpeg. Rather than silently skipping renders,
we resolve a binary in a documented order and fail loudly with the candidate list when none is
usable:

1. `REEL_STUDIO_FFMPEG` — explicit path,
2. `ffmpeg` on `PATH`,
3. the `imageio-ffmpeg` wheel (optional extra `capture`), which ships a static build.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from services.reel_studio.store import Probe

DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)")
VIDEO_RE = re.compile(r"Stream #\d+:\d+.*: Video: .*?(\d{2,5})x(\d{2,5})")
AUDIO_RE = re.compile(r"Stream #\d+:\d+.*: Audio: ")
FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
)


class FfmpegUnavailable(RuntimeError):
    """No usable ffmpeg binary could be resolved."""


class RenderFailed(RuntimeError):
    """ffmpeg exited non-zero while rendering."""


@dataclass(frozen=True, slots=True)
class FfmpegBinary:
    path: str
    source: str


@lru_cache(maxsize=4)
def resolve_ffmpeg(explicit: str | None = None) -> FfmpegBinary:
    """Resolve an ffmpeg binary, or raise with the full candidate list."""
    tried: list[str] = []
    if explicit:
        candidate = Path(explicit).expanduser()
        if candidate.exists():
            return FfmpegBinary(path=str(candidate), source="REEL_STUDIO_FFMPEG")
        tried.append(f"REEL_STUDIO_FFMPEG={explicit} (missing)")
    on_path = shutil.which("ffmpeg")
    if on_path:
        return FfmpegBinary(path=on_path, source="PATH")
    tried.append("ffmpeg on PATH (not found)")
    try:  # optional dependency; absent in a slim deploy that provides its own ffmpeg
        import imageio_ffmpeg  # type: ignore[import-untyped]

        bundled = imageio_ffmpeg.get_ffmpeg_exe()
        if bundled and Path(bundled).exists():
            return FfmpegBinary(path=bundled, source="imageio-ffmpeg")
        tried.append("imageio-ffmpeg (no bundled binary)")
    except Exception:  # any import/platform failure means "not available"
        tried.append("imageio-ffmpeg (not installed)")
    raise FfmpegUnavailable(
        "no ffmpeg binary found; tried: " + "; ".join(tried)
        + ". Install ffmpeg, set REEL_STUDIO_FFMPEG, or `pip install imageio-ffmpeg`."
    )


def ffmpeg_available(explicit: str | None = None) -> bool:
    try:
        resolve_ffmpeg(explicit)
    except FfmpegUnavailable:
        return False
    return True


def resolve_font() -> str | None:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


def probe_media(binary: FfmpegBinary, path: Path) -> Probe:
    """Probe with `ffmpeg -i` (imageio-ffmpeg ships no ffprobe); parse the banner."""
    completed = subprocess.run(
        [binary.path, "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    stderr = completed.stderr or ""
    duration_match = DURATION_RE.search(stderr)
    video_match = VIDEO_RE.search(stderr)
    if not duration_match or not video_match:
        raise RenderFailed(f"could not probe {path.name}: {stderr.strip()[:400]}")
    hours, minutes, seconds = duration_match.groups()
    duration_s = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    return Probe(
        duration_s=round(duration_s, 3),
        width=int(video_match.group(1)),
        height=int(video_match.group(2)),
        has_audio=bool(AUDIO_RE.search(stderr)),
    )


def run_ffmpeg(
    binary: FfmpegBinary,
    args: list[str],
    *,
    timeout_s: float,
    cwd: Path | None = None,
) -> None:
    completed = subprocess.run(
        [binary.path, "-hide_banner", "-y", "-loglevel", "error", *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout_s,
        cwd=str(cwd) if cwd else None,
    )
    if completed.returncode != 0:
        raise RenderFailed(
            "ffmpeg exited "
            f"{completed.returncode}: {(completed.stderr or completed.stdout or '').strip()[:600]}"
        )
