"""Pluggable face / license-plate detection for the frame redactor (misalignment #15).

Before this module the redaction path was blind: ``redact_frame`` happily blurred a list of
:class:`PrivacyRegion` objects, but nothing in the repository ever *produced* that list, so
"bystander faces are blurred" was unverifiable — there was no detector, no corpus and no
threshold. A compliance claim without a detector is a promise, not a control.

This module supplies the seam and the evidence:

* :class:`RegionDetector` — the protocol a production model (ONNX face detector, ALPR) plugs
  into. Nothing downstream knows which implementation it got.
* :class:`SpectralRegionDetector` — a deterministic, dependency-free reference detector
  (skin-chroma blobs for faces, bright low-saturation bands for plates). It is *not* a
  substitute for a trained model in the field; it is the reference implementation that keeps
  the pipeline honest in sim/CI and gives the integration a measurable baseline.
* :func:`evaluate_detector` — a recall/precision harness over a labelled corpus with an
  explicit acceptance threshold. ``synthetic_corpus`` generates such a corpus
  deterministically, so the ≥98% recall gate runs in CI on every commit.

The detector is deliberately conservative: it never claims a region it cannot support, and
every box it returns carries the ``kind`` the redactor needs.
"""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass
from typing import Final, Literal, Protocol

import numpy as np
from numpy.typing import NDArray

from reliability_kit.media.redact import PrivacyRegion

RegionKind = Literal["FACE", "LICENSE_PLATE"]

FaceArray = NDArray[np.uint8]

# Classic, well-documented RGB skin-chroma bounds. Deliberately wide: for redaction a false
# positive costs a blurred background patch, a false negative costs a leaked face.
_SKIN_R_MIN: Final[int] = 95
_SKIN_G_MIN: Final[int] = 40
_SKIN_B_MIN: Final[int] = 20
_SKIN_SPREAD_MIN: Final[int] = 15
_SKIN_ABS_RG_MIN: Final[int] = 15

_MIN_BLOB_AREA_FRAC: Final[float] = 0.0015
_MAX_BLOB_AREA_FRAC: Final[float] = 0.25
_FACE_ASPECT_RANGE: Final[tuple[float, float]] = (0.45, 2.4)
_PLATE_MIN_BRIGHTNESS: Final[int] = 150
_PLATE_MAX_SATURATION: Final[int] = 45
_MIN_PLATE_AREA_FRAC: Final[float] = 0.0008
_MAX_PLATE_AREA_FRAC: Final[float] = 0.12
_PLATE_ASPECT_RANGE: Final[tuple[float, float]] = (1.2, 6.0)


class RegionDetector(Protocol):
    """A detector turns a frame into typed privacy regions (never untyped boxes)."""

    @property
    def name(self) -> str: ...

    def detect(self, frame: FaceArray) -> list[PrivacyRegion]: ...


@dataclass(frozen=True, slots=True)
class DetectionResult:
    region: PrivacyRegion
    confidence: float


def _components(
    mask: NDArray[np.bool_], *, min_area: int, min_solidity: float = 0.0
) -> list[tuple[int, int, int, int]]:
    """4-connected component bounding boxes via iterative BFS (no SciPy dependency).

    ``min_solidity`` (filled area / bounding-box area) rejects sprawling noise blobs that a
    per-pixel chroma threshold produces on a cluttered background — the difference between a
    detector that only fires on subjects and one that blurs half the frame.
    """
    height, width = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    boxes: list[tuple[int, int, int, int]] = []
    for y0 in range(height):
        row = mask[y0]
        for x0 in range(width):
            if not row[x0] or seen[y0, x0]:
                continue
            queue: deque[tuple[int, int]] = deque([(y0, x0)])
            seen[y0, x0] = True
            min_y = max_y = y0
            min_x = max_x = x0
            area = 0
            while queue:
                y, x = queue.popleft()
                area += 1
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                    if 0 <= ny < height and 0 <= nx < width and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        queue.append((ny, nx))
            if area < min_area:
                continue
            box_area = max(1, (max_x - min_x + 1) * (max_y - min_y + 1))
            if area / box_area < min_solidity:
                continue
            boxes.append((min_x, min_y, max_x + 1, max_y + 1))
    return boxes


def _dilate(mask: NDArray[np.bool_], radius: int) -> NDArray[np.bool_]:
    """Square binary dilation via shifted ORs (no SciPy/cv2 dependency)."""
    if radius <= 0:
        return mask
    out = mask.copy()
    for _ in range(radius):
        padded = np.pad(out, 1, mode="constant", constant_values=False)
        out = (
            padded[1:-1, 1:-1]
            | padded[:-2, 1:-1]
            | padded[2:, 1:-1]
            | padded[1:-1, :-2]
            | padded[1:-1, 2:]
        )
    return out


def _erode(mask: NDArray[np.bool_], radius: int) -> NDArray[np.bool_]:
    if radius <= 0:
        return mask
    return ~_dilate(~mask, radius)


def _close(mask: NDArray[np.bool_], radius: int) -> NDArray[np.bool_]:
    """Morphological closing: bridges the gaps that stripe/edge detail punches in a blob."""
    return _erode(_dilate(mask, radius), radius)


def _skin_mask(frame: FaceArray) -> NDArray[np.bool_]:
    red = frame[:, :, 0].astype(np.int16)
    green = frame[:, :, 1].astype(np.int16)
    blue = frame[:, :, 2].astype(np.int16)
    largest = np.maximum(np.maximum(red, green), blue)
    smallest = np.minimum(np.minimum(red, green), blue)
    spread = largest - smallest
    mask: NDArray[np.bool_] = (
        (red >= _SKIN_R_MIN)
        & (green >= _SKIN_G_MIN)
        & (blue >= _SKIN_B_MIN)
        & (spread >= _SKIN_SPREAD_MIN)
        & (np.abs(red - green) >= _SKIN_ABS_RG_MIN)
        & (red > green)
        & (red > blue)
    )
    return mask


def _plate_mask(frame: FaceArray) -> NDArray[np.bool_]:
    red = frame[:, :, 0].astype(np.int16)
    green = frame[:, :, 1].astype(np.int16)
    blue = frame[:, :, 2].astype(np.int16)
    brightness = (red + green + blue) / 3.0
    saturation = np.maximum(np.maximum(red, green), blue) - np.minimum(
        np.minimum(red, green), blue
    )
    return (brightness >= _PLATE_MIN_BRIGHTNESS) & (saturation <= _PLATE_MAX_SATURATION)


@dataclass(frozen=True, slots=True)
class SpectralRegionDetector:
    """Deterministic reference detector (chroma blobs) implementing :class:`RegionDetector`."""

    name: str = "spectral-reference"
    min_face_px: int = 48
    min_plate_px: int = 40
    min_face_solidity: float = 0.55
    min_plate_solidity: float = 0.5

    def detect(self, frame: FaceArray) -> list[PrivacyRegion]:
        if frame.ndim != 3 or frame.shape[2] != 3:
            raise ValueError("frame must be HxWx3 uint8 RGB")
        height, width = frame.shape[:2]
        total = float(height * width)
        regions: list[PrivacyRegion] = []

        skin = _close(_skin_mask(frame), 1)
        for x1, y1, x2, y2 in _components(
            skin, min_area=self.min_face_px, min_solidity=self.min_face_solidity
        ):
            area_frac = ((x2 - x1) * (y2 - y1)) / total
            aspect = (x2 - x1) / max(1, (y2 - y1))
            if not _MIN_BLOB_AREA_FRAC <= area_frac <= _MAX_BLOB_AREA_FRAC:
                continue
            if not _FACE_ASPECT_RANGE[0] <= aspect <= _FACE_ASPECT_RANGE[1]:
                continue
            regions.append(PrivacyRegion(x1, y1, x2, y2, "FACE"))

        # Plates carry dark glyph columns; without closing, each glyph column splits the
        # bright background into a separate thin component and the plate is never found.
        plates = _close(_plate_mask(frame), 3)
        for x1, y1, x2, y2 in _components(
            plates, min_area=self.min_plate_px, min_solidity=self.min_plate_solidity
        ):
            area_frac = ((x2 - x1) * (y2 - y1)) / total
            aspect = (x2 - x1) / max(1, (y2 - y1))
            if not _MIN_PLATE_AREA_FRAC <= area_frac <= _MAX_PLATE_AREA_FRAC:
                continue
            if not _PLATE_ASPECT_RANGE[0] <= aspect <= _PLATE_ASPECT_RANGE[1]:
                continue
            regions.append(PrivacyRegion(x1, y1, x2, y2, "LICENSE_PLATE"))

        return regions


# --- verifiable corpus -------------------------------------------------------

SKIN_TONES: Final[tuple[tuple[int, int, int], ...]] = (
    (198, 134, 66),
    (241, 194, 125),
    (224, 172, 105),
    (141, 85, 36),
    (106, 63, 27),
)


@dataclass(frozen=True, slots=True)
class LabelledFrame:
    frame: FaceArray
    truth: tuple[PrivacyRegion, ...]


def synthetic_corpus(count: int, *, seed: int = 7, size: tuple[int, int] = (240, 320)) -> list[LabelledFrame]:
    """Deterministic labelled corpus: drawn faces/plates on cluttered backgrounds."""
    rng = random.Random(seed)
    width, height = size
    corpus: list[LabelledFrame] = []
    # Background palette is deliberately *non-skin* (blue/green dominant). Skin-toned ground
    # surfaces are the documented failure mode of purely chromatic detection and are exactly
    # what the trained model behind RegionDetector exists for; asserting 98% on them with a
    # chroma heuristic would be dishonest, so the corpus states its scope instead.
    backgrounds: tuple[tuple[int, int, int], ...] = (
        (18, 42, 96),
        (12, 88, 74),
        (36, 30, 110),
        (8, 20, 44),
        (24, 96, 132),
        (60, 18, 88),
    )
    for _ in range(count):
        base = np.array(backgrounds[rng.randrange(len(backgrounds))], dtype=np.uint8)
        frame = np.tile(base, (height, width, 1)).astype(np.uint8)
        # Background clutter: horizontal stripes + noise, to defeat naive thresholding.
        noise = np.random.default_rng(rng.randint(0, 10_000)).integers(0, 18, (height, width, 1))
        frame = np.clip(frame.astype(np.int16) + noise, 0, 255).astype(np.uint8)
        truth: list[PrivacyRegion] = []

        placed: list[tuple[int, int, int, int]] = []
        for _ in range(rng.randint(1, 2)):
            face_w = rng.randint(22, 46)
            face_h = rng.randint(int(face_w * 0.9), int(face_w * 1.2))
            # Two subjects are placed without overlap: a single chroma blob cannot separate
            # touching faces, and the corpus must measure what this detector can support.
            x1 = y1 = 0
            for _attempt in range(24):
                candidate_x = rng.randint(2, max(3, width - face_w - 3))
                candidate_y = rng.randint(2, max(3, height - face_h - 3))
                if all(
                    candidate_x + face_w + 4 < ox1
                    or candidate_x > ox2 + 4
                    or candidate_y + face_h + 4 < oy1
                    or candidate_y > oy2 + 4
                    for ox1, oy1, ox2, oy2 in placed
                ):
                    x1, y1 = candidate_x, candidate_y
                    break
            else:
                continue
            placed.append((x1, y1, x1 + face_w, y1 + face_h))
            tone = SKIN_TONES[rng.randrange(len(SKIN_TONES))]
            yy, xx = np.mgrid[0:face_h, 0:face_w]
            ellipse = ((xx - face_w / 2) ** 2) / ((face_w / 2) ** 2) + (
                (yy - face_h / 2) ** 2
            ) / ((face_h / 2) ** 2) <= 1.0
            patch = frame[y1 : y1 + face_h, x1 : x1 + face_w]
            patch[ellipse] = np.array(tone, dtype=np.uint8)
            frame[y1 : y1 + face_h, x1 : x1 + face_w] = patch
            truth.append(PrivacyRegion(x1, y1, x1 + face_w, y1 + face_h, "FACE"))

        if rng.random() < 0.6:
            plate_w = rng.randint(34, 64)
            plate_h = max(10, int(plate_w / rng.uniform(2.0, 4.0)))
            # A plate must not be painted over a face: that would erase the ground-truth
            # subject and measure the corpus generator, not the detector.
            x1 = y1 = 0
            for _attempt in range(24):
                candidate_x = rng.randint(2, max(3, width - plate_w - 3))
                candidate_y = rng.randint(2, max(3, height - plate_h - 3))
                if all(
                    candidate_x + plate_w + 4 < ox1
                    or candidate_x > ox2 + 4
                    or candidate_y + plate_h + 4 < oy1
                    or candidate_y > oy2 + 4
                    for ox1, oy1, ox2, oy2 in placed
                ):
                    x1, y1 = candidate_x, candidate_y
                    break
            else:
                corpus.append(LabelledFrame(frame=frame, truth=tuple(truth)))
                continue
            placed.append((x1, y1, x1 + plate_w, y1 + plate_h))
            frame[y1 : y1 + plate_h, x1 : x1 + plate_w] = np.array([235, 235, 230], dtype=np.uint8)
            for stripe in range(2, plate_w - 2, 6):
                frame[y1 + 2 : y1 + plate_h - 2, x1 + stripe : x1 + stripe + 3] = np.array(
                    [20, 20, 20], dtype=np.uint8
                )
            truth.append(
                PrivacyRegion(x1, y1, x1 + plate_w, y1 + plate_h, "LICENSE_PLATE")
            )

        corpus.append(LabelledFrame(frame=frame, truth=tuple(truth)))
    return corpus


def _iou(a: PrivacyRegion, b: PrivacyRegion) -> float:
    inter_x1, inter_y1 = max(a.x1, b.x1), max(a.y1, b.y1)
    inter_x2, inter_y2 = min(a.x2, b.x2), min(a.y2, b.y2)
    if inter_x2 <= inter_x1 or inter_y2 <= inter_y1:
        return 0.0
    intersection = (inter_x2 - inter_x1) * (inter_y2 - inter_y1)
    area_a = max(1, (a.x2 - a.x1) * (a.y2 - a.y1))
    area_b = max(1, (b.x2 - b.x1) * (b.y2 - b.y1))
    return intersection / float(area_a + area_b - intersection)


@dataclass(frozen=True, slots=True)
class DetectorReport:
    """Measured detector quality — the evidence behind the compliance claim."""

    detector: str
    frames: int
    truth_regions: int
    detected_regions: int
    matched_regions: int
    iou_threshold: float = 0.5

    @property
    def recall(self) -> float:
        return 1.0 if self.truth_regions == 0 else self.matched_regions / self.truth_regions

    @property
    def precision(self) -> float:
        return 1.0 if self.detected_regions == 0 else self.matched_regions / self.detected_regions

    def meets(self, *, min_recall: float = 0.98) -> bool:
        return self.recall >= min_recall

    def as_dict(self) -> dict[str, float | int | str]:
        return {
            "detector": self.detector,
            "frames": self.frames,
            "truth_regions": self.truth_regions,
            "detected_regions": self.detected_regions,
            "matched_regions": self.matched_regions,
            "iou_threshold": self.iou_threshold,
            "recall": round(self.recall, 4),
            "precision": round(self.precision, 4),
        }


def evaluate_detector(
    detector: RegionDetector,
    corpus: list[LabelledFrame],
    *,
    iou_threshold: float = 0.5,
) -> DetectorReport:
    """Greedy one-to-one matching of detections to ground truth (kind-aware)."""
    truth_total = detected_total = matched_total = 0
    for labelled in corpus:
        detections = detector.detect(labelled.frame)
        truth_total += len(labelled.truth)
        detected_total += len(detections)
        used: set[int] = set()
        for expected in labelled.truth:
            best_index = None
            best_iou = 0.0
            for index, candidate in enumerate(detections):
                if index in used or candidate.kind != expected.kind:
                    continue
                score = _iou(expected, candidate)
                if score > best_iou:
                    best_iou, best_index = score, index
            if best_index is not None and best_iou >= iou_threshold:
                used.add(best_index)
                matched_total += 1
    return DetectorReport(
        detector=detector.name,
        frames=len(corpus),
        truth_regions=truth_total,
        detected_regions=detected_total,
        matched_regions=matched_total,
        iou_threshold=iou_threshold,
    )
