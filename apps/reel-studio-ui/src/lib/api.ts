/** Typed client for the reel-studio HTTP API (same origin as the page). */

export interface TrackPoint {
  t: number;
  x: number;
  y: number;
}

export interface CaptureSession {
  id: string;
  created_at: string;
  label: string | null;
  finalized: boolean;
  received_seqs: number[];
  next_expected_seq: number;
  bytes_received: number;
  duration_s: number | null;
  width: number | null;
  height: number | null;
  has_audio: boolean | null;
  track: TrackPoint[];
}

export interface AngleInfo {
  id: string;
  label: string;
  description: string;
}

export interface Reel {
  id: string;
  session_id: string;
  status: string;
  progress: number;
  error: string | null;
  caption: string | null;
  segment_count: number;
  created_at: string;
  duration_s: number | null;
  video_url: string | null;
  poster_url: string | null;
}

export interface Health {
  status: string;
  ffmpeg: boolean;
  ffmpeg_source: string | null;
  data_dir: string;
  sessions: number;
  reels: number;
}

export interface ChunkAck {
  session_id: string;
  seq: number;
  received_seqs: number[];
  next_expected_seq: number;
  bytes_received: number;
}

export interface SegmentInput {
  angle: string;
  start_s: number;
  duration_s: number;
}

const TOKEN_KEY = "reelStudio.token";

export function authHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const token = localStorage.getItem(TOKEN_KEY);
  return token ? { ...extra, "X-Reel-Token": token } : extra;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    const detail = (await response.text()).slice(0, 240);
    throw new Error(`${init?.method ?? "GET"} ${url} → ${response.status}: ${detail}`);
  }
  return (await response.json()) as T;
}

export const api = {
  health: () => request<Health>("/healthz"),
  angles: () => request<AngleInfo[]>("/v1/angles"),
  sessions: () => request<CaptureSession[]>("/v1/sessions"),
  session: (id: string) => request<CaptureSession>(`/v1/sessions/${id}`),
  reels: () => request<Reel[]>("/v1/reels"),
  reel: (id: string) => request<Reel>(`/v1/reels/${id}`),

  createSession: (label: string | null) =>
    request<CaptureSession>("/v1/sessions", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ label, track: [] }),
    }),

  finalizeSession: (id: string, track: TrackPoint[]) =>
    request<CaptureSession>(`/v1/sessions/${id}/finalize`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ track }),
    }),

  uploadChunk: (id: string, seq: number, blob: Blob, sha256: string) =>
    request<ChunkAck>(`/v1/sessions/${id}/chunks/${seq}`, {
      method: "PUT",
      headers: authHeaders({
        "Content-Type": "application/octet-stream",
        "X-Chunk-Sha256": sha256,
      }),
      body: blob,
    }),

  createReel: (sessionId: string, segments: SegmentInput[], caption: string | null) =>
    request<Reel>("/v1/reels", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ session_id: sessionId, segments, caption }),
    }),

  deleteReel: (id: string) =>
    request<{ deleted: string }>(`/v1/reels/${id}`, {
      method: "DELETE",
      headers: authHeaders(),
    }),

  deleteSession: (id: string) =>
    request<{ deleted: string }>(`/v1/sessions/${id}`, {
      method: "DELETE",
      headers: authHeaders(),
    }),

  /** Relay the newest preview frame so another device can watch the take live. */
  putFrame: (id: string, frame: Blob) =>
    request<{ session_id: string; bytes: number }>(`/v1/sessions/${id}/frame`, {
      method: "PUT",
      headers: authHeaders({ "Content-Type": "image/jpeg" }),
      body: frame,
    }),

  frameUrl: (id: string) => `/v1/sessions/${id}/frame`,
  sourceUrl: (id: string) => `/v1/sessions/${id}/source`,
};

/** SHA-256 of a chunk, hex — the server rejects a torn upload on mismatch. */
export async function sha256Hex(blob: Blob): Promise<string> {
  const buffer = await blob.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  return Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}
