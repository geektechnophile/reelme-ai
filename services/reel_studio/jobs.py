"""In-process render-job registry.

Renders are ffmpeg processes measured in seconds-to-minutes, so they never run inside the HTTP
request. One worker thread per job (bounded concurrency is the operator's job: this slice runs
behind one phone and one editor). Job state is persisted to `job.json` so a studio restart does
not lose the gallery.
"""

from __future__ import annotations

import json
import secrets
import shutil
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from services.reel_studio.ffmpeg import (
    FfmpegUnavailable,
    RenderFailed,
    ffmpeg_available,
    probe_media,
    resolve_ffmpeg,
    resolve_font,
)
from services.reel_studio.render import (
    InvalidPlan,
    ReelPlan,
    make_segment,
    render,
)
from services.reel_studio.settings import StudioSettings
from services.reel_studio.store import CaptureStore, CaptureStoreError, SessionFinalized

STATUS_QUEUED = "queued"
STATUS_RENDERING = "rendering"
STATUS_READY = "ready"
STATUS_FAILED = "failed"


@dataclass(slots=True)
class ReelJob:
    id: str
    session_id: str
    status: str
    progress: float
    error: str | None
    caption: str | None
    segment_count: int
    created_at: str
    duration_s: float | None
    video: Path | None
    poster: Path | None

    @property
    def workdir(self) -> Path:
        return Path(self.video).parent if self.video else Path(self.id)


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


class ReelJobs:
    """Create, run and track reel renders; `render_sync` exists for tests and CLI use."""

    def __init__(self, *, root: Path, store: CaptureStore, settings: StudioSettings) -> None:
        self._root = root
        self._root.mkdir(parents=True, exist_ok=True)
        self._store = store
        self._settings = settings
        self._lock = threading.Lock()
        self._jobs: dict[str, ReelJob] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._load_existing()

    # ------------------------------------------------------------------ persistence
    def _job_dir(self, job_id: str) -> Path:
        return self._root / job_id

    def _job_file(self, job_id: str) -> Path:
        return self._job_dir(job_id) / "job.json"

    def _load_existing(self) -> None:
        for directory in sorted(self._root.glob("reel_*"), key=lambda p: p.name, reverse=True):
            path = directory / "job.json"
            if not path.exists():
                continue
            raw = json.loads(path.read_text(encoding="utf-8"))
            video = directory / "reel.mp4" if raw.get("has_video") else None
            poster = directory / "poster.jpg" if raw.get("has_poster") else None
            status = str(raw.get("status", STATUS_FAILED))
            if status in (STATUS_QUEUED, STATUS_RENDERING):
                # The process died mid-render; the artifacts are untrustworthy.
                status = STATUS_FAILED
                raw["error"] = raw.get("error") or "render interrupted by a studio restart"
            self._jobs[str(raw["id"])] = ReelJob(
                id=str(raw["id"]),
                session_id=str(raw["session_id"]),
                status=status,
                progress=1.0 if status == STATUS_READY else float(raw.get("progress", 0.0)),
                error=raw.get("error"),
                caption=raw.get("caption"),
                segment_count=int(raw.get("segment_count", 0)),
                created_at=str(raw.get("created_at", _utc_now())),
                duration_s=raw.get("duration_s"),
                video=video if video and video.exists() else None,
                poster=poster if poster and poster.exists() else None,
            )

    def _persist(self, job: ReelJob) -> None:
        directory = self._job_dir(job.id)
        directory.mkdir(parents=True, exist_ok=True)
        payload = {
            "id": job.id,
            "session_id": job.session_id,
            "status": job.status,
            "progress": job.progress,
            "error": job.error,
            "caption": job.caption,
            "segment_count": job.segment_count,
            "created_at": job.created_at,
            "duration_s": job.duration_s,
            "has_video": job.video is not None,
            "has_poster": job.poster is not None,
        }
        tmp = self._job_file(job.id).with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(self._job_file(job.id))

    # ------------------------------------------------------------------ queries
    def get(self, job_id: str) -> ReelJob | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list_all(self) -> list[ReelJob]:
        with self._lock:
            return sorted(self._jobs.values(), key=lambda job: job.created_at, reverse=True)

    def _set(self, job: ReelJob, **changes: object) -> ReelJob:
        with self._lock:
            for key, value in changes.items():
                setattr(job, key, value)
            self._persist(job)
            return job

    # ------------------------------------------------------------------ lifecycle
    def submit(
        self,
        *,
        session_id: str,
        segments: list[tuple[str, float, float]],
        caption: str | None,
    ) -> ReelJob:
        job_id = f"reel_{secrets.token_hex(6)}"
        job = ReelJob(
            id=job_id,
            session_id=session_id,
            status=STATUS_QUEUED,
            progress=0.0,
            error=None,
            caption=caption,
            segment_count=len(segments),
            created_at=_utc_now(),
            duration_s=None,
            video=None,
            poster=None,
        )
        self._job_dir(job_id).mkdir(parents=True, exist_ok=False)
        with self._lock:
            self._jobs[job_id] = job
            self._persist(job)
        thread = threading.Thread(
            target=self.render_sync,
            args=(job_id, session_id, segments, caption),
            name=f"reel-render-{job_id}",
            daemon=True,
        )
        self._threads[job_id] = thread
        thread.start()
        return job

    def render_sync(
        self,
        job_id: str,
        session_id: str,
        segments: list[tuple[str, float, float]],
        caption: str | None,
    ) -> ReelJob:
        job = self.get(job_id)
        if job is None:  # pragma: no cover - only reachable via a deleted job
            raise KeyError(job_id)
        workdir = self._job_dir(job_id)
        try:
            if not ffmpeg_available(self._settings.ffmpeg_path):
                try:
                    resolve_ffmpeg(self._settings.ffmpeg_path)
                except FfmpegUnavailable as exc:
                    raise RenderFailed(str(exc)) from exc
            self._set(job, status=STATUS_RENDERING, progress=0.1)
            state = self._store.get(session_id)
            if not state.finalized or state.probe is None:
                raise CaptureStoreError("capture is not finalized yet")
            requests = [
                make_segment(angle_id, start_s=start_s, duration_s=duration_s)
                for angle_id, start_s, duration_s in segments
            ]
            self._set(job, progress=0.3)
            outcome = render(
                ReelPlan(
                    source=self._store.source_path(session_id),
                    probe=probe_media(
                        resolve_ffmpeg(self._settings.ffmpeg_path),
                        self._store.source_path(session_id),
                    ),
                    segments=tuple(requests),
                    caption=caption,
                    track=tuple(state.track) if state.track else (),
                ),
                workdir=workdir,
                binary=resolve_ffmpeg(self._settings.ffmpeg_path),
                timeout_s=self._settings.render_timeout_s,
                font_path=resolve_font(),
            )
            return self._set(
                job,
                status=STATUS_READY,
                progress=1.0,
                error=None,
                duration_s=outcome.duration_s,
                video=outcome.video,
                poster=outcome.poster,
            )
        except (InvalidPlan, CaptureStoreError, SessionFinalized, RenderFailed) as exc:
            return self._set(job, status=STATUS_FAILED, error=str(exc), progress=0.0)
        except Exception as exc:  # a failed render must never kill the server
            return self._set(
                job, status=STATUS_FAILED, error=f"{type(exc).__name__}: {exc}", progress=0.0
            )

    def delete(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.pop(job_id, None)
        if job is None:
            return False
        shutil.rmtree(self._job_dir(job_id), ignore_errors=True)
        return True

    def wait(self, job_id: str, timeout_s: float = 60.0) -> ReelJob | None:
        thread = self._threads.get(job_id)
        if thread is not None:
            thread.join(timeout_s)
        return self.get(job_id)
