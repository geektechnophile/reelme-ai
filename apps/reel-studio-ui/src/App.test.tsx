import { act, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";

const SESSION = {
  id: "cap_test",
  created_at: "2026-12-31T00:00:00+00:00",
  label: "test take",
  finalized: true,
  received_seqs: [0, 1],
  next_expected_seq: 2,
  bytes_received: 2048,
  duration_s: 8.0,
  width: 1280,
  height: 720,
  has_audio: true,
  track: [{ t: 0, x: 0.4, y: 0.5 }],
};

const REEL = {
  id: "reel_test",
  session_id: "cap_test",
  status: "ready",
  progress: 1,
  error: null,
  caption: "first light",
  segment_count: 3,
  created_at: "2026-12-31T00:10:00+00:00",
  duration_s: 7,
  video_url: "/v1/reels/reel_test/video",
  poster_url: "/v1/reels/reel_test/poster",
};

function jsonResponse(body: unknown) {
  return Promise.resolve(
    new Response(JSON.stringify(body), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    })
  );
}

beforeEach(() => {
  vi.stubGlobal("fetch", (input: RequestInfo | URL) => {
    const url = typeof input === "string" ? input : input.toString();
    if (url.endsWith("/healthz")) {
      return jsonResponse({ status: "ok", ffmpeg: true, ffmpeg_source: "imageio-ffmpeg" });
    }
    if (url.endsWith("/v1/angles")) {
      return jsonResponse([
        { id: "hero_tight", label: "Hero tight", description: "chest-up" },
        { id: "wide_establish", label: "Wide establish", description: "fullest framing" },
      ]);
    }
    if (url.endsWith("/v1/sessions")) return jsonResponse([SESSION]);
    if (url.endsWith("/v1/reels")) return jsonResponse([REEL]);
    return jsonResponse({});
  });
  window.history.replaceState(null, "", "/");
  Object.defineProperty(window.navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia: vi.fn().mockRejectedValue(new Error("no camera in jsdom")) },
  });
});

describe("App", () => {
  it("renders both tabs and reports the ffmpeg backend", async () => {
    render(<App />);
    expect(screen.getByRole("tab", { name: "Live" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Studio" })).toBeTruthy();
    await waitFor(() => expect(screen.getByText(/ffmpeg: imageio-ffmpeg/)).toBeTruthy());
  });

  it("opens on Studio and lists the raw take plus the rendered reel", async () => {
    render(<App />);
    await waitFor(() => expect(screen.getByText("Raw captures")).toBeTruthy());
    expect(screen.getByText("test take")).toBeTruthy();
    expect(screen.getByText(/cap_test.*chunks|1280×720/)).toBeTruthy();
    expect(await screen.findByText("first light")).toBeTruthy();
    expect(screen.getByRole("link", { name: /Download MP4/ })).toBeTruthy();
  });

  it("switches to the Live tab, showing the preview and subject marking panel", async () => {
    render(<App />);
    await act(async () => {
      screen.getByRole("tab", { name: "Live" }).dispatchEvent(
        new MouseEvent("click", { bubbles: true })
      );
    });
    expect(screen.getByTestId("preview")).toBeTruthy();
    expect(screen.getByText("Subject marking")).toBeTruthy();
    expect(screen.getByText(/No mark yet/)).toBeTruthy();
    expect(screen.getByRole("button", { name: /Start capture/ })).toBeTruthy();
  });

  it("renders the live viewer in watch mode", async () => {
    window.history.replaceState(null, "", "/?watch=cap_test");
    render(<App />);
    expect(screen.getByText(/Live view · cap_test/)).toBeTruthy();
    expect(screen.getByText(/waiting for the first frame/)).toBeTruthy();
  });

  it("opens on Live when the URL is /capture", async () => {
    window.history.replaceState(null, "", "/capture");
    render(<App />);
    expect(screen.getByText("Subject marking")).toBeTruthy();
  });
});
