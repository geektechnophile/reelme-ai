"""Hardware-agnostic EncoderAdapter selection (NVENC / libx264 / Cloud GPU offload) (S10-T2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

HardwareProfile = Literal["PROFILE_A_RTX4070", "PROFILE_B1_ORIN_NX", "PROFILE_B2_RPI5", "PROFILE_C_CLOUD"]


@dataclass(frozen=True, slots=True)
class EncoderSpec:
    codec_name: str
    preset: str
    pixel_format: str
    is_hardware_accelerated: bool
    cloud_offload: bool
    extra_args: tuple[str, ...]


class EncoderAdapter(Protocol):
    @property
    def spec(self) -> EncoderSpec: ...
    def ffmpeg_video_args(self, *, bitrate_mbps: float) -> list[str]: ...


class NvencEncoderAdapter:
    def __init__(self, codec: Literal["h264_nvenc", "hevc_nvenc"] = "hevc_nvenc") -> None:
        self._spec = EncoderSpec(
            codec_name=codec,
            preset="p4",
            pixel_format="yuv420p",
            is_hardware_accelerated=True,
            cloud_offload=False,
            extra_args=("-rc", "vbr", "-colorspace", "bt709"),
        )

    @property
    def spec(self) -> EncoderSpec:
        return self._spec

    def ffmpeg_video_args(self, *, bitrate_mbps: float) -> list[str]:
        br = f"{max(1.0, bitrate_mbps):.1f}M"
        return [
            "-c:v", self._spec.codec_name,
            "-preset", self._spec.preset,
            "-pix_fmt", self._spec.pixel_format,
            "-b:v", br,
            *self._spec.extra_args,
        ]


class CpuX264EncoderAdapter:
    def __init__(self, preset: Literal["ultrafast", "medium"] = "ultrafast") -> None:
        self._spec = EncoderSpec(
            codec_name="libx264",
            preset=preset,
            pixel_format="yuv420p",
            is_hardware_accelerated=False,
            cloud_offload=False,
            extra_args=("-colorspace", "bt709", "-movflags", "+faststart"),
        )

    @property
    def spec(self) -> EncoderSpec:
        return self._spec

    def ffmpeg_video_args(self, *, bitrate_mbps: float) -> list[str]:
        br = f"{max(0.5, bitrate_mbps):.1f}M"
        return [
            "-c:v", self._spec.codec_name,
            "-preset", self._spec.preset,
            "-pix_fmt", self._spec.pixel_format,
            "-b:v", br,
            *self._spec.extra_args,
        ]


class CloudOffloadEncoderAdapter:
    def __init__(self) -> None:
        self._spec = EncoderSpec(
            codec_name="cloud_gpu_offload",
            preset="raw_dual_stream",
            pixel_format="yuv420p",
            is_hardware_accelerated=False,
            cloud_offload=True,
            extra_args=(),
        )

    @property
    def spec(self) -> EncoderSpec:
        return self._spec

    def ffmpeg_video_args(self, *, bitrate_mbps: float) -> list[str]:
        return ["-c:v", "copy"]


def select_encoder(
    profile: HardwareProfile,
    *,
    nvenc_available: bool = True,
) -> EncoderAdapter:
    """Pick optimal encoder for RTX/Orin NX/AGX vs CPU fallback vs Cloud offload."""
    if profile == "PROFILE_C_CLOUD":
        return CloudOffloadEncoderAdapter()
    if profile in ("PROFILE_A_RTX4070", "PROFILE_B1_ORIN_NX") and nvenc_available:
        return NvencEncoderAdapter()
    return CpuX264EncoderAdapter(preset="ultrafast")
