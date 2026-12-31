import { useCallback, useEffect, useRef, useState } from "react";
import { api, sha256Hex, type TrackPoint } from "../lib/api";
import { clientToSource } from "../lib/geometry";

/** A tap on the subject: normalised source point + when it happened in the take. */
export interface Mark extends TrackPoint {
  n: number;
}

export type CaptureState = "idle" | "live" | "recording" | "uploading" | "finalized" | "error";

export interface CaptureStats {
  state: CaptureState;
  sessionId: string | null;
  chunks: number;
  bytes: number;
  pending: number;
  codec: string;
  camera: string;
}

const CHUNK_MS = 2000;
const CONCURRENCY = 3;
const RETRIES = 5;
const MAX_MARKS = 200;

const INITIAL_STATS: CaptureStats = {
  state: "idle",
  sessionId: null,
  chunks: 0,
  bytes: 0,
  pending: 0,
  codec: "—",
  camera: "idle",
};

function pickMimeType(): string {
  const candidates = [
    "video/webm;codecs=vp9,opus",
    "video/webm;codecs=vp8,opus",
    "video/webm",
    "video/mp4",
  ];
  for (const type of candidates) {
    if (typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported(type)) return type;
  }
  return "";
}

interface Job {
  blob: Blob;
  seq: number;
}

/**
 * Camera + chunked upload state machine.
 *
 * Chunks are uploaded as they are produced (timeslice), at most CONCURRENCY in flight, each with a
 * SHA-256 the server verifies. Nothing is buffered in order to "send later": the pending count is
 * the honest measure of how much of the take is still only in this tab.
 */
export function useCapture(videoRef: React.RefObject<HTMLVideoElement>) {
  const [stats, setStats] = useState<CaptureStats>(INITIAL_STATS);
  const [marks, setMarks] = useState<Mark[]>([]);
  const [error, setError] = useState<string | null>(null);

  const marksRef = useRef<Mark[]>([]);
  const streamRef = useRef<MediaStream | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const sessionRef = useRef<string | null>(null);
  const seqRef = useRef(0);
  const queueRef = useRef<Job[]>([]);
  const activeRef = useRef(0);
  const uploadedRef = useRef({ chunks: 0, bytes: 0 });
  const startedRef = useRef(0);
  const failedRef = useRef(false);

  const sync = useCallback((patch: Partial<CaptureStats> = {}) => {
    setStats((previous) => ({
      ...previous,
      sessionId: sessionRef.current,
      chunks: uploadedRef.current.chunks,
      bytes: uploadedRef.current.bytes,
      pending: queueRef.current.length + activeRef.current,
      ...patch,
    }));
  }, []);

  const ensureCamera = useCallback(async () => {
    if (streamRef.current) return streamRef.current;
    const stream = await navigator.mediaDevices.getUserMedia({
      video: {
        facingMode: { ideal: "environment" },
        width: { ideal: 1920 },
        height: { ideal: 1080 },
      },
      audio: true,
    });
    streamRef.current = stream;
    const video = videoRef.current;
    if (video) video.srcObject = stream;
    const track = stream.getVideoTracks()[0];
    const settings = track?.getSettings?.() ?? {};
    const label = track?.label ?? "video";
    sync({
      state: "live",
      camera: `${settings.width ?? "?"}×${settings.height ?? "?"} · ${label}`,
    });
    return stream;
  }, [sync, videoRef]);

  const markFromEvent = useCallback(
    (event: React.MouseEvent<HTMLVideoElement>) => {
      const video = videoRef.current;
      if (!video) return;
      const rect = video.getBoundingClientRect();
      const point = clientToSource(
        { x: event.clientX, y: event.clientY },
        { x: rect.left, y: rect.top },
        { width: rect.width, height: rect.height },
        { width: video.videoWidth || rect.width, height: video.videoHeight || rect.height }
      );
      const t = recorderRef.current ? (performance.now() - startedRef.current) / 1000 : 0;
      const mark: Mark = {
        n: marksRef.current.length + 1,
        t: Number(t.toFixed(3)),
        x: Number(point.x.toFixed(4)),
        y: Number(point.y.toFixed(4)),
      };
      const next = [...marksRef.current, mark].slice(-MAX_MARKS);
      marksRef.current = next;
      setMarks(next);
    },
    [videoRef]
  );

  const clearMarks = useCallback(() => {
    marksRef.current = [];
    setMarks([]);
  }, []);

  const drain = useCallback(() => {
    while (activeRef.current < CONCURRENCY && queueRef.current.length > 0) {
      const job = queueRef.current.shift();
      if (!job) return;
      activeRef.current += 1;
      sync();
      void (async () => {
        try {
          const sha = await sha256Hex(job.blob);
          let attempt = 0;
          for (;;) {
            try {
              const ack = await api.uploadChunk(
                sessionRef.current ?? "",
                job.seq,
                job.blob,
                sha
              );
              uploadedRef.current = {
                chunks: ack.received_seqs.length,
                bytes: ack.bytes_received,
              };
              return;
            } catch (chunkError) {
              attempt += 1;
              if (attempt > RETRIES) throw chunkError;
              await new Promise((resolve) => setTimeout(resolve, 400 * attempt * attempt));
            }
          }
        } catch (uploadError) {
          failedRef.current = true;
          setError(
            `chunk ${job.seq} failed: ${
              uploadError instanceof Error ? uploadError.message : String(uploadError)
            }`
          );
        } finally {
          activeRef.current -= 1;
          sync();
          drain();
        }
      })();
    }
  }, [sync]);

  const start = useCallback(async () => {
    setError(null);
    failedRef.current = false;
    try {
      const stream = await ensureCamera();
      if (!sessionRef.current) {
        const session = await api.createSession(new Date().toLocaleString());
        sessionRef.current = session.id;
        seqRef.current = 0;
      }
      const codec = pickMimeType();
      const options: MediaRecorderOptions = codec
        ? { mimeType: codec, videoBitsPerSecond: 8_000_000 }
        : {};
      const recorder = new MediaRecorder(stream, options);
      recorderRef.current = recorder;
      startedRef.current = performance.now();
      recorder.ondataavailable = (event) => {
        if (!event.data || event.data.size === 0) return;
        queueRef.current.push({ blob: event.data, seq: seqRef.current });
        seqRef.current += 1;
        drain();
      };
      recorder.start(CHUNK_MS);
      sync({ state: "recording", codec: codec || "default" });
    } catch (startError) {
      const message = startError instanceof Error ? startError.message : String(startError);
      setError(`${message} — the camera needs HTTPS and permission`);
      sync({ state: "error" });
    }
  }, [drain, ensureCamera, sync]);

  const stop = useCallback(async (): Promise<string | null> => {
    const recorder = recorderRef.current;
    if (!recorder) return null;
    const last = marksRef.current[marksRef.current.length - 1];
    if (last) {
      const closing: Mark = { ...last, n: last.n + 1, t: Number(((performance.now() - startedRef.current) / 1000).toFixed(3)) };
      const next = [...marksRef.current, closing].slice(-MAX_MARKS);
      marksRef.current = next;
      setMarks(next);
    }
    await new Promise<void>((resolve) => {
      recorder.addEventListener("stop", () => resolve(), { once: true });
      recorder.stop();
    });
    recorderRef.current = null;
    sync({ state: "uploading" });

    const deadline = performance.now() + 60_000;
    while ((activeRef.current > 0 || queueRef.current.length > 0) && performance.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 200));
    }
    if (activeRef.current > 0 || queueRef.current.length > 0) {
      setError("uploads still pending after 60s — keep this tab open and retry");
      sync({ state: "error" });
      return null;
    }
    if (failedRef.current) {
      setError("one or more chunks failed to upload");
      sync({ state: "error" });
      return null;
    }
    const sessionId = sessionRef.current;
    if (!sessionId) return null;
    try {
      const session = await api.finalizeSession(
        sessionId,
        marksRef.current.map((mark) => ({ t: mark.t, x: mark.x, y: mark.y }))
      );
      sessionRef.current = null;
      sync({
        state: "finalized",
        sessionId: null,
        camera: `${session.duration_s ?? "?"}s · ${session.width ?? "?"}×${session.height ?? "?"}`,
      });
      return session.id;
    } catch (finalizeError) {
      setError(finalizeError instanceof Error ? finalizeError.message : String(finalizeError));
      sync({ state: "error" });
      return null;
    }
  }, [sync]);

  useEffect(() => {
    // Captured once so the cleanup does not read a mutable ref during teardown.
    const stream = streamRef;
    return () => {
      const recorder = recorderRef.current;
      if (recorder && recorder.state === "recording") recorder.stop();
      stream.current?.getTracks().forEach((track) => track.stop());
    };
  }, []);

  return { stats, marks, error, ensureCamera, markFromEvent, clearMarks, start, stop };
}
