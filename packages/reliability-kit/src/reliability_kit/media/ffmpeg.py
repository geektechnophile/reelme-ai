"""Real ffmpeg / ffprobe 360->9:16 execution & output verification pipeline (P2)."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from reliability_kit.media.encoders import EncoderAdapter


class MediaBackendUnavailableError(RuntimeError):
    """Raised honestly when ffmpeg/ffprobe binaries are absent on the current host."""


@dataclass(frozen=True, slots=True)
class FfprobeSummary:
    codec_name: str
    width: int
    height: int
    duration_s: float
    pix_fmt: str
    color_space: str
    has_audio: bool


def parse_ffprobe_json(raw_json: str) -> FfprobeSummary:
    data = json.loads(raw_json)
    streams = list(data.get("streams", []))
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise ValueError("ffprobe output contains no video stream")
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    fmt = data.get("format", {})
    return FfprobeSummary(
        codec_name=str(video.get("codec_name", "")),
        width=int(video.get("width", 0)),
        height=int(video.get("height", 0)),
        duration_s=float(fmt.get("duration", video.get("duration", 0.0))),
        pix_fmt=str(video.get("pix_fmt", "")),
        color_space=str(video.get("color_space", "")),
        has_audio=has_audio,
    )


class FfmpegMediaPipeline:
    """Builds and runs exact ``ffmpeg`` stitch/reframe/loudness commands + ``ffprobe`` verification."""

    def __init__(self, encoder: EncoderAdapter) -> None:
        self._encoder = encoder

    def build_reframe_command(
        self,
        *,
        input_path: Path,
        output_path: Path,
        width: int = 1080,
        height: int = 1920,
        yaw_deg: float = 0.0,
        pitch_deg: float = 0.0,
        roll_deg: float = 0.0,
        fov_deg: float = 90.0,
        bitrate_mbps: float = 16.0,
        target_lufs: float = -14.0,
    ) -> list[str]:
        vf = (
            f"v360=input=c6x1:output=flat:w={width}:h={height}"
            f":yaw={yaw_deg:.2f}:pitch={pitch_deg:.2f}:roll={roll_deg:.2f}:h_fov={fov_deg:.2f}"
        )
        af = f"loudnorm=I={target_lufs:.1f}:TP=-1.0:LRA=11"
        return [
            "ffmpeg",
            "-y",
            "-i",
            str(input_path),
            "-vf",
            vf,
            "-af",
            af,
            *self._encoder.ffmpeg_video_args(bitrate_mbps=bitrate_mbps),
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(output_path),
        ]

    def execute_reframe(
        self,
        *,
        input_path: Path,
        output_path: Path,
        width: int = 1080,
        height: int = 1920,
        bitrate_mbps: float = 16.0,
    ) -> FfprobeSummary:
        if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
            raise MediaBackendUnavailableError(
                "ffmpeg/ffprobe not installed; run on Profile A/B2/C host with GPU/CPU media tools."
            )
        cmd = self.build_reframe_command(
            input_path=input_path,
            output_path=output_path,
            width=width,
            height=height,
            bitrate_mbps=bitrate_mbps,
        )
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(output_path)],
            check=True,
            capture_output=True,
            text=True,
        )
        return parse_ffprobe_json(probe.stdout)
