/* Reel Studio — one page, two tabs.
 *
 *   Live   : phone/laptop camera, tap-to-mark the subject, chunked parallel upload
 *   Studio : raw captures (play / download / delete) → cut a vertical reel → download
 *
 * Marking model: a mark is a normalised (0..1) point on the *source frame*, never on the CSS box,
 * so the server-side crop maths does not depend on the device's screen geometry. Taps are
 * converted through the same object-fit: cover mapping used to paint the overlay.
 */
const CHUNK_MS = 2000;
const UPLOAD_CONCURRENCY = 3;
const UPLOAD_RETRIES = 5;
const STORAGE_KEY = "reelStudio.session";
const MAX_MARKS = 200;

const $ = (id) => document.getElementById(id);

const el = {
  tabButtons: Array.from(document.querySelectorAll(".tab")),
  panels: { live: $("tab-live"), studio: $("tab-studio") },
  health: $("health"),
  refresh: $("refresh"),

  /* live */
  preview: $("preview"),
  canvas: $("marks"),
  recBadge: $("rec-badge"),
  start: $("start"),
  stop: $("stop"),
  clearMarks: $("clear-marks"),
  liveError: $("live-error"),
  markCurrent: $("mark-current"),
  markList: $("mark-list"),
  statCamera: $("stat-camera"),
  statSession: $("stat-session"),
  statRecording: $("stat-recording"),
  statChunks: $("stat-chunks"),
  statBytes: $("stat-bytes"),
  statPending: $("stat-pending"),
  statCodec: $("stat-codec"),

  /* studio */
  rawList: $("raw-list"),
  angles: $("angles"),
  sequence: $("sequence"),
  selectedNote: $("selected-note"),
  trimStart: $("trim-start"),
  caption: $("caption"),
  render: $("render"),
  renderProgress: $("render-progress"),
  renderNote: $("render-note"),
  renderError: $("render-error"),
  reels: $("reels"),
};

const live = {
  stream: null,
  recorder: null,
  sessionId: null,
  seq: 0,
  startedAt: 0,
  marks: [],
  queue: [],
  active: 0,
  uploadedChunks: 0,
  uploadedBytes: 0,
  failed: false,
  mimeType: "",
};

const studio = {
  sessions: [],
  angles: [],
  sequence: [
    { angle: "wide_establish", duration_s: 2.0 },
    { angle: "hero_tight", duration_s: 3.0 },
    { angle: "lead_room", duration_s: 2.0 },
  ],
  selected: null,
  polling: new Set(),
};

/* ───────────────────────────────── helpers ───────────────────────────────── */

function setHealth(text, kind) {
  el.health.textContent = text;
  el.health.className = "badge" + (kind ? " " + kind : "");
}

function node(tag, props = {}, children = []) {
  const created = Object.assign(document.createElement(tag), props);
  for (const child of children) created.append(child);
  return created;
}

function fmtBytes(bytes) {
  if (!bytes) return "0 MB";
  if (bytes < 1048576) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1048576).toFixed(1)} MB`;
}

function fmtSeconds(value) {
  if (value == null) return "—";
  return `${Number(value).toFixed(1)}s`;
}

async function getJson(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} → ${response.status}`);
  return response.json();
}

function authHeaders(extra = {}) {
  const token = localStorage.getItem("reelStudio.token");
  return token ? { ...extra, "X-Reel-Token": token } : extra;
}

/* ────────────────────────────────── tabs ────────────────────────────────── */

function showTab(name, { updateHash = true } = {}) {
  const tab = name === "live" ? "live" : "studio";
  for (const [key, panel] of Object.entries(el.panels)) panel.hidden = key !== tab;
  for (const button of el.tabButtons) {
    button.classList.toggle("on", button.dataset.tab === tab);
    button.setAttribute("aria-selected", String(button.dataset.tab === tab));
  }
  if (tab === "live") {
    ensureCamera().catch(() => {});
  } else {
    refreshStudio().catch((error) => {
      el.rawList.replaceChildren(node("p", { className: "error", textContent: error.message }));
    });
  }
  if (updateHash) history.replaceState(null, "", `#${tab}`);
}

for (const button of el.tabButtons) {
  button.addEventListener("click", () => showTab(button.dataset.tab));
}

/* ─────────────────────────── live · camera & marks ──────────────────────── */

async function ensureCamera() {
  if (live.stream) return live.stream;
  live.stream = await navigator.mediaDevices.getUserMedia({
    video: {
      facingMode: { ideal: "environment" },
      width: { ideal: 1920 },
      height: { ideal: 1080 },
    },
    audio: true,
  });
  el.preview.srcObject = live.stream;
  const track = live.stream.getVideoTracks()[0];
  const settings = track.getSettings ? track.getSettings() : {};
  el.statCamera.textContent = `${settings.width || "?"}×${settings.height || "?"} · ${track.label || "video"}`;
  el.preview.addEventListener("loadedmetadata", drawMarks);
  return live.stream;
}

/** object-fit: cover mapping between the CSS box and the source frame. */
function coverGeometry() {
  const rect = el.preview.getBoundingClientRect();
  const sourceW = el.preview.videoWidth || rect.width || 1;
  const sourceH = el.preview.videoHeight || rect.height || 1;
  const scale = Math.max(rect.width / sourceW, rect.height / sourceH);
  return {
    rect,
    sourceW,
    sourceH,
    scale,
    renderW: sourceW * scale,
    renderH: sourceH * scale,
    offsetX: (rect.width - sourceW * scale) / 2,
    offsetY: (rect.height - sourceH * scale) / 2,
  };
}

function tapToSource(event) {
  const geo = coverGeometry();
  const x = (event.clientX - geo.rect.left - geo.offsetX) / geo.renderW;
  const y = (event.clientY - geo.rect.top - geo.offsetY) / geo.renderH;
  return { x: Math.min(1, Math.max(0, x)), y: Math.min(1, Math.max(0, y)) };
}

function markTime() {
  return live.recorder ? (performance.now() - live.startedAt) / 1000 : 0;
}

function addMark(point, { silent = false } = {}) {
  const mark = {
    n: live.marks.length + 1,
    t: Number(markTime().toFixed(3)),
    x: Number(point.x.toFixed(4)),
    y: Number(point.y.toFixed(4)),
  };
  live.marks.push(mark);
  if (live.marks.length > MAX_MARKS) live.marks.shift();
  el.markCurrent.classList.remove("muted");
  el.markCurrent.replaceChildren(
    node("strong", { textContent: `#${mark.n}` }),
    node("span", {
      className: "mono",
      textContent: `  ${(mark.x * 100).toFixed(1)}% / ${(mark.y * 100).toFixed(1)}%  ·  t=${mark.t.toFixed(1)}s`,
    })
  );
  if (!silent) renderMarkList();
  drawMarks();
  return mark;
}

function renderMarkList() {
  if (live.marks.length === 0) {
    el.markList.replaceChildren();
    return;
  }
  el.markList.replaceChildren(
    ...live.marks.slice(-40).reverse().map((mark) =>
      node("li", {}, [
        node("span", { className: "mark-index", textContent: `#${mark.n}` }),
        node("span", {
          className: "mono",
          textContent: `t=${mark.t.toFixed(1)}s · ${(mark.x * 100).toFixed(0)}% / ${(mark.y * 100).toFixed(0)}%`,
        }),
      ])
    )
  );
}

function drawMarks() {
  const canvas = el.canvas;
  const geo = coverGeometry();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(geo.rect.width * dpr);
  canvas.height = Math.round(geo.rect.height * dpr);
  canvas.style.width = `${geo.rect.width}px`;
  canvas.style.height = `${geo.rect.height}px`;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, geo.rect.width, geo.rect.height);
  if (live.marks.length === 0) return;

  const toPx = (mark) => ({
    x: geo.offsetX + mark.x * geo.renderW,
    y: geo.offsetY + mark.y * geo.renderH,
  });

  /* trail between consecutive marks */
  if (live.marks.length > 1) {
    ctx.strokeStyle = "rgba(56, 189, 248, 0.45)";
    ctx.lineWidth = 2;
    ctx.setLineDash([6, 6]);
    ctx.beginPath();
    live.marks.forEach((mark, index) => {
      const point = toPx(mark);
      if (index === 0) ctx.moveTo(point.x, point.y);
      else ctx.lineTo(point.x, point.y);
    });
    ctx.stroke();
    ctx.setLineDash([]);
  }

  live.marks.forEach((mark, index) => {
    const point = toPx(mark);
    const current = index === live.marks.length - 1;
    const radius = current ? 30 : 12;
    ctx.beginPath();
    ctx.arc(point.x, point.y, radius, 0, Math.PI * 2);
    ctx.strokeStyle = current ? "#38bdf8" : "rgba(56, 189, 248, 0.35)";
    ctx.lineWidth = current ? 2.5 : 1.5;
    ctx.stroke();
    if (current) {
      ctx.beginPath();
      ctx.moveTo(point.x - 42, point.y);
      ctx.lineTo(point.x - 12, point.y);
      ctx.moveTo(point.x + 12, point.y);
      ctx.lineTo(point.x + 42, point.y);
      ctx.moveTo(point.x, point.y - 42);
      ctx.lineTo(point.x, point.y - 12);
      ctx.moveTo(point.x, point.y + 12);
      ctx.lineTo(point.x, point.y + 42);
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.fillStyle = "#38bdf8";
      ctx.font = "600 12px ui-monospace, monospace";
      ctx.fillText(`P1 #${mark.n}`, point.x + 36, point.y - 10);
    }
  });
}

window.addEventListener("resize", () => {
  if (!el.panels.live.hidden) drawMarks();
});

el.preview.addEventListener("click", (event) => {
  addMark(tapToSource(event));
  if (live.recorder) return;
  el.statSession.textContent = live.sessionId || "not started";
});

el.clearMarks.addEventListener("click", () => {
  live.marks = [];
  el.markCurrent.classList.add("muted");
  el.markCurrent.textContent = "No mark yet — tap the subject.";
  renderMarkList();
  drawMarks();
});

/* ──────────────────────────── live · upload pipeline ────────────────────── */

function pickMimeType() {
  const candidates = [
    "video/webm;codecs=vp9,opus",
    "video/webm;codecs=vp8,opus",
    "video/webm",
    "video/mp4",
  ];
  for (const type of candidates) {
    if (window.MediaRecorder && MediaRecorder.isTypeSupported(type)) return type;
  }
  return "";
}

async function sha256Hex(blob) {
  const buffer = await blob.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function refreshUploadStats() {
  el.statChunks.textContent = String(live.uploadedChunks);
  el.statBytes.textContent = fmtBytes(live.uploadedBytes);
  el.statPending.textContent = String(live.queue.length + live.active);
  el.statSession.textContent = live.sessionId || "—";
}

async function createSession() {
  const response = await fetch("/v1/sessions", {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ label: new Date().toLocaleString(), track: [] }),
  });
  if (!response.ok) throw new Error(`could not create session (${response.status})`);
  const body = await response.json();
  live.sessionId = body.id;
  live.seq = 0;
  localStorage.setItem(STORAGE_KEY, JSON.stringify({ id: body.id, seq: 0 }));
  refreshUploadStats();
  return body;
}

function drainQueue() {
  while (live.active < UPLOAD_CONCURRENCY && live.queue.length > 0) {
    const job = live.queue.shift();
    live.active += 1;
    refreshUploadStats();
    uploadChunk(job.blob, job.seq)
      .catch((error) => {
        live.failed = true;
        el.liveError.textContent = `chunk ${job.seq} failed: ${error.message}`;
      })
      .finally(() => {
        live.active -= 1;
        refreshUploadStats();
        drainQueue();
      });
  }
}

async function uploadChunk(blob, seq) {
  const sha = await sha256Hex(blob);
  let attempt = 0;
  for (;;) {
    try {
      const response = await fetch(`/v1/sessions/${live.sessionId}/chunks/${seq}`, {
        method: "PUT",
        headers: authHeaders({
          "Content-Type": "application/octet-stream",
          "X-Chunk-Sha256": sha,
        }),
        body: blob,
      });
      if (!response.ok) throw new Error(`${response.status} ${(await response.text()).slice(0, 120)}`);
      const ack = await response.json();
      live.uploadedChunks = ack.received_seqs.length;
      live.uploadedBytes = ack.bytes_received;
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({ id: live.sessionId, seq: ack.next_expected_seq })
      );
      refreshUploadStats();
      return ack;
    } catch (error) {
      attempt += 1;
      if (attempt > UPLOAD_RETRIES) throw error;
      await new Promise((resolve) => setTimeout(resolve, 400 * attempt * attempt));
    }
  }
}

async function startCapture() {
  el.liveError.textContent = "";
  live.failed = false;
  try {
    const stream = await ensureCamera();
    if (!live.sessionId) await createSession();
    live.mimeType = pickMimeType();
    const options = live.mimeType
      ? { mimeType: live.mimeType, videoBitsPerSecond: 8_000_000 }
      : {};
    const recorder = new MediaRecorder(stream, options);
    live.recorder = recorder;
    live.startedAt = performance.now();
    recorder.ondataavailable = (event) => {
      if (!event.data || event.data.size === 0) return;
      live.queue.push({ blob: event.data, seq: live.seq });
      live.seq += 1;
      drainQueue();
    };
    recorder.start(CHUNK_MS);
    el.start.disabled = true;
    el.stop.disabled = false;
    el.recBadge.hidden = false;
    el.statRecording.textContent = "yes";
    el.statCodec.textContent = live.mimeType || "default";
  } catch (error) {
    el.liveError.textContent = `${error.name}: ${error.message} — the camera needs HTTPS and permission`;
  }
}

async function waitForUploads() {
  const deadline = performance.now() + 60_000;
  while ((live.active > 0 || live.queue.length > 0) && performance.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  if (live.active > 0 || live.queue.length > 0) {
    throw new Error("uploads still pending after 60s — keep this page open and retry");
  }
}

async function stopCapture() {
  if (!live.recorder) return;
  const last = live.marks[live.marks.length - 1];
  if (last) addMark({ x: last.x, y: last.y }, { silent: true }); // hold the final position
  await new Promise((resolve) => {
    live.recorder.addEventListener("stop", resolve, { once: true });
    live.recorder.stop();
  });
  live.recorder = null;
  el.recBadge.hidden = true;
  el.statRecording.textContent = "no";
  try {
    await waitForUploads();
    if (live.failed) throw new Error("one or more chunks failed to upload");
    const response = await fetch(`/v1/sessions/${live.sessionId}/finalize`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        track: live.marks.map((mark) => ({ t: mark.t, x: mark.x, y: mark.y })),
      }),
    });
    if (!response.ok) throw new Error((await response.text()).slice(0, 200));
    const session = await response.json();
    el.statRecording.textContent = "finalized";
    el.statCamera.textContent =
      `${session.duration_s}s · ${session.width}×${session.height}` +
      `${session.has_audio ? " · audio" : " · silent"}`;
    localStorage.removeItem(STORAGE_KEY);
    live.sessionId = null;
    await refreshStudio();
    showTab("studio");
  } catch (error) {
    el.liveError.textContent = error.message;
    el.statRecording.textContent = "upload failed";
  } finally {
    el.start.disabled = false;
    el.stop.disabled = true;
  }
}

el.start.addEventListener("click", startCapture);
el.stop.addEventListener("click", stopCapture);

/* ──────────────────────────── studio · raw captures ─────────────────────── */

async function loadAngles() {
  studio.angles = await getJson("/v1/angles");
  el.angles.replaceChildren(
    ...studio.angles.map((angle) =>
      node("button", {
        className: "chip",
        type: "button",
        title: angle.description,
        textContent: angle.label,
        onclick: () => {
          studio.sequence.push({ angle: angle.id, duration_s: 2.5 });
          drawSequence();
        },
      })
    )
  );
}

async function loadSessions() {
  studio.sessions = await getJson("/v1/sessions");
  if (!studio.selected && studio.sessions.length > 0) {
    const firstReady = studio.sessions.find((session) => session.finalized);
    studio.selected = firstReady ? firstReady.id : null;
  }
  drawRawList();
}

function drawRawList() {
  if (studio.sessions.length === 0) {
    el.rawList.replaceChildren(
      node("p", { className: "muted", textContent: "No captures yet — record one in the Live tab." })
    );
    updateSelectionNote();
    return;
  }
  el.rawList.replaceChildren(
    ...studio.sessions.map((session) => {
      const card = node("div", {
        className: "raw-card" + (studio.selected === session.id ? " active" : ""),
      });
      if (session.finalized) {
        const video = node("video", { controls: true, preload: "metadata", playsInline: true });
        video.src = `/v1/sessions/${session.id}/source`;
        card.append(video);
      } else {
        card.append(
          node("div", { className: "raw-placeholder" }, [
            node("span", { className: "badge warn", textContent: "still uploading" }),
          ])
        );
      }
      const meta = node("div", { className: "mono muted" }, [
        node("div", { textContent: session.label || session.id }),
        node("div", {
          textContent:
            `${fmtSeconds(session.duration_s)} · ${session.width || "?"}×${session.height || "?"} · ` +
            `${session.received_seqs.length} chunks · ${fmtBytes(session.bytes_received)} · ` +
            `${session.track.length} mark${session.track.length === 1 ? "" : "s"}`,
        }),
      ]);
      const useButton = node("button", {
        className: "small",
        type: "button",
        textContent: studio.selected === session.id ? "Selected" : "Use in cutter",
        disabled: !session.finalized,
        onclick: () => {
          studio.selected = session.id;
          drawRawList();
          drawSequence();
        },
      });
      const download = session.finalized
        ? node("a", {
            className: "small",
            href: `/v1/sessions/${session.id}/source`,
            download: `${session.id}.webm`,
            textContent: "⬇ raw",
          })
        : node("span", { className: "hint", textContent: "—" });
      const remove = node("button", {
        className: "small ghost",
        type: "button",
        textContent: "Delete",
        onclick: async () => {
          await fetch(`/v1/sessions/${session.id}`, {
            method: "DELETE",
            headers: authHeaders(),
          });
          if (studio.selected === session.id) studio.selected = null;
          await loadSessions();
        },
      });
      card.append(meta, node("div", { className: "row" }, [useButton, download, remove]));
      return card;
    })
  );
  updateSelectionNote();
}

function selectedSession() {
  return studio.sessions.find((session) => session.id === studio.selected) || null;
}

function updateSelectionNote() {
  const session = selectedSession();
  if (!session) {
    el.selectedNote.textContent = "Select a raw capture above.";
    el.render.disabled = true;
    return;
  }
  el.selectedNote.textContent =
    `Cutting ${session.label || session.id} · source ${fmtSeconds(session.duration_s)} · ` +
    `${session.track.length} subject mark${session.track.length === 1 ? "" : "s"} will drive the crop`;
  el.render.disabled = studio.sequence.length === 0;
}

/* ─────────────────────────── studio · cut & render ──────────────────────── */

function drawSequence() {
  if (studio.sequence.length === 0) {
    el.sequence.replaceChildren(
      node("p", { className: "hint", textContent: "No angles yet — click a chip above." })
    );
    updateSelectionNote();
    return;
  }
  el.sequence.replaceChildren(
    ...studio.sequence.map((segment, index) => {
      const angle = studio.angles.find((candidate) => candidate.id === segment.angle);
      const durationInput = node("input", {
        type: "number",
        min: "0.5",
        max: "30",
        step: "0.5",
        value: String(segment.duration_s),
        oninput: (event) => {
          segment.duration_s = Math.max(0.5, Number(event.target.value) || 0.5);
          drawRenderNote();
        },
      });
      return node("div", { className: "seq-row" }, [
        node("div", {}, [
          node("div", { textContent: `${index + 1}. ${angle ? angle.label : segment.angle}` }),
          node("div", { className: "hint", textContent: angle ? angle.description : "unknown angle" }),
        ]),
        durationInput,
        node("button", {
          className: "small ghost",
          type: "button",
          textContent: "✕",
          onclick: () => {
            studio.sequence.splice(index, 1);
            drawSequence();
          },
        }),
      ]);
    })
  );
  updateSelectionNote();
  drawRenderNote();
}

function drawRenderNote() {
  const total = studio.sequence.reduce((sum, segment) => sum + segment.duration_s, 0);
  const start = Number(el.trimStart.value) || 0;
  el.renderNote.textContent =
    studio.sequence.length === 0
      ? ""
      : `${studio.sequence.length} cuts · ${total.toFixed(1)}s from ${start.toFixed(1)}s`;
}

async function renderReel() {
  const session = selectedSession();
  if (!session) return;
  el.renderError.textContent = "";
  el.render.disabled = true;
  el.renderProgress.hidden = false;
  el.renderProgress.value = 0.05;
  el.renderNote.textContent = "queued…";
  let cursor = Number(el.trimStart.value) || 0;
  const segments = studio.sequence.map((segment) => {
    const entry = { angle: segment.angle, start_s: cursor, duration_s: segment.duration_s };
    cursor += segment.duration_s;
    return entry;
  });
  try {
    const response = await fetch("/v1/reels", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        session_id: session.id,
        segments,
        caption: el.caption.value.trim() || null,
      }),
    });
    if (!response.ok) throw new Error((await response.text()).slice(0, 240));
    const job = await response.json();
    pollReel(job.id);
  } catch (error) {
    el.renderError.textContent = error.message;
    el.render.disabled = false;
    el.renderProgress.hidden = true;
    el.renderNote.textContent = "";
  }
}

async function pollReel(reelId) {
  if (studio.polling.has(reelId)) return;
  studio.polling.add(reelId);
  for (;;) {
    let reel;
    try {
      reel = await getJson(`/v1/reels/${reelId}`);
    } catch (error) {
      studio.polling.delete(reelId);
      return;
    }
    if (reel.status === "ready" || reel.status === "failed") {
      studio.polling.delete(reelId);
      el.render.disabled = false;
      el.renderProgress.hidden = true;
      el.renderNote.textContent = "";
      if (reel.status === "failed") el.renderError.textContent = reel.error || "render failed";
      await loadReels();
      return;
    }
    el.renderProgress.value = Math.max(0.05, reel.progress);
    el.renderNote.textContent = `rendering… ${Math.round(reel.progress * 100)}%`;
    await new Promise((resolve) => setTimeout(resolve, 1200));
  }
}

async function loadReels() {
  const reels = await getJson("/v1/reels");
  if (reels.length === 0) {
    el.reels.replaceChildren(node("p", { className: "muted", textContent: "no reels yet" }));
    return;
  }
  el.reels.replaceChildren(
    ...reels.map((reel) => {
      const card = node("div", { className: "reel-card" });
      if (reel.status === "ready" && reel.video_url) {
        const video = node("video", { controls: true, playsInline: true, preload: "metadata" });
        if (reel.poster_url) video.poster = reel.poster_url;
        video.src = reel.video_url;
        card.append(video);
      } else {
        card.append(
          node("div", { className: "reel-status" }, [
            node("span", {
              className: "badge " + (reel.status === "failed" ? "err" : "warn"),
              textContent: reel.status,
            }),
            node("p", { className: "hint", textContent: reel.error || "rendering…" }),
          ])
        );
      }
      card.append(
        node("div", { className: "body" }, [
          node("div", {
            className: "mono muted",
            textContent:
              `${reel.id} · ${reel.segment_count} cuts · ${fmtSeconds(reel.duration_s)} · ` +
              `${new Date(reel.created_at).toLocaleString()}`,
          }),
          node("div", {
            className: reel.caption ? "" : "hint",
            textContent: reel.caption || "no caption",
          }),
          node("div", { className: "row" }, [
            node("a", {
              href: reel.video_url || "#",
              download: `${reel.id}.mp4`,
              textContent: "⬇ Download MP4",
            }),
            node("span", { className: "spacer" }),
            node("button", {
              className: "small ghost",
              type: "button",
              textContent: "Delete",
              onclick: async () => {
                await fetch(`/v1/reels/${reel.id}`, {
                  method: "DELETE",
                  headers: authHeaders(),
                });
                loadReels();
              },
            }),
          ]),
        ])
      );
      if (reel.status !== "ready" && reel.status !== "failed") pollReel(reel.id);
      return card;
    })
  );
}

async function refreshStudio() {
  await Promise.all([loadAngles(), loadSessions(), loadReels()]);
  drawSequence();
}

async function loadHealth() {
  try {
    const health = await getJson("/healthz");
    setHealth(
      health.ffmpeg ? `ffmpeg: ${health.ffmpeg_source}` : "ffmpeg missing — renders disabled",
      health.ffmpeg ? "ok" : "err"
    );
  } catch (error) {
    setHealth("server unreachable", "err");
  }
}

/* ──────────────────────────────── bootstrap ─────────────────────────────── */

el.render.addEventListener("click", renderReel);
el.trimStart.addEventListener("input", drawRenderNote);
el.refresh.addEventListener("click", () => {
  loadHealth();
  if (el.panels.studio.hidden) {
    ensureCamera().catch(() => {});
  } else {
    refreshStudio().catch(() => {});
  }
});

(async function boot() {
  const hash = (location.hash || "").replace("#", "");
  const isCaptureUrl = location.pathname.startsWith("/capture");
  showTab(hash || (isCaptureUrl ? "live" : "studio"), { updateHash: false });
  await loadHealth();
  renderMarkList();
  refreshUploadStats();
  await refreshStudio().catch(() => {});
})();
