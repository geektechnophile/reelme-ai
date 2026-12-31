/* Studio: choose a capture, cut it into framings, render, download. */
const ui = {
  health: document.getElementById("health"),
  refresh: document.getElementById("refresh"),
  captures: document.getElementById("captures"),
  angles: document.getElementById("angles"),
  sequence: document.getElementById("sequence"),
  selectedNote: document.getElementById("selected-note"),
  trimStart: document.getElementById("trim-start"),
  caption: document.getElementById("caption"),
  render: document.getElementById("render"),
  renderNote: document.getElementById("render-note"),
  renderError: document.getElementById("render-error"),
  reels: document.getElementById("reels"),
};

const store = {
  sessions: [],
  angles: [],
  sequence: [],
  selected: null,
  polling: new Set(),
};

const DEFAULT_SEQUENCE = [
  { angle: "wide_establish", duration_s: 2.0 },
  { angle: "hero_tight", duration_s: 3.0 },
  { angle: "lead_room", duration_s: 2.0 },
];

function fmtDuration(seconds) {
  if (seconds == null) return "—";
  return `${Number(seconds).toFixed(1)}s`;
}

function el(tag, props = {}, children = []) {
  const node = Object.assign(document.createElement(tag), props);
  for (const child of children) node.append(child);
  return node;
}

async function getJson(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} → ${response.status}`);
  return response.json();
}

async function loadHealth() {
  try {
    const health = await getJson("/healthz");
    ui.health.textContent = health.ffmpeg
      ? `ffmpeg: ${health.ffmpeg_source}`
      : "ffmpeg missing — renders disabled";
    ui.health.className = "badge " + (health.ffmpeg ? "ok" : "err");
  } catch (error) {
    ui.health.textContent = "server unreachable";
    ui.health.className = "badge err";
  }
}

async function loadAngles() {
  store.angles = await getJson("/v1/angles");
  ui.angles.replaceChildren(
    ...store.angles.map((angle) =>
      el("button", {
        className: "chip",
        type: "button",
        title: angle.description,
        textContent: angle.label,
        onclick: () => {
          store.sequence.push({ angle: angle.id, duration_s: 2.5 });
          drawSequence();
        },
      })
    )
  );
}

async function loadSessions() {
  store.sessions = await getJson("/v1/sessions");
  const params = new URLSearchParams(window.location.search);
  const wanted = params.get("capture");
  if (wanted) {
    const match = store.sessions.find((session) => session.id === wanted);
    if (match) store.selected = match.id;
  }
  drawCaptures();
}

function drawCaptures() {
  if (store.sessions.length === 0) {
    ui.captures.replaceChildren(
      el("p", { className: "muted", textContent: "No captures yet — open /capture on the phone." })
    );
    updateSelectionNote();
    return;
  }
  ui.captures.replaceChildren(
    ...store.sessions.map((session) => {
      const title = session.label || session.id;
      const item = el("div", {
        className: "capture-item" + (store.selected === session.id ? " active" : ""),
        onclick: () => {
          if (!session.finalized) return;
          store.selected = session.id;
          drawCaptures();
        },
      }, [
        el("div", { className: "meta" }, [
          el("div", { className: "title", textContent: title }),
          el("div", {
            className: "mono muted",
            textContent:
              `${session.finalized ? fmtDuration(session.duration_s) : "uploading…"} · ` +
              `${session.width || "?"}×${session.height || "?"} · ` +
              `${session.received_seqs.length} chunks · ${(session.bytes_received / 1048576).toFixed(1)} MB`,
          }),
        ]),
        el("span", {
          className: "badge " + (session.finalized ? "ok" : "warn"),
          textContent: session.finalized ? "ready" : "live",
        }),
      ]);
      return item;
    })
  );
  updateSelectionNote();
}

function selectedSession() {
  return store.sessions.find((session) => session.id === store.selected) || null;
}

function updateSelectionNote() {
  const session = selectedSession();
  if (!session) {
    ui.selectedNote.textContent = "Select a finalized capture above.";
    ui.render.disabled = true;
    return;
  }
  ui.selectedNote.textContent =
    `Editing ${session.label || session.id} · source ${fmtDuration(session.duration_s)} · ` +
    `${session.track.length} subject point${session.track.length === 1 ? "" : "s"} recorded`;
  ui.render.disabled = store.sequence.length === 0;
}

function drawSequence() {
  if (store.sequence.length === 0) {
    ui.sequence.replaceChildren(
      el("p", { className: "hint", textContent: "No angles yet — click a chip above." })
    );
    updateSelectionNote();
    return;
  }
  ui.sequence.replaceChildren(
    ...store.sequence.map((segment, index) => {
      const angle = store.angles.find((candidate) => candidate.id === segment.angle);
      const durationInput = el("input", {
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
      return el("div", { className: "seq-row" }, [
        el("div", {}, [
          el("div", { textContent: `${index + 1}. ${angle ? angle.label : segment.angle}` }),
          el("div", {
            className: "hint",
            textContent: angle ? angle.description : "unknown angle",
          }),
        ]),
        durationInput,
        el("button", {
          className: "small ghost",
          type: "button",
          textContent: "✕",
          onclick: () => {
            store.sequence.splice(index, 1);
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
  const total = store.sequence.reduce((sum, segment) => sum + segment.duration_s, 0);
  const start = Number(ui.trimStart.value) || 0;
  ui.renderNote.textContent =
    store.sequence.length === 0
      ? ""
      : `${store.sequence.length} cuts · ${total.toFixed(1)}s from ${start.toFixed(1)}s`;
}

async function renderReel() {
  const session = selectedSession();
  if (!session) return;
  ui.renderError.textContent = "";
  ui.render.disabled = true;
  ui.renderNote.textContent = "rendering…";
  let cursor = Number(ui.trimStart.value) || 0;
  const segments = store.sequence.map((segment) => {
    const entry = { angle: segment.angle, start_s: cursor, duration_s: segment.duration_s };
    cursor += segment.duration_s;
    return entry;
  });
  try {
    const response = await fetch("/v1/reels", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: session.id,
        segments,
        caption: ui.caption.value.trim() || null,
      }),
    });
    if (!response.ok) throw new Error((await response.text()).slice(0, 240));
    const job = await response.json();
    pollReel(job.id);
  } catch (error) {
    ui.renderError.textContent = error.message;
    ui.render.disabled = false;
    ui.renderNote.textContent = "";
  }
}

async function pollReel(reelId) {
  if (store.polling.has(reelId)) return;
  store.polling.add(reelId);
  for (;;) {
    let reel;
    try {
      reel = await getJson(`/v1/reels/${reelId}`);
    } catch (error) {
      store.polling.delete(reelId);
      return;
    }
    if (reel.status === "ready" || reel.status === "failed") {
      store.polling.delete(reelId);
      ui.render.disabled = false;
      ui.renderNote.textContent = "";
      if (reel.status === "failed") ui.renderError.textContent = reel.error || "render failed";
      await loadReels();
      return;
    }
    ui.renderNote.textContent = `rendering… ${Math.round(reel.progress * 100)}%`;
    await new Promise((resolve) => setTimeout(resolve, 1200));
  }
}

async function loadReels() {
  const reels = await getJson("/v1/reels");
  if (reels.length === 0) {
    ui.reels.replaceChildren(el("p", { className: "muted", textContent: "no reels yet" }));
    return;
  }
  ui.reels.replaceChildren(
    ...reels.map((reel) => {
      const card = el("div", { className: "reel-card" });
      if (reel.status === "ready" && reel.video_url) {
        const video = el("video", {
          controls: true,
          playsInline: true,
          preload: "metadata",
        });
        if (reel.poster_url) video.poster = reel.poster_url;
        video.src = reel.video_url;
        card.append(video);
      } else {
        card.append(
          el("div", { style: "padding:22px; text-align:center;" }, [
            el("span", {
              className: "badge " + (reel.status === "failed" ? "err" : "warn"),
              textContent: reel.status,
            }),
            el("p", { className: "hint", textContent: reel.error || "rendering…" }),
          ])
        );
      }
      const download = el("a", {
        href: reel.video_url || "#",
        download: `${reel.id}.mp4`,
        textContent: "⬇ Download MP4",
      });
      card.append(
        el("div", { className: "body" }, [
          el("div", {
            className: "mono muted",
            textContent:
              `${reel.id} · ${reel.segment_count} cuts · ${fmtDuration(reel.duration_s)} · ` +
              `${new Date(reel.created_at).toLocaleString()}`,
          }),
          reel.caption ? el("div", { textContent: reel.caption }) : el("div", { className: "hint", textContent: "no caption" }),
          el("div", { className: "row" }, [
            download,
            el("span", { className: "spacer" }),
            el("button", {
              className: "small ghost",
              type: "button",
              textContent: "Delete",
              onclick: async () => {
                await fetch(`/v1/reels/${reel.id}`, { method: "DELETE" });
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

async function refreshAll() {
  await loadHealth();
  try {
    await Promise.all([loadAngles(), loadSessions(), loadReels()]);
  } catch (error) {
    ui.captures.replaceChildren(el("p", { className: "error", textContent: error.message }));
  }
}

ui.render.addEventListener("click", renderReel);
ui.trimStart.addEventListener("input", drawRenderNote);
ui.refresh.addEventListener("click", refreshAll);

(async function boot() {
  store.sequence = DEFAULT_SEQUENCE.map((segment) => ({ ...segment }));
  await refreshAll();
  drawSequence();
})();
