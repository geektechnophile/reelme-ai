"""Compatibility shim → :mod:`reliability_kit.media.ffmpeg` (component C37)."""

from reliability_kit.media.ffmpeg import (
    FfmpegMediaPipeline,
    FfprobeSummary,
    MediaBackendUnavailableError,
    parse_ffprobe_json,
)

__all__ = [
    "FfmpegMediaPipeline",
    "FfprobeSummary",
    "MediaBackendUnavailableError",
    "parse_ffprobe_json",
]
