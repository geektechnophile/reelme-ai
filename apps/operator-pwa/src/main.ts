/**
 * Interactive browser entrypoint binding Operator Cockpit DOM controls to CockpitController
 * and relative /v1/* gateway endpoints (zero localhost hardcoding).
 */
import { CockpitController, createApiEndpointMap } from "./index.js";
import {
  createBrowserPeer,
  WebRtcPeerSession,
  WebSocketSignalingChannel,
} from "./video/peerSession.js";

const endpoints = createApiEndpointMap();
const cockpit = new CockpitController({
  initialHud: {
    batteryPct: 100,
    energyRemainingWh: 74.0,
    cellDeltaV: 0.01,
    aglM: 0,
    amslM: 160,
    vioConfidence: 0.9,
    windMps: 0,
    rcRssiPct: 100,
    beaconRssiDbm: -58,
    distanceHomeM: 0,
    remoteIdStatus: "OK",
    activeMode: "IDLE",
    policyHash: "sha256:pending",
  },
  voiceCfg: {
    wakeWord: "hey reelme",
    webSpeechAvailable: "SpeechRecognition" in window || "webkitSpeechRecognition" in window,
    isIosSafari: /iP(hone|ad|od)/.test(navigator.userAgent),
    offlineMode: !navigator.onLine,
  },
});

const statusEl = document.getElementById("preflight-status");
const badgesEl = document.getElementById("hud-badges");
const armBtn = document.getElementById("btn-arm") as HTMLButtonElement | null;
const promptInput = document.getElementById("prompt-input") as HTMLInputElement | null;
const videoStage = document.getElementById("video-stage");

const SHAPE_GLYPHS: Record<"check_circle" | "warn_triangle" | "stop_octagon", string> = {
  check_circle: "●",
  warn_triangle: "▲",
  stop_octagon: "■",
};

function renderBadges(): void {
  if (!badgesEl) return;
  const snap = cockpit.getSnapshot();
  badgesEl.innerHTML = "";
  for (const b of snap.badges) {
    const span = document.createElement("span");
    span.className = "badge";
    span.textContent = `${SHAPE_GLYPHS[b.iconShape]} ${b.label}: ${b.value}`;
    badgesEl.appendChild(span);
  }
}

async function postJson(url: string, body: unknown): Promise<Record<string, unknown> | null> {
  const token = window.sessionStorage.getItem("reelme_jwt") ?? "";
  try {
    const resp = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify(body),
    });
    return (await resp.json()) as Record<string, unknown>;
  } catch (err) {
    if (statusEl) {
      statusEl.textContent = `Gateway unreachable (${String(err)}). Running offline shell.`;
    }
    return null;
  }
}

document.getElementById("btn-send-prompt")?.addEventListener("click", async () => {
  const prompt = promptInput?.value.trim() ?? "";
  if (!prompt || !endpoints["agentPrompt"]) return;
  const res = await postJson(endpoints["agentPrompt"], { prompt });
  if (statusEl && res) {
    statusEl.textContent = `${String(res["status"] ?? "SENT")}: ${String(res["operator_message"] ?? "")}`;
  }
});

document.getElementById("btn-hold-land-rth")?.addEventListener("click", async () => {
  if (!endpoints["planControl"]) return;
  const res = await postJson(endpoints["planControl"], { action: "abort_salvage" });
  if (statusEl && res) {
    statusEl.textContent = `1-TAP RTH: ${String(res["active_mode"] ?? res["status"] ?? "REQUESTED")}`;
  }
});

document.getElementById("btn-pause")?.addEventListener("click", async () => {
  if (!endpoints["planControl"]) return;
  await postJson(endpoints["planControl"], { action: "pause" });
});

document.getElementById("btn-abort-salvage")?.addEventListener("click", async () => {
  if (!endpoints["planControl"]) return;
  await postJson(endpoints["planControl"], { action: "abort_salvage" });
});

document.getElementById("btn-arm")?.addEventListener("click", async () => {
  if (!endpoints["arm"]) return;
  const res = await postJson(endpoints["arm"], {});
  if (statusEl && res) {
    statusEl.textContent = res["armed"] ? "ARMED (Server-verified)" : String(res["detail"] ?? "ARM BLOCKED");
  }
});

const estopBtn = document.getElementById("btn-estop");
estopBtn?.addEventListener("pointerdown", () => {
  cockpit.beginEstop(Date.now());
  if (statusEl) statusEl.textContent = "E-STOP hold started (keep holding 2s)…";
});
estopBtn?.addEventListener("pointerup", () => {
  const confirmed = cockpit.confirmEstop(Date.now(), true);
  if (statusEl) statusEl.textContent = confirmed ? "E-STOP CONFIRMED — MOTOR CUT" : "E-STOP cancelled (<2s hold)";
});
window.addEventListener("blur", () => {
  cockpit.onOsInterruption("blur");
});

document.getElementById("btn-publish")?.addEventListener("click", () => {
  const blurOk = (document.getElementById("chk-blur") as HTMLInputElement | null)?.checked ?? false;
  const confirmOk = (document.getElementById("chk-confirm") as HTMLInputElement | null)?.checked ?? false;
  const result = cockpit.editAndPublishDraft(
    {
      reelId: "reel_preview_01",
      presetId: "horizon_flip",
      lutName: "natural_bt709",
      hookTitle: "Captured on drone-reel-me",
      trimStartS: 0,
      trimEndS: 15,
      coverFrameIndex: 0,
      bystanderBlurApproved: blurOk,
      explicitPublishConfirmed: confirmOk,
    },
    {},
    "instagram_reels",
    "native_share_sheet",
  );
  if (statusEl) {
    statusEl.textContent = `Publish dispatched=${String(result.dispatched)} — ${result.reason}`;
  }
});

if (armBtn && !window.sessionStorage.getItem("reelme_jwt")) {
  armBtn.disabled = true;
}

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("./dist/sw.js").catch(() => {
    // Offline SW registration requires HTTPS or localhost
  });
}

/**
 * Attach the live preview. Previously this branch only wrote a placeholder string, so the
 * cockpit claimed "WebRTC Preview Ready" without ever opening a peer connection. With a
 * session JWT we now negotiate a real recvonly video track; without one we say so honestly.
 */
async function attachPreview(video: HTMLVideoElement, stage: HTMLElement): Promise<void> {
  const token = window.sessionStorage.getItem("reelme_jwt");
  if (!token) {
    stage.textContent = "Preview idle — sign in to negotiate a WebRTC session";
    return;
  }
  const signalingUrl = endpoints["signalingUrl"] ?? "/v1/ws/signaling";
  const iceServers: RTCIceServer[] = [{ urls: endpoints["stunUrl"] ?? "stun:stun.l.google.com:19302" }];
  const turnUrl = endpoints["turnUrl"];
  if (turnUrl) {
    iceServers.push({
      urls: turnUrl,
      username: endpoints["turnUser"] ?? "",
      credential: endpoints["turnCredential"] ?? "",
    });
  }
  const session = new WebRtcPeerSession({
    channel: new WebSocketSignalingChannel(signalingUrl, token),
    createPeer: () => createBrowserPeer(iceServers),
    onState: (state) => {
      stage.dataset["peerState"] = state;
      if (state === "failed") stage.textContent = "Preview lost — press Reconnect";
    },
    onRemoteStream: (stream) => {
      video.srcObject = stream;
      void video.play().catch(() => {
        // Autoplay can be blocked; the operator gesture handler resumes it.
      });
      stage.textContent = "";
    },
  });
  stage.dataset["peerState"] = "negotiating";
  await session.start();
}

if (videoStage) {
  const stage = videoStage as HTMLElement;
  const videoEl = document.getElementById("video-stream") as HTMLVideoElement | null;
  if (videoEl) {
    void attachPreview(videoEl, stage).catch(() => {
      stage.textContent = "Preview unavailable — check signalling connectivity";
    });
  } else {
    stage.textContent = "Preview element missing from the cockpit shell";
  }
}
renderBadges();
