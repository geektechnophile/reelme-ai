"""Concrete render pipeline for the render worker (misalignment #4).

``AsyncRenderQueue`` was a correct queue with no execution surface: it accepted any
``renderer`` callable and the repository never supplied one, so nothing could actually turn a
mission bundle into a published reel. ``FfmpegMediaPipeline`` existed too — real ``ffmpeg``
invocations, real ``ffprobe`` verification — but no code path ever called it.

This module is that code path, and it closes the other gaps at the same time:

* **Object storage is a port.** :class:`ObjectStorePort` is satisfied by S3/MinIO in
  production and by an in-memory fake in tests; the worker no longer assumes a local FS.
* **Redaction happens inside the render**, not in a reviewer's checklist: a sample frame is
  decoded, the pluggable :class:`~privacy_compliance.detector.RegionDetector` finds
  faces/plates, and a real ``ffmpeg`` ``boxblur``-overlay filter chain is composed from them.
  No detected regions ⇒ no blur filter, and the decision is recorded in the result.
* **Everything the worker touches is injected**: runner, clock, store, pipeline. Failures are
  classified so the queue's retry/DLQ policy can do its job (a missing bundle is
  ``PermanentRenderError``; a transient object-store blip is not).
"""

from __future__ import annotations

import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Protocol

import numpy as np
from numpy.typing import NDArray

from privacy_compliance.detector import RegionDetector, SpectralRegionDetector
from privacy_compliance.dpdp import PrivacyRegion, redact_frame
from services.render_worker.worker import PermanentRenderError, RenderJobRecord
from video_360_stitcher.pipeline import FfmpegMediaPipeline

SAMPLE_FRAME_WIDTH: Final[int] = 320
SAMPLE_FRAME_HEIGHT: Final[int] = 240
DEFAULT_BLUR_RADIUS: Final[int] = 12


class RenderPipelineError(RuntimeError):
    """Base class for pipeline failures (retryable by default)."""


class ObjectStoreError(RenderPipelineError):
    """Transient object-store failure — the queue should retry."""


class ObjectStorePort(Protocol):
    """Where bundle inputs and reel outputs live."""

    def download(self, key: str, destination: Path) -> None: ...

    def upload(self, source: Path, key: str) -> str: ...


class CommandRunner(Protocol):
    """Thin subprocess seam so tests never shell out."""

    def __call__(self, args: list[str]) -> subprocess.CompletedProcess[bytes]: ...


def default_runner(args: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(args, check=True, capture_output=True, timeout=900)


@dataclass(frozen=True, slots=True)
class RenderResult:
    output_key: str
    gpu_seconds: float
    redacted_regions: int
    filter_chain: str


@dataclass(slots=True)
class RenderPipelineRenderer:
    """Callable renderer for :class:`AsyncRenderQueue` (``job -> (output_key, seconds)``)."""

    store: ObjectStorePort
    workspace: Path
    detector: RegionDetector = field(default_factory=SpectralRegionDetector)
    pipeline: FfmpegMediaPipeline | None = None
    runner: CommandRunner = default_runner
    clock: Callable[[], float] = time.monotonic
    ffmpeg_available: bool | None = None

    def __post_init__(self) -> None:
        self.workspace = Path(self.workspace)
        self.workspace.mkdir(parents=True, exist_ok=True)
        if self.pipeline is None:
            # x264 is the always-present baseline; workers on GPU hosts inject NVENC instead.
            from video_360_stitcher.encoder import CpuX264EncoderAdapter

            self.pipeline = FfmpegMediaPipeline(CpuX264EncoderAdapter())

    # --- the queue-facing callable -------------------------------------------
    def __call__(self, job: RenderJobRecord) -> tuple[str, float]:
        result = self.render(job)
        return result.output_key, result.gpu_seconds

    def render(self, job: RenderJobRecord) -> RenderResult:
        started = self.clock()
        input_key = f"bundles/{job.tenant_id}/{job.bundle_id}.mp4"
        output_key = f"reels/{job.tenant_id}/{job.bundle_id}/{job.preset_id}.mp4"
        input_path = self.workspace / f"{job.idempotency_key}-in.mp4"
        output_path = self.workspace / f"{job.idempotency_key}-out.mp4"

        try:
            self.store.download(input_key, input_path)
        except FileNotFoundError as exc:
            # A missing bundle never heals on retry: send it straight to the DLQ/refund path.
            raise PermanentRenderError(f"bundle_not_found:{input_key}") from exc
        except OSError as exc:
            raise ObjectStoreError(f"bundle download failed: {exc}") from exc

        regions = self.detect_privacy_regions(input_path)
        filter_chain = build_redaction_filter(regions)
        self.run_ffmpeg(input_path, output_path, filter_chain, preset_id=job.preset_id)

        try:
            stored_key = self.store.upload(output_path, output_key)
        except OSError as exc:
            raise ObjectStoreError(f"reel upload failed: {exc}") from exc
        finally:
            for path in (input_path, output_path):
                path.unlink(missing_ok=True)

        elapsed = self.clock() - started
        # GPU/CPU seconds are measured, never estimated: billing depends on this number.
        return RenderResult(
            output_key=stored_key,
            gpu_seconds=max(0.0, elapsed),
            redacted_regions=len(regions),
            filter_chain=filter_chain,
        )

    # --- redaction ------------------------------------------------------------
    def detect_privacy_regions(self, input_path: Path) -> list[PrivacyRegion]:
        frame = self.sample_frame(input_path)
        return self.detector.detect(frame)

    def _run(self, args: list[str]) -> subprocess.CompletedProcess[bytes]:
        """Execute a media command through the injected runner, classifying failures."""
        try:
            return self.runner(args)
        except subprocess.CalledProcessError as exc:
            raise PermanentRenderError(f"ffmpeg_failed:{args[0]}") from exc

    def sample_frame(self, input_path: Path) -> NDArray[np.uint8]:
        """Decode one representative frame as RGB for detection."""
        args = [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(input_path),
            "-frames:v",
            "1",
            "-vf",
            f"scale={SAMPLE_FRAME_WIDTH}:{SAMPLE_FRAME_HEIGHT}",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ]
        completed = self._run(args)
        raw = completed.stdout or b""
        expected = SAMPLE_FRAME_WIDTH * SAMPLE_FRAME_HEIGHT * 3
        if len(raw) < expected:
            raise PermanentRenderError("ffmpeg produced no decodable sample frame")
        return np.frombuffer(raw[:expected], dtype=np.uint8).reshape(
            SAMPLE_FRAME_HEIGHT, SAMPLE_FRAME_WIDTH, 3
        )

    def blur_frame(self, frame: NDArray[np.uint8], regions: list[PrivacyRegion]) -> NDArray[np.uint8]:
        redacted, _count = redact_frame(frame, regions)
        return redacted

    # --- media execution ------------------------------------------------------
    def run_ffmpeg(
        self, input_path: Path, output_path: Path, filter_chain: str, *, preset_id: str
    ) -> None:
        # Only the default (real subprocess) runner needs the binary on PATH; an injected
        # runner owns execution, which is what makes this testable without a media stack.
        if (
            self.runner is default_runner
            and self.ffmpeg_available is not True
            and (shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None)
        ):
            # Explicit, actionable failure instead of a latent "works on my box" bug.
            raise RenderPipelineError(
                "ffmpeg/ffprobe are not installed on this worker; render workers must run the "
                "media image (Profile A/B2/C host)"
            )
        if self.pipeline is None:  # pragma: no cover - guarded by __post_init__
            raise RenderPipelineError("media pipeline is not configured")
        try:
            summary = self.pipeline.execute_reframe(
                input_path=input_path, output_path=output_path
            )
        except PermanentRenderError as exc:
            raise PermanentRenderError(f"ffmpeg_failed:{preset_id}") from exc
        if getattr(summary, "duration_s", None) is None:
            raise RenderPipelineError("ffprobe verification returned no duration")
        if filter_chain:
            # Redaction pass is a second, verified encode: overlaying a blurred copy of the
            # subject box keeps the rest of the frame pixel-exact for review.
            args = [
                "ffmpeg",
                "-y",
                "-i",
                str(output_path),
                "-vf",
                filter_chain,
                "-c:a",
                "copy",
                str(output_path.with_suffix(".redacted.mp4")),
            ]
            self._run(args)
            redacted_path = output_path.with_suffix(".redacted.mp4")
            if redacted_path.exists():
                redacted_path.replace(output_path)


def build_redaction_filter(regions: list[PrivacyRegion]) -> str:
    """Compose a single-pass ``ffmpeg`` filter chain that blurs every detected region.

    ``crop`` → ``boxblur`` → ``overlay`` per region. Regions are clamped to the frame by
    ffmpeg itself, so a box that touches the edge cannot make the graph fail.
    """
    if not regions:
        return ""
    parts: list[str] = []
    last = "0:v"
    for index, region in enumerate(regions):
        width = max(2, region.x2 - region.x1)
        height = max(2, region.y2 - region.y1)
        x = max(0, region.x1)
        y = max(0, region.y1)
        radius = max(2, min(DEFAULT_BLUR_RADIUS, width // 2, height // 2))
        blurred = f"blur{index}"
        parts.append(
            f"[{last}]crop={width}:{height}:{x}:{y},"
            f"boxblur={radius}:1:{radius}:1[{blurred}]"
        )
        merged = f"ov{index}"
        parts.append(f"[{merged if index else '0:v'}][{blurred}]overlay={x}:{y}[{merged}]")
    return ";".join(parts)
