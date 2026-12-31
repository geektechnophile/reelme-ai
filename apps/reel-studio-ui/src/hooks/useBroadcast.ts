import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";

export interface BroadcastStats {
  frames: number;
  bytes: number;
  error: string | null;
}

const FRAME_INTERVAL_MS = 250;
const MAX_FRAME_HEIGHT = 720;
const JPEG_QUALITY = 0.6;

/**
 * Relay frames from the local preview to the server so other devices on the LAN can watch.
 *
 * This is a preview relay, not the recording: the authoritative take is the MediaRecorder chunk
 * stream. Frames are downscaled to 720p JPEG because they only need to be watchable at ~4 fps, and
 * one in-flight upload at a time — a slow link drops frames rather than queueing them.
 */
export function useBroadcast(
  videoRef: React.RefObject<HTMLVideoElement>,
  sessionId: string | null,
  enabled: boolean
) {
  const [stats, setStats] = useState<BroadcastStats>({ frames: 0, bytes: 0, error: null });
  const busyRef = useRef(false);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const sendFrame = useCallback(async () => {
    const video = videoRef.current;
    const session = sessionId;
    if (!video || !session || busyRef.current) return;
    if (!video.videoWidth || video.readyState < 2) return;
    if (typeof document === "undefined") return;

    const canvas = (canvasRef.current ??= document.createElement("canvas"));
    const scale = Math.min(1, MAX_FRAME_HEIGHT / video.videoHeight);
    canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
    canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, "image/jpeg", JPEG_QUALITY)
    );
    if (!blob) return;
    busyRef.current = true;
    try {
      await api.putFrame(session, blob);
      setStats((previous) => ({
        frames: previous.frames + 1,
        bytes: previous.bytes + blob.size,
        error: null,
      }));
    } catch (error) {
      setStats((previous) => ({
        ...previous,
        error: error instanceof Error ? error.message : String(error),
      }));
    } finally {
      busyRef.current = false;
    }
  }, [sessionId, videoRef]);

  useEffect(() => {
    if (!enabled || !sessionId) return;
    const timer = setInterval(() => {
      void sendFrame();
    }, FRAME_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [enabled, sendFrame, sessionId]);

  return { stats };
}
