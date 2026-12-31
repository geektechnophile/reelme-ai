# Reel Studio — phone capture → vertical reel → download

**Scope of this slice:** forget flight control. A phone (on the drone, or in a hand) is the camera.
It streams the take to the server as it records, the server cuts it into vertical 9:16 reels using
several cinematic *framings* of that take, and the operator downloads the finished MP4 from a web
UI. Nothing here arms a motor, signs a policy, or talks to a flight controller.

Run it:

```bash
make install            # Python deps + the `capture` extra (bundled static ffmpeg)
make ui                 # npm ci + vite build for apps/reel-studio-ui
make studio             # http://<host>:8099/  → studio     /capture → phone page
REEL_STUDIO_DATA=/var/reel-studio REEL_STUDIO_TOKEN=… make studio
```

`/capture` must be opened over **HTTPS** (or `localhost`) — browsers refuse `getUserMedia`
otherwise. For local/LAN use: `make cert && make studio-lan` (self-signed cert with this machine's
LAN IPs as SANs, HTTPS straight from uvicorn). See the runbook §4 for the phone-side trust steps.

## The UI: a React app with two tabs

`apps/reel-studio-ui` — React 18 + TypeScript + Vite, `base: "/ui/"`, built ahead of time and
served by FastAPI from `dist/` (assets mounted at `/ui/assets`). There is no CDN, no runtime
transpiler and no build toolchain in the browser. `/` and `/capture` serve the same bundle;
`/capture` only changes the initial tab to **Live**.

If the bundle is missing, `/` returns a page that says so and prints `make ui` — never a blank
screen, and never a half-working app.

```bash
npm --prefix apps/reel-studio-ui ci       # install once
npm --prefix apps/reel-studio-ui run dev  # hot reload on :5173, proxies /v1 + /healthz to :8099
```

Component shape: `App` owns the tab state and health badge, `LiveTab` wraps the `useCapture`
hook (camera, marks, upload queue), `StudioTab` owns captures/cutter/reels, and the pure logic —
`lib/geometry.ts` (object-fit cover mapping), `lib/cutter.ts` (cut timeline) and `lib/format.ts` —
is unit-tested without a DOM. 16 vitest cases; `npm run lint|typecheck|test|build` all run in
`make check` and in CI.

**Tab 1 — Live.** Camera preview with a marking overlay on the person being followed. Each tap
drops a numbered mark (`#3 · 42.0% / 50.0% · t=6.2s`), drawn as a crosshair + ring with a dashed
trail between marks; the list under the preview keeps every mark with its timestamp. The details
column shows the current mark, camera raster/device, session id, recording state, codec, chunks
uploaded, bytes and pending uploads. Marks are created against the **source frame**, not the CSS
box, so they survive any screen size.

**Live relay (second screen).** While recording, the Live tab pushes a 720p JPEG every 250 ms to
`PUT /v1/sessions/{id}/frame`; `GET /v1/sessions/{id}/frame` serves the newest one with
`Cache-Control: no-store` and an `X-Frame-Age-Ms` header, and `/?watch=<session>` polls it at
~4 fps. One file, overwritten in place — frames never accumulate and never become the artifact.

**Tab 2 — Studio.** Raw captures first: each card plays the unedited take straight from
`GET /v1/sessions/{id}/source` (Range-capable, so scrubbing works), with raster, duration, chunk
count, size, mark count, plus *Download raw*, *Use in cutter* and *Delete*. The cutter below turns
the selected take into a reel: append angle cuts, set per-cut seconds, trim start, caption; render
progress is polled and the finished 1080×1920 MP4 lands in the reel gallery with download.

---

## 1. What the phone does

| Step | Detail |
| --- | --- |
| Camera | `getUserMedia({video: {facingMode: environment, width: 1920}, audio: true})` |
| Follow target | one tap on the preview stores the subject as a normalised `(x, y)` on the **source frame** (object-fit is compensated for), re-tap anytime; the whole path is sent with the take |
| Record | `MediaRecorder` at 8 Mbps with a **2 s timeslice** |
| Upload | every chunk is `PUT` immediately, up to 3 in flight, each with a SHA-256 header, retried with quadratic backoff |
| Resume | the session id and next expected sequence live in `localStorage`; a dead battery or a dropped signal resumes from the server's count |

Chunks are never appended to a growing file server-side. Each arrives as its own numbered part and
is only concatenated at finalize, which is what makes parallel upload and retries safe: a re-sent
part overwrites itself, and a gap is detected by name (`gaps at sequence(s) [3]`) instead of
producing a silently truncated video.

## 2. What the server does

```
POST /v1/sessions                       → session id (chunk config)
PUT  /v1/sessions/{id}/chunks/{seq}     → idempotent, checksummed, ≤48 MiB each
POST /v1/sessions/{id}/finalize         → assemble + probe (duration, raster, audio) 
POST /v1/reels                          → 202 + job id (renders on a worker thread)
GET  /v1/reels/{id}                     → status/progress/error
GET  /v1/reels/{id}/video | /poster     → the deliverable
```

Rendering is two ffmpeg generations per reel:

1. **Per cut** — seek `-ss/-t`, crop to the angle's virtual-camera window (optionally following the
   subject track with a piecewise-linear expression), `scale=1080:1920:lanczos`, `fps=30`,
   `yuv420p`, optional burned-in caption, CRF 18.
2. **Concat** — the cut list through the concat demuxer, one re-encode at CRF 20, source audio
   normalised to **−14 LUFS / −1 dBTP** with `loudnorm`, `+faststart`, and a poster frame.

The six framings live in `services/reel_studio/angles.py`; the maths is unit-tested against
landscape and portrait sources, including clamping when the subject is tapped at the frame edge.

## 3. Honest limitations (read before demoing)

* **"Multiple angles" from one lens are framings, not viewpoints.** A single camera cannot produce
  parallax. Over-shoulder, hero, lead-room are crops of the same frame — the UI says so. True
  multi-angle needs a second phone; the render pipeline accepts one source today, and multi-source
  cut sequences are the next step, not a shipped feature.
* **No auto-publish.** BR-30's OAuth draft publish and share sheet are not wired; "publish" here
  means *download the MP4*. Nothing leaves the box.
* **No bystander blur in this slice.** `privacy_compliance` (BR-20's ≥98 % blur detector) exists in
  this repo but is deliberately not in this path — a public reel without face redaction is a
  privacy decision an operator must make consciously, not a default.
* **No licensed music.** Source audio only, normalised. `LICENSED_CATALOG` / `BYO_CUE_HANDOFF`
  (BR-25) is not touched here.
* **Not the multi-tenant gateway.** One shared optional token, no tenant isolation, no lease, no
  billing, no SLOs. It is a capture→reel slice, not BR-22.
* **Source resolution matters.** From a 1080p source, the tighter framings upscale (a 405-px-wide
  crop blown up to 1080). Record 4K on the phone for a crisp hero framing.
* **Two encodes per cut.** CRF 18 → CRF 20 keeps it visually clean, but it is not a
  mezzanine/grade pipeline; a colour-graded path wants intermediate ProRes, not this.

## 4. What is verified, and how

`tests/unit/test_reel_studio_{angles,store,render,api}.py` — 51 tests:

* crop-window maths for landscape/portrait, zoom, bias, edge clamping;
* ffmpeg expression generation, including the comma-quoting that a nested `if()` needs inside a
  filtergraph (this failed the first real encode and is now pinned by a test);
* chunk ordering, idempotency, checksum rejection, gap detection, session and chunk byte budgets;
* a **real encode** — synthetic 1280×720 6 s source → three cuts → probed output asserted at
  **1080×1920, 6.0 s, audio present**, poster written;
* two regression tests for absolute-vs-job-relative paths: ffmpeg runs with `cwd=<job dir>`, so a
  relative source *or* output path silently resolves into the wrong directory. Both slipped past
  the unit tests and were caught by the first live run; both are now pinned;
* the full HTTP round trip (create → 3 chunks → finalize → render → download → delete) plus every
  error path (unfinalized capture, unknown angle, unknown ids, late chunk on a finalized capture,
  checksum mismatch, shared-token gating).

Requires an ffmpeg binary. `imageio-ffmpeg` (the `capture` extra) supplies one, so CI exercises the
render path instead of skipping it; `REEL_STUDIO_FFMPEG` overrides with a system build.
