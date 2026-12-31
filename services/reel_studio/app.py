"""FastAPI app for the capture→render→publish slice.

One page, two tabs, one origin (the phone records against the same host it downloads from):

* **Live** — camera preview with numbered subject marks, chunked parallel upload;
* **Studio** — raw captures (play/download/delete) and the cutter that renders vertical reels.

``/capture`` serves the same app and opens itself on the Live tab, so a phone bookmark keeps
working.

This is deliberately **not** the multi-tenant gateway: no lease, no preflight, no billing. It is
the fastest honest path from a phone lens to a downloadable 1080x1920 reel; auth is a single
optional shared token so a run exposed on a LAN is not wide open by accident.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from services.reel_studio.angles import ANGLE_LIBRARY, DEFAULT_ANGLE_ORDER
from services.reel_studio.ffmpeg import (
    FfmpegUnavailable,
    ffmpeg_available,
    probe_media,
    resolve_ffmpeg,
)
from services.reel_studio.jobs import ReelJob, ReelJobs
from services.reel_studio.models import (
    AngleResponse,
    ChunkAck,
    CreateSessionRequest,
    FinalizeRequest,
    HealthResponse,
    ReelRequest,
    ReelResponse,
    SessionResponse,
    TrackPointModel,
)
from services.reel_studio.render import InvalidPlan, make_segment
from services.reel_studio.settings import StudioSettings
from services.reel_studio.store import (
    CaptureStore,
    CaptureStoreError,
    ChecksumMismatch,
    IncompleteCapture,
    SessionFinalized,
    SessionNotFound,
    SessionState,
    SizeLimitExceeded,
)


def _session_payload(state: SessionState) -> SessionResponse:
    return SessionResponse(
        id=state.id,
        created_at=state.created_at,
        label=state.label,
        finalized=state.finalized,
        received_seqs=state.received_seqs,
        next_expected_seq=state.next_expected_seq(),
        bytes_received=state.bytes_received,
        duration_s=state.probe.duration_s if state.probe else None,
        width=state.probe.width if state.probe else None,
        height=state.probe.height if state.probe else None,
        has_audio=state.probe.has_audio if state.probe else None,
        track=[TrackPointModel(t=p.t, x=p.x, y=p.y) for p in state.track],
    )


def _reel_payload(job: ReelJob) -> ReelResponse:
    return ReelResponse(
        id=job.id,
        session_id=job.session_id,
        status=job.status,
        progress=job.progress,
        error=job.error,
        caption=job.caption,
        segment_count=job.segment_count,
        created_at=job.created_at,
        duration_s=job.duration_s,
        video_url=f"/v1/reels/{job.id}/video" if job.video else None,
        poster_url=f"/v1/reels/{job.id}/poster" if job.poster else None,
    )


def create_studio_app(settings: StudioSettings | None = None) -> FastAPI:
    resolved = settings or StudioSettings.from_env()
    resolved.ensure_dirs()
    store = CaptureStore(
        resolved.data_dir / "sessions",
        max_chunk_bytes=resolved.max_chunk_bytes,
        max_session_bytes=resolved.max_session_bytes,
        max_frame_bytes=resolved.max_frame_bytes,
    )
    jobs = ReelJobs(root=resolved.data_dir / "reels", store=store, settings=resolved)

    app = FastAPI(
        title="Reel Studio (capture → vertical reel)",
        version="0.1.0",
        description="Phone capture → server-side multi-framing vertical reel → download.",
    )
    app.state.settings = resolved
    app.state.store = store
    app.state.jobs = jobs

    def require_token(x_reel_token: str | None = Header(default=None)) -> None:
        if resolved.token and x_reel_token != resolved.token:
            raise HTTPException(status_code=401, detail="missing or invalid X-Reel-Token")

    def _handle(error: CaptureStoreError) -> HTTPException:
        if isinstance(error, SessionNotFound):
            return HTTPException(status_code=404, detail=str(error) or "unknown capture")
        if isinstance(error, SessionFinalized):
            return HTTPException(status_code=409, detail="capture already finalized")
        if isinstance(error, IncompleteCapture):
            return HTTPException(status_code=409, detail=str(error))
        if isinstance(error, ChecksumMismatch):
            return HTTPException(status_code=400, detail=str(error))
        if isinstance(error, SizeLimitExceeded):
            return HTTPException(status_code=413, detail=str(error))
        return HTTPException(status_code=400, detail=str(error))

    # ------------------------------------------------------------------ status
    @app.get("/healthz", response_model=HealthResponse)
    def healthz() -> HealthResponse:
        source: str | None = None
        available = ffmpeg_available(resolved.ffmpeg_path)
        if available:
            source = resolve_ffmpeg(resolved.ffmpeg_path).source
        return HealthResponse(
            status="ok",
            ffmpeg=available,
            ffmpeg_source=source,
            data_dir=str(resolved.data_dir.resolve()),
            sessions=len(store.list_sessions()),
            reels=len(jobs.list_all()),
        )

    @app.get("/v1/angles", response_model=list[AngleResponse])
    def list_angles() -> list[AngleResponse]:
        return [
            AngleResponse(id=angle.id, label=angle.label, description=angle.description)
            for angle in ANGLE_LIBRARY.values()
        ]

    # ------------------------------------------------------------------ capture
    @app.post(
        "/v1/sessions",
        response_model=SessionResponse,
        status_code=201,
        dependencies=[Depends(require_token)],
    )
    def create_session(request: CreateSessionRequest) -> SessionResponse:
        state = store.create_session(
            label=request.label,
            track=[point.to_domain() for point in request.track],
        )
        return _session_payload(state)

    @app.get("/v1/sessions", response_model=list[SessionResponse],
             dependencies=[Depends(require_token)])
    def list_sessions() -> list[SessionResponse]:
        return [_session_payload(state) for state in store.list_sessions()]

    @app.get("/v1/sessions/{session_id}", response_model=SessionResponse,
             dependencies=[Depends(require_token)])
    def get_session(session_id: str) -> SessionResponse:
        try:
            return _session_payload(store.get(session_id))
        except CaptureStoreError as error:
            raise _handle(error) from error

    @app.put("/v1/sessions/{session_id}/chunks/{seq}", response_model=ChunkAck,
             dependencies=[Depends(require_token)])
    async def put_chunk(
        session_id: str,
        seq: int,
        request: Request,
        x_chunk_sha256: str | None = Header(default=None),
    ) -> ChunkAck:
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > resolved.max_chunk_bytes:
            raise HTTPException(status_code=413, detail="chunk exceeds the byte limit")
        body = await request.body()
        if not body:
            raise HTTPException(status_code=400, detail="empty chunk")
        try:
            state = store.put_chunk(session_id, seq, body, sha256=x_chunk_sha256)
        except CaptureStoreError as error:
            raise _handle(error) from error
        return ChunkAck(
            session_id=state.id,
            seq=seq,
            received_seqs=state.received_seqs,
            next_expected_seq=state.next_expected_seq(),
            bytes_received=state.bytes_received,
        )

    @app.post("/v1/sessions/{session_id}/finalize", response_model=SessionResponse,
              dependencies=[Depends(require_token)])
    def finalize(session_id: str, request: FinalizeRequest | None = None) -> SessionResponse:
        try:
            if request and request.track:
                store.update_track(
                    session_id, [point.to_domain() for point in request.track]
                )
            store.assemble(session_id)
            if not ffmpeg_available(resolved.ffmpeg_path):
                raise HTTPException(
                    status_code=503,
                    detail=(
                        "ffmpeg is not available on this host, so the capture cannot be probed "
                        "or rendered; install it or set REEL_STUDIO_FFMPEG"
                    ),
                )
            probe = probe_media(
                resolve_ffmpeg(resolved.ffmpeg_path), store.source_path(session_id)
            )
            return _session_payload(store.finalize(session_id, probe))
        except CaptureStoreError as error:
            raise _handle(error) from error
        except FfmpegUnavailable as error:  # pragma: no cover - guarded above
            raise HTTPException(status_code=503, detail=str(error)) from error

    @app.put("/v1/sessions/{session_id}/frame", dependencies=[Depends(require_token)])
    async def put_frame(session_id: str, request: Request) -> JSONResponse:
        """Relay the newest preview frame so another device on the LAN can watch the take live."""
        body = await request.body()
        if not body:
            raise HTTPException(status_code=400, detail="empty frame")
        try:
            store.put_frame(session_id, body)
        except CaptureStoreError as error:
            raise _handle(error) from error
        return JSONResponse({"session_id": session_id, "bytes": len(body)})

    @app.get("/v1/sessions/{session_id}/frame")
    def get_frame(session_id: str) -> Response:
        try:
            store.get(session_id)
        except CaptureStoreError as error:
            raise _handle(error) from error
        path = store.frame_path(session_id)
        age_ms = store.frame_age_ms(session_id)
        if age_ms is None or not path.exists():
            raise HTTPException(status_code=404, detail="no live frame yet")
        return FileResponse(
            path,
            media_type="image/jpeg",
            headers={
                "Cache-Control": "no-store, max-age=0",
                "X-Frame-Age-Ms": str(age_ms),
            },
        )

    @app.get("/v1/sessions/{session_id}/source")
    def capture_source(session_id: str) -> Response:
        """The raw take, playable and seekable straight from the studio (Range supported)."""
        try:
            state = store.get(session_id)
        except CaptureStoreError as error:
            raise _handle(error) from error
        source = store.source_path(session_id)
        if not state.finalized or not source.exists():
            raise HTTPException(status_code=409, detail="capture is not finalized yet")
        return FileResponse(
            source, media_type="video/webm", filename=f"{session_id}.webm"
        )

    @app.delete("/v1/sessions/{session_id}", dependencies=[Depends(require_token)])
    def delete_capture(session_id: str) -> JSONResponse:
        try:
            store.get(session_id)
        except CaptureStoreError as error:
            raise _handle(error) from error
        if not store.delete(session_id):
            raise HTTPException(status_code=404, detail="unknown capture")
        return JSONResponse({"deleted": session_id})

    # ------------------------------------------------------------------ reels
    @app.post("/v1/reels", response_model=ReelResponse, status_code=202,
              dependencies=[Depends(require_token)])
    def create_reel(request: ReelRequest) -> ReelResponse:
        try:
            state = store.get(request.session_id)
        except CaptureStoreError as error:
            raise _handle(error) from error
        if not state.finalized:
            raise HTTPException(status_code=409, detail="capture must be finalized first")
        segments = [
            (segment.angle, segment.start_s, segment.duration_s) for segment in request.segments
        ]
        for angle_id, start_s, duration_s in segments:
            try:
                make_segment(angle_id, start_s=start_s, duration_s=duration_s)
            except InvalidPlan as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
        try:
            job = jobs.submit(
                session_id=request.session_id, segments=segments, caption=request.caption
            )
        except InvalidPlan as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return _reel_payload(job)

    @app.get("/v1/reels", response_model=list[ReelResponse],
             dependencies=[Depends(require_token)])
    def list_reels() -> list[ReelResponse]:
        return [_reel_payload(job) for job in jobs.list_all()]

    @app.get("/v1/reels/{reel_id}", response_model=ReelResponse,
             dependencies=[Depends(require_token)])
    def get_reel(reel_id: str) -> ReelResponse:
        job = jobs.get(reel_id)
        if job is None:
            raise HTTPException(status_code=404, detail="unknown reel")
        return _reel_payload(job)

    @app.get("/v1/reels/{reel_id}/video")
    def download_reel(reel_id: str) -> Response:
        job = jobs.get(reel_id)
        if job is None or job.video is None:
            raise HTTPException(status_code=404, detail="reel video not ready")
        return FileResponse(
            job.video, media_type="video/mp4", filename=f"{reel_id}.mp4"
        )

    @app.get("/v1/reels/{reel_id}/poster")
    def reel_poster(reel_id: str) -> Response:
        job = jobs.get(reel_id)
        if job is None or job.poster is None:
            raise HTTPException(status_code=404, detail="reel poster not ready")
        return FileResponse(job.poster, media_type="image/jpeg")

    @app.delete("/v1/reels/{reel_id}", dependencies=[Depends(require_token)])
    def delete_reel(reel_id: str) -> JSONResponse:
        if not jobs.delete(reel_id):
            raise HTTPException(status_code=404, detail="unknown reel")
        return JSONResponse({"deleted": reel_id})

    # ------------------------------------------------------------------ UI
    # The React app lives in apps/reel-studio-ui and is served from its Vite build. Nothing is
    # inlined here: one UI, one build, and a clear message instead of a blank page when the
    # bundle has not been built.
    ui_dist = resolved.ui_dist
    index_file = ui_dist / "index.html"
    if index_file.exists():
        assets = ui_dist / "assets"
        if assets.exists():
            app.mount("/ui/assets", StaticFiles(directory=assets), name="ui-assets")

        def _index() -> Response:
            return FileResponse(index_file, media_type="text/html")

    else:

        def _index() -> Response:
            return HTMLResponse(_build_missing_page(ui_dist), status_code=200)

    @app.get("/", include_in_schema=False)
    def studio_page() -> Response:
        return _index()

    @app.get("/capture", include_in_schema=False)
    def capture_page() -> Response:
        # Same app; it opens itself on the Live tab for this URL.
        return _index()

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> Response:
        return Response(status_code=204)

    @app.get("/v1/default-angles", response_model=list[str], include_in_schema=False)
    def default_angles() -> list[str]:
        return list(DEFAULT_ANGLE_ORDER)

    return app


def _build_missing_page(ui_dist: Path) -> str:
    """Served when the React bundle is absent — says exactly how to build it."""
    location = ui_dist.as_posix()
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8" />
<title>Reel Studio — UI not built</title>
<style>
  body {{ background:#0b0d12; color:#eef2f8; font:15px/1.6 -apple-system,BlinkMacSystemFont,
         "Segoe UI",Roboto,sans-serif; margin:0; padding:48px 20px; }}
  main {{ max-width:680px; margin:0 auto; }}
  code, pre {{ background:#161b26; border:1px solid #232b3c; border-radius:10px; padding:3px 7px;
              font-family:ui-monospace,Menlo,monospace; font-size:13px; }}
  pre {{ padding:14px 16px; overflow-x:auto; }}
  h1 {{ font-size:20px; }} a {{ color:#38bdf8; }} .muted {{ color:#8b95a8; }}
</style></head>
<body><main>
  <h1>Reel Studio UI is not built</h1>
  <p>The API is running — this page only stands in for the React app, which is compiled ahead of
     time so the studio ships no build toolchain to the browser.</p>
  <pre>make ui        # npm ci + vite build in apps/reel-studio-ui
make studio    # then reload this page</pre>
  <p class="muted">Expected bundle: <code>{location}/index.html</code>. Set
     <code>REEL_STUDIO_UI_DIST</code> to serve a build from somewhere else.</p>
  <p>API: <a href="/docs">/docs</a> · <a href="/healthz">/healthz</a> ·
     <a href="/v1/angles">/v1/angles</a></p>
</main></body></html>"""
