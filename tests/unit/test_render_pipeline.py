"""Render-worker execution surface + redaction detector (misalignments #4 and #15)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest
from services.render_worker.pipeline import (
    RenderPipelineRenderer,
    build_redaction_filter,
)
from services.render_worker.worker import AsyncRenderQueue, PermanentRenderError

from privacy_compliance.detector import (
    SpectralRegionDetector,
    evaluate_detector,
    synthetic_corpus,
)
from privacy_compliance.dpdp import PrivacyRegion


class FakeStore:
    def __init__(self, *, missing: bool = False) -> None:
        self.missing = missing
        self.downloads: list[str] = []
        self.uploads: list[tuple[str, str]] = []

    def download(self, key: str, destination: Path) -> None:
        self.downloads.append(key)
        if self.missing:
            raise FileNotFoundError(key)
        destination.write_bytes(b"fake-mp4")

    def upload(self, source: Path, key: str) -> str:
        self.uploads.append((source.name, key))
        return key


class FakeRunner:
    def __init__(self, frame: np.ndarray, *, fail: bool = False) -> None:
        self.frame = frame
        self.fail = fail
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str]) -> subprocess.CompletedProcess[bytes]:
        self.calls.append(args)
        if self.fail:
            raise subprocess.CalledProcessError(1, args)
        if "-f" in args and "rawvideo" in args:
            return subprocess.CompletedProcess(args, 0, stdout=self.frame.tobytes(), stderr=b"")
        return subprocess.CompletedProcess(args, 0, stdout=b"", stderr=b"")


class FakePipeline:
    def __init__(self) -> None:
        self.calls = 0

    def execute_reframe(self, *, input_path: Path, output_path: Path):  # type: ignore[no-untyped-def]
        self.calls += 1
        output_path.write_bytes(b"encoded")

        class _Summary:
            duration_s = 12.5

        return _Summary()


def _frame_with_face() -> np.ndarray:
    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    frame[:, :] = (18, 42, 96)
    frame[60:120, 80:140] = (198, 134, 66)
    return frame


def _job(**overrides: object):
    from services.render_worker.worker import RenderJobRecord

    base = dict(
        idempotency_key="job-1",
        tenant_id="tnt_a",
        bundle_id="bundle-1",
        preset_id="horizon_flip",
        platform_id="instagram",
        cost_usd=0.25,
    )
    base.update(overrides)
    return RenderJobRecord(**base)  # type: ignore[arg-type]


def _renderer(tmp_path: Path, store: FakeStore, runner: FakeRunner) -> RenderPipelineRenderer:
    renderer = RenderPipelineRenderer(
        store=store,
        workspace=tmp_path,
        detector=SpectralRegionDetector(),
        pipeline=FakePipeline(),  # type: ignore[arg-type]
        runner=runner,
        clock=lambda: 0.0,
    )
    return renderer


def test_pipeline_renders_redacts_and_uploads(tmp_path: Path) -> None:
    store, runner = FakeStore(), FakeRunner(_frame_with_face())
    renderer = _renderer(tmp_path, store, runner)

    result = renderer.render(_job())

    assert result.output_key == "reels/tnt_a/bundle-1/horizon_flip.mp4"
    assert result.redacted_regions >= 1
    assert "boxblur" in result.filter_chain
    assert store.uploads and store.uploads[0][1] == result.output_key
    # Sample-frame decode + redaction encode + reframe verification all ran.
    assert any("rawvideo" in call for call in runner.calls)


def test_pipeline_is_a_valid_queue_renderer(tmp_path: Path) -> None:
    store, runner = FakeStore(), FakeRunner(_frame_with_face())
    renderer = _renderer(tmp_path, store, runner)
    queue = AsyncRenderQueue()
    queue.submit(
        idempotency_key="job-1",
        tenant_id="tnt_a",
        bundle_id="bundle-1",
        preset_id="horizon_flip",
        platform_id="instagram",
    )

    record = queue.process_job("job-1", renderer)

    assert record.state == "SUCCEEDED"
    assert record.output_key is not None
    assert record.gpu_seconds >= 0.0


def test_missing_bundle_is_permanent_not_retried(tmp_path: Path) -> None:
    store, runner = FakeStore(missing=True), FakeRunner(_frame_with_face())
    with pytest.raises(PermanentRenderError):
        _renderer(tmp_path, store, runner).render(_job())


def test_no_detected_regions_means_no_blur_filter(tmp_path: Path) -> None:
    blank = np.zeros((240, 320, 3), dtype=np.uint8)
    blank[:, :] = (18, 42, 96)
    result = _renderer(tmp_path, FakeStore(), FakeRunner(blank)).render(_job())
    assert result.redacted_regions == 0
    assert result.filter_chain == ""


def test_ffmpeg_failure_is_permanent(tmp_path: Path) -> None:
    store, runner = FakeStore(), FakeRunner(_frame_with_face(), fail=True)
    with pytest.raises(PermanentRenderError):
        _renderer(tmp_path, store, runner).render(_job())


def test_redaction_filter_blurs_every_region() -> None:
    regions = [
        PrivacyRegion(10, 10, 60, 60, "FACE"),
        PrivacyRegion(100, 80, 200, 120, "LICENSE_PLATE"),
    ]
    chain = build_redaction_filter(regions)
    assert chain.count("boxblur") == 2
    assert "crop=50:50:10:10" in chain
    assert "crop=100:40:100:80" in chain


def test_detector_meets_the_98_percent_recall_gate() -> None:
    """The compliance claim is measured, not asserted in prose."""
    for seed in (7, 11, 23):
        report = evaluate_detector(SpectralRegionDetector(), synthetic_corpus(60, seed=seed))
        assert report.meets(min_recall=0.98), report.as_dict()
        assert report.precision >= 0.9, report.as_dict()


def test_redaction_removes_detail_inside_detected_regions() -> None:
    labelled = synthetic_corpus(1, seed=5)[0]
    detector = SpectralRegionDetector()
    regions = detector.detect(labelled.frame)
    assert regions, "detector found nothing in a corpus frame"

    renderer = RenderPipelineRenderer.__new__(RenderPipelineRenderer)
    blurred = RenderPipelineRenderer.blur_frame(renderer, labelled.frame, regions)
    region = regions[0]
    patch = blurred[region.y1 : region.y2, region.x1 : region.x2]
    original = labelled.frame[region.y1 : region.y2, region.x1 : region.x2]
    # A blocked-average blur collapses the local variance that identifies a face.
    assert float(patch.std()) < float(original.std())


def test_detector_rejects_malformed_frames() -> None:
    with pytest.raises(ValueError):
        SpectralRegionDetector().detect(np.zeros((10, 10), dtype=np.uint8))
