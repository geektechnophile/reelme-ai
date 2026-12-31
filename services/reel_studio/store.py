"""Durable, resumable capture-session storage for the reel studio slice.

The phone uploads MediaRecorder chunks as they are produced, in parallel and possibly out of
order or twice (mobile networks do both). Chunks are therefore stored as numbered parts and
assembled on finalize, never appended to a growing file: a re-sent part simply overwrites its
own file, and a dropped connection resumes from `received_seqs`.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from services.reel_studio.angles import TrackPoint

PART_NAME = "{:06d}.bin"


class CaptureStoreError(RuntimeError):
    """Base class for capture-store failures surfaced to the API as 4xx."""


class SessionNotFound(CaptureStoreError):
    pass


class SessionFinalized(CaptureStoreError):
    pass


class IncompleteCapture(CaptureStoreError):
    pass


class ChecksumMismatch(CaptureStoreError):
    pass


class SizeLimitExceeded(CaptureStoreError):
    pass


@dataclass(frozen=True, slots=True)
class Probe:
    duration_s: float
    width: int
    height: int
    has_audio: bool


@dataclass(frozen=True, slots=True)
class SessionState:
    id: str
    created_at: str
    label: str | None
    finalized: bool
    received_seqs: list[int]
    bytes_received: int
    track: list[TrackPoint] = field(default_factory=list)
    probe: Probe | None = None

    def next_expected_seq(self) -> int:
        seen = set(self.received_seqs)
        index = 0
        while index in seen:
            index += 1
        return index


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _new_session_id() -> str:
    return f"cap_{secrets.token_hex(6)}"


class CaptureStore:
    """Filesystem-backed capture sessions: `sessions/<id>/parts/*.bin` + `session.json`."""

    def __init__(
        self,
        root: Path,
        *,
        max_chunk_bytes: int,
        max_session_bytes: int,
        max_frame_bytes: int = 1024 * 1024,
    ) -> None:
        self._root = root
        self._root.mkdir(parents=True, exist_ok=True)
        self._max_chunk_bytes = max_chunk_bytes
        self._max_session_bytes = max_session_bytes
        self._max_frame_bytes = max_frame_bytes
        self._lock = threading.Lock()

    def _dir(self, session_id: str) -> Path:
        if not session_id.startswith("cap_") or "/" in session_id or ".." in session_id:
            raise SessionNotFound(session_id)
        return self._root / session_id

    def _metadata_path(self, session_id: str) -> Path:
        return self._dir(session_id) / "session.json"

    def _read_metadata(self, session_id: str) -> dict[str, Any]:
        path = self._metadata_path(session_id)
        if not path.exists():
            raise SessionNotFound(session_id)
        payload: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return payload

    def _write_metadata(self, session_id: str, payload: dict[str, Any]) -> None:
        path = self._metadata_path(session_id)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)

    def create_session(
        self, *, label: str | None = None, track: list[TrackPoint] | None = None
    ) -> SessionState:
        session_id = _new_session_id()
        while self._dir(session_id).exists():  # pragma: no cover - collision impossible in practice
            session_id = _new_session_id()
        with self._lock:
            self._dir(session_id).mkdir(parents=True, exist_ok=False)
            (self._dir(session_id) / "parts").mkdir()
            self._write_metadata(
                session_id,
                {
                    "id": session_id,
                    "created_at": _utc_now(),
                    "label": label,
                    "finalized": False,
                    "probe": None,
                    "track": [{"t": p.t, "x": p.x, "y": p.y} for p in (track or [])],
                },
            )
        return self.get(session_id)

    def get(self, session_id: str) -> SessionState:
        meta = self._read_metadata(session_id)
        parts = sorted((self._dir(session_id) / "parts").glob("*.bin"))
        seqs = [int(part.stem) for part in parts]
        probe_raw = meta.get("probe")
        probe = (
            Probe(
                duration_s=float(probe_raw["duration_s"]),
                width=int(probe_raw["width"]),
                height=int(probe_raw["height"]),
                has_audio=bool(probe_raw["has_audio"]),
            )
            if probe_raw
            else None
        )
        return SessionState(
            id=meta["id"],
            created_at=meta["created_at"],
            label=meta.get("label"),
            finalized=bool(meta.get("finalized")),
            received_seqs=seqs,
            bytes_received=sum(part.stat().st_size for part in parts),
            track=[TrackPoint(t=float(p["t"]), x=float(p["x"]), y=float(p["y"]))
                   for p in meta.get("track", [])],
            probe=probe,
        )

    def put_chunk(
        self, session_id: str, seq: int, data: bytes, *, sha256: str | None = None
    ) -> SessionState:
        if seq < 0:
            raise IncompleteCapture("chunk sequence must be >= 0")
        if len(data) > self._max_chunk_bytes:
            raise SizeLimitExceeded(
                f"chunk of {len(data)} bytes exceeds the {self._max_chunk_bytes} byte limit"
            )
        if sha256:
            digest = hashlib.sha256(data).hexdigest()
            if digest != sha256.lower():
                raise ChecksumMismatch(f"chunk {seq} sha256 mismatch")
        with self._lock:
            meta = self._read_metadata(session_id)
            if meta.get("finalized"):
                raise SessionFinalized(session_id)
            state = self.get(session_id)
            if state.bytes_received + len(data) > self._max_session_bytes:
                raise SizeLimitExceeded("capture session exceeded its byte budget")
            parts = self._dir(session_id) / "parts"
            target = parts / PART_NAME.format(seq)
            tmp = target.with_suffix(".bin.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, target)
        return self.get(session_id)

    def update_track(self, session_id: str, track: list[TrackPoint]) -> SessionState:
        """Replace the subject track (the phone streams taps; finalize sends the full list)."""
        with self._lock:
            meta = self._read_metadata(session_id)
            if meta.get("finalized"):
                raise SessionFinalized(session_id)
            meta["track"] = [{"t": p.t, "x": p.x, "y": p.y} for p in track]
            self._write_metadata(session_id, meta)
        return self.get(session_id)

    def assemble(self, session_id: str) -> Path:
        """Concatenate parts in sequence order into a single source file (idempotent)."""
        state = self.get(session_id)
        if not state.received_seqs:
            raise IncompleteCapture("no chunks were uploaded")
        expected = list(range(len(state.received_seqs)))
        if state.received_seqs != expected:
            missing = sorted(set(range(state.received_seqs[-1] + 1)) - set(state.received_seqs))
            raise IncompleteCapture(
                f"capture has gaps at sequence(s) {missing[:8]}"
                f"{'…' if len(missing) > 8 else ''}"
            )
        source = self.source_path(session_id)
        tmp = source.with_suffix(".webm.tmp")
        with tmp.open("wb") as handle:
            for seq in state.received_seqs:
                handle.write((self._dir(session_id) / "parts" / PART_NAME.format(seq)).read_bytes())
        os.replace(tmp, source)
        return source

    def finalize(self, session_id: str, probe: Probe) -> SessionState:
        with self._lock:
            meta = self._read_metadata(session_id)
            if meta.get("finalized"):
                return self.get(session_id)
            self.assemble(session_id)
            meta["finalized"] = True
            meta["probe"] = {
                "duration_s": probe.duration_s,
                "width": probe.width,
                "height": probe.height,
                "has_audio": probe.has_audio,
            }
            self._write_metadata(session_id, meta)
        return self.get(session_id)

    def source_path(self, session_id: str) -> Path:
        return self._dir(session_id) / "source.webm"

    def frame_path(self, session_id: str) -> Path:
        return self._dir(session_id) / "frame.jpg"

    def put_frame(self, session_id: str, data: bytes) -> float:
        """Store the newest preview frame for a live session; returns its age (0s).

        Preview frames are a *relay*, not an artifact: one file, overwritten in place, so a viewer
        polling it always gets the latest frame and nothing accumulates on disk.
        """
        if not data:
            raise IncompleteCapture("empty frame")
        if len(data) > self._max_frame_bytes:
            raise SizeLimitExceeded(
                f"frame of {len(data)} bytes exceeds the {self._max_frame_bytes} byte limit"
            )
        with self._lock:
            meta = self._read_metadata(session_id)
            if meta.get("finalized"):
                raise SessionFinalized(session_id)
            target = self.frame_path(session_id)
            tmp = target.with_suffix(".jpg.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, target)
        return 0.0

    def frame_age_ms(self, session_id: str) -> int | None:
        path = self.frame_path(session_id)
        if not path.exists():
            return None
        age = max(0.0, time.time() - path.stat().st_mtime)
        return int(age * 1000)

    def delete(self, session_id: str) -> bool:
        """Remove a capture and its parts. Rendered reels keep their own MP4."""
        directory = self._dir(session_id)
        if not directory.exists():
            return False
        shutil.rmtree(directory, ignore_errors=True)
        return True

    def list_sessions(self) -> list[SessionState]:
        sessions: list[SessionState] = []
        for directory in sorted(self._root.glob("cap_*"), key=lambda p: p.name, reverse=True):
            try:
                sessions.append(self.get(directory.name))
            except CaptureStoreError:  # pragma: no cover - half-written session directory
                continue
        return sessions
