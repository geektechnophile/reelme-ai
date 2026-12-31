import { afterEach, describe, expect, it, vi } from "vitest";
import { api, authHeaders, sha256Hex } from "./api";

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

function captureFetch(status = 200, body: unknown = { ok: true }) {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  vi.stubGlobal("fetch", (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    return Promise.resolve(
      new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      })
    );
  });
  return calls;
}

describe("api client", () => {
  it("relays a preview frame to the frame endpoint as JPEG", async () => {
    const calls = captureFetch(200, { session_id: "cap_x", bytes: 3 });
    const frame = new Blob([new Uint8Array([1, 2, 3])], { type: "image/jpeg" });
    const ack = await api.putFrame("cap_x", frame);
    expect(ack.session_id).toBe("cap_x");
    expect(calls[0]?.url).toBe("/v1/sessions/cap_x/frame");
    expect(calls[0]?.init?.method).toBe("PUT");
    expect((calls[0]?.init?.headers as Record<string, string>)["Content-Type"]).toBe("image/jpeg");
  });

  it("surfaces the server detail on a rejected call", async () => {
    captureFetch(409, { detail: "capture already finalized" });
    await expect(api.putFrame("cap_x", new Blob(["x"]))).rejects.toThrow(/409/);
  });

  it("sends the shared token when one is configured", () => {
    localStorage.setItem("reelStudio.token", "s3cret");
    expect(authHeaders()["X-Reel-Token"]).toBe("s3cret");
    localStorage.clear();
    expect(authHeaders()["X-Reel-Token"]).toBeUndefined();
  });

  it("hashes a chunk to the same hex the server verifies", async () => {
    // sha256("payload") — the value the Python API test uses for a real chunk upload.
    const digest = await sha256Hex(new Blob(["payload"]));
    expect(digest).toBe("239f59ed55e737c77147cf55ad0c1b030b6d7ee748a7426952f9b852d5a935e5");
  });

  it("builds the frame and source URLs for a session", () => {
    expect(api.frameUrl("cap_1")).toBe("/v1/sessions/cap_1/frame");
    expect(api.sourceUrl("cap_1")).toBe("/v1/sessions/cap_1/source");
  });
});
