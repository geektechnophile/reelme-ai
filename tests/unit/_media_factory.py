"""Synthetic media helpers for the reel-studio tests (no phone, no fixtures on disk)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from services.reel_studio.ffmpeg import FfmpegUnavailable, resolve_ffmpeg


def ffmpeg_or_skip() -> str:
    """Return an ffmpeg path or raise pytest.skip (surfaced by the caller)."""
    try:
        return resolve_ffmpeg().path
    except FfmpegUnavailable as exc:  # pragma: no cover - depends on the host image
        import pytest

        pytest.skip(str(exc))


def make_source_webm(path: Path, *, seconds: float = 6.0) -> Path:
    """A 1280x720 VP8/Opus clip with a moving pattern — what a phone would upload."""
    binary = ffmpeg_or_skip()
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            binary,
            "-hide_banner",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size=1280x720:rate=30:duration={seconds}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={seconds}",
            "-c:v",
            "libvpx",
            "-b:v",
            "1M",
            "-c:a",
            "libopus",
            "-shortest",
            str(path),
        ],
        check=True,
        capture_output=True,
        timeout=180,
    )
    return path


def split_bytes(path: Path, parts: int = 3) -> list[bytes]:
    raw = path.read_bytes()
    size = max(1, len(raw) // parts)
    return [raw[index * size : (index + 1) * size] for index in range(parts - 1)] + [
        raw[(parts - 1) * size :]
    ]
