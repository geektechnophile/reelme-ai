/* Phone capture page: camera → chunked parallel upload → finalize.
 *
 * Design notes:
 *  - MediaRecorder chunks are *one continuous* WebM stream split by time, so the server can
 *    byte-concatenate them in sequence order. Uploading each chunk as its own numbered part is
 *    what makes parallel upload + resume safe.
 *  - The subject tap is stored as a normalised (0..1) point on the *source* frame, not on the
 *    CSS box, so the server-side crop maths is independent of the phone's screen size.
 *  - Every chunk is checksummed (SHA-256) so a torn mobile upload is rejected rather than
 *    silently assembled into a corrupt capture.
 */
const CHUNK_MS = 2000;
const UPLOAD_CONCURRENCY = 3;
const UPLOAD_RETRIES = 5;
const STORAGE_KEY = "reelStudio.session";

const el = {
  preview: document.getElementById("preview"),
  dot: document.getElementById("target-dot"),
  start: document.getElementById("start"),
  stop: document.getElementById("stop"),
  resume: document.getElementById("resume"),
  badge: document.getElementById("state-badge"),
  stats: document.getElementById("stats"),
  progress: document.getElementById("progress"),
  trackNote: document.getElementById("track-note"),
  error: document.getElementById("error"),
};

const state = {
  sessionId: null,
  recorder: null,
  stream: null,
  seq: 0,
  startedAt: 0,
  track: [],
  queue: [],
  active: 0,
  uploadedBytes: 0,
  uploadedChunks: 0,
  failed: false,
};

function setBadge(text, kind) {
  el.badge.textContent = text;
  el.badge.className = "badge" + (kind ? " " + kind : "");
}

function showError(message) {
  el.error.textContent = message || "";
}

function setRunning(running) {
  el.start.disabled = running;
  el.stop.disabled = !running;
}

async function sha256Hex(blob) {
  const buffer = await blob.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function openCamera() {
  if (state.stream) return state.stream;
  state.stream = await navigator.mediaDevices.getUserMedia({
    video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 } },
    audio: true,
  });
  el.preview.srcObject = state.stream;
  const track = state.stream.getVideoTracks()[0];
  const settings = track.getSettings ? track.getSettings() : {};
  el.stats.textContent = `camera ${settings.width || "?"}x${settings.height || "?"} · ${track.label || "video"}`;
  return state.stream;
}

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

/* Map a tap on the CSS box to normalised source coordinates (object-fit: cover). */
function tapToSource(event) {
  const rect = el.preview.getBoundingClientRect();
  const videoWidth = el.preview.videoWidth || rect.width;
  const videoHeight = el.preview.videoHeight || rect.height;
  const scale = Math.max(rect.width / videoWidth, rect.height / videoHeight);
  const renderedW = videoWidth * scale;
  const renderedH = videoHeight * scale;
  const offsetX = (rect.width - renderedW) / 2;
  const offsetY = (rect.height - renderedH) / 2;
  const px = (event.clientX - rect.left - offsetX) / renderedW;
  const py = (event.clientY - rect.top - offsetY) / renderedH;
  return { x: Math.min(1, Math.max(0, px)), y: Math.min(1, Math.max(0, py)) };
}

function recordTrackPoint(x, y) {
  if (!state.recorder) return;
  const t = (performance.now() - state.startedAt) / 1000;
  state.track.push({ t: Number(t.toFixed(3)), x: Number(x.toFixed(4)), y: Number(y.toFixed(4)) });
  if (state.track.length > 200) state.track.splice(1, state.track.length - 200);
}

function paintDot(x, y) {
  const rect = el.preview.getBoundingClientRect();
  const videoWidth = el.preview.videoWidth || rect.width;
  const videoHeight = el.preview.videoHeight || rect.height;
  const scale = Math.max(rect.width / videoWidth, rect.height / videoHeight);
  const offsetX = (rect.width - videoWidth * scale) / 2;
  const offsetY = (rect.height - videoHeight * scale) / 2;
  el.dot.style.display = "block";
  el.dot.style.left = `${offsetX + x * videoWidth * scale}px`;
  el.dot.style.top = `${offsetY + y * videoHeight * scale}px`;
  el.trackNote.textContent = `target locked at ${(x * 100).toFixed(0)}% / ${(y * 100).toFixed(0)}%`;
}

el.preview.addEventListener("click", (event) => {
  const point = tapToSource(event);
  paintDot(point.x, point.y);
  recordTrackPoint(point.x, point.y);
  if (!state.recorder) {
    state.track = [{ t: 0, x: point.x, y: point.y }];
  }
});

async function createSession() {
  const response = await fetch("/v1/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ label: new Date().toLocaleString(), track: [] }),
  });
  if (!response.ok) throw new Error(`could not create session (${response.status})`);
  const body = await response.json();
  state.sessionId = body.id;
  state.seq = 0;
  localStorage.setItem(STORAGE_KEY, JSON.stringify({ id: body.id, seq: 0 }));
  return body;
}

function drainQueue() {
  while (state.active < UPLOAD_CONCURRENCY && state.queue.length > 0) {
    const job = state.queue.shift();
    state.active += 1;
    uploadChunk(job.blob, job.seq)
      .catch((error) => {
        state.failed = true;
        showError(`chunk ${job.seq} failed: ${error.message}`);
      })
      .finally(() => {
        state.active -= 1;
        drainQueue();
      });
  }
}

async function uploadChunk(blob, seq) {
  const sha = await sha256Hex(blob);
  let attempt = 0;
  for (;;) {
    try {
      const response = await fetch(`/v1/sessions/${state.sessionId}/chunks/${seq}`, {
        method: "PUT",
        headers: { "Content-Type": "application/octet-stream", "X-Chunk-Sha256": sha },
        body: blob,
      });
      if (!response.ok) {
        const detail = await response.text();
        throw new Error(`${response.status} ${detail.slice(0, 120)}`);
      }
      const ack = await response.json();
      state.uploadedChunks = ack.received_seqs.length;
      state.uploadedBytes = ack.bytes_received;
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ id: state.sessionId, seq: ack.next_expected_seq }));
      el.stats.textContent = `${state.uploadedChunks} chunks · ${(state.uploadedBytes / 1048576).toFixed(1)} MB uploaded`;
      el.progress.value = 0.9;
      return ack;
    } catch (error) {
      attempt += 1;
      if (attempt > UPLOAD_RETRIES) throw error;
      await new Promise((resolve) => setTimeout(resolve, 400 * attempt * attempt));
    }
  }
}

async function start() {
  showError("");
  el.progress.value = 0;
  state.failed = false;
  try {
    const stream = await openCamera();
    if (!state.sessionId) await createSession();
    const mimeType = pickMimeType();
    const options = mimeType ? { mimeType, videoBitsPerSecond: 8_000_000 } : {};
    const recorder = new MediaRecorder(stream, options);
    state.recorder = recorder;
    state.startedAt = performance.now();
    if (state.track.length === 0) state.track.push({ t: 0, x: 0.5, y: 0.5 });
    recorder.ondataavailable = (event) => {
      if (!event.data || event.data.size === 0) return;
      state.queue.push({ blob: event.data, seq: state.seq });
      state.seq += 1;
      drainQueue();
    };
    recorder.start(CHUNK_MS);
    setRunning(true);
    setBadge("recording", "err");
    el.stats.textContent = `recording · ${mimeType || "default codec"} · chunk ${CHUNK_MS / 1000}s`;
    el.resume.hidden = true;
  } catch (error) {
    showError(`${error.name}: ${error.message} — camera needs HTTPS and permission`);
    setBadge("error", "err");
  }
}

async function waitForUploads() {
  const deadline = performance.now() + 60_000;
  while ((state.active > 0 || state.queue.length > 0) && performance.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  if (state.active > 0 || state.queue.length > 0) {
    throw new Error("uploads still pending after 60s — keep the page open and retry");
  }
}

async function stop() {
  if (!state.recorder) return;
  const last = state.track[state.track.length - 1] || { x: 0.5, y: 0.5 };
  recordTrackPoint(last.x, last.y);
  await new Promise((resolve) => {
    state.recorder.addEventListener("stop", resolve, { once: true });
    state.recorder.stop();
  });
  state.recorder = null;
  setBadge("uploading", "warn");
  try {
    await waitForUploads();
    if (state.failed) throw new Error("one or more chunks failed to upload");
    el.progress.value = 0.95;
    const response = await fetch(`/v1/sessions/${state.sessionId}/finalize`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ track: state.track }),
    });
    if (!response.ok) throw new Error((await response.text()).slice(0, 200));
    const session = await response.json();
    setBadge("captured", "ok");
    el.progress.value = 1;
    el.stats.textContent =
      `${session.duration_s}s · ${session.width}x${session.height}` +
      `${session.has_audio ? " · audio" : " · silent"} · ${session.received_seqs.length} chunks`;
    localStorage.removeItem(STORAGE_KEY);
    state.sessionId = null;
    el.resume.hidden = true;
    window.setTimeout(() => { window.location.href = `/?capture=${session.id}`; }, 900);
  } catch (error) {
    showError(error.message);
    setBadge("upload failed", "err");
  } finally {
    setRunning(false);
  }
}

async function resumeLast() {
  const raw = localStorage.getItem(STORAGE_KEY);
  if (!raw) return;
  const saved = JSON.parse(raw);
  const response = await fetch(`/v1/sessions/${saved.id}`);
  if (!response.ok) {
    localStorage.removeItem(STORAGE_KEY);
    el.resume.hidden = true;
    return;
  }
  const session = await response.json();
  state.sessionId = saved.id;
  state.seq = session.next_expected_seq;
  el.stats.textContent = `resumed ${saved.id} · ${session.received_seqs.length} chunks on server`;
  el.resume.hidden = true;
  setBadge("ready to record", "warn");
}

el.start.addEventListener("click", start);
el.stop.addEventListener("click", stop);
el.resume.addEventListener("click", resumeLast);

(async function boot() {
  try {
    await openCamera();
    setBadge("live", "ok");
  } catch (error) {
    setBadge("no camera", "err");
    showError(`${error.name}: ${error.message} — open this page over HTTPS and allow camera access`);
  }
  if (localStorage.getItem(STORAGE_KEY)) el.resume.hidden = false;
})();
