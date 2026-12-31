import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";

interface Props {
  sessionId: string;
  /** Poll interval for the newest relayed frame. */
  intervalMs?: number;
}

/**
 * Watches a take from another device: polls the newest relayed frame and shows its freshness.
 * A still frame is honest about the relay being a low-rate preview (4 fps), not a video stream.
 */
export function LiveViewer({ sessionId, intervalMs = 300 }: Props) {
  const [src, setSrc] = useState<string | null>(null);
  const [lastFrameAt, setLastFrameAt] = useState<number | null>(null);
  const [ageMs, setAgeMs] = useState<number | null>(null);
  const [failed, setFailed] = useState(0);
  const tick = useRef(0);

  useEffect(() => {
    const timer = setInterval(() => {
      tick.current += 1;
      setSrc(`${api.frameUrl(sessionId)}?t=${Date.now()}-${tick.current}`);
    }, intervalMs);
    return () => clearInterval(timer);
  }, [intervalMs, sessionId]);

  useEffect(() => {
    const timer = setInterval(() => {
      setAgeMs(lastFrameAt === null ? null : Date.now() - lastFrameAt);
    }, 500);
    return () => clearInterval(timer);
  }, [lastFrameAt]);

  const stale = ageMs === null ? true : ageMs > 3000;

  return (
    <div className="viewer">
      <div className="viewer-frame">
        {src ? (
          <img
            src={src}
            alt="live preview"
            data-testid="live-frame"
            onLoad={() => {
              setLastFrameAt(Date.now());
              setFailed(0);
            }}
            onError={() => setFailed((count) => count + 1)}
          />
        ) : (
          <div className="raw-placeholder">
            <span className="hint">waiting for the first frame…</span>
          </div>
        )}
        <div className={`viewer-badge ${stale ? "warn" : "ok"}`}>
          {stale ? "waiting for frames" : "live"}
        </div>
      </div>
      <p className="mono muted">
        {sessionId} · {lastFrameAt ? `frame age ${Math.max(0, Math.round((ageMs ?? 0) / 100)) / 10}s` : "no frame yet"}
        {failed > 0 ? ` · ${failed} missed` : ""}
      </p>
      <p className="hint">
        This view polls the newest frame the phone relays (~4 fps) — the recording itself is the
        full-rate take that appears under Raw captures when the operator stops.
      </p>
    </div>
  );
}
