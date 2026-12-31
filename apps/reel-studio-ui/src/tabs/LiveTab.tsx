import { useEffect, useRef } from "react";
import { MarkOverlay } from "../components/MarkOverlay";
import { MarkPanel } from "../components/MarkPanel";
import { StatsPanel } from "../components/StatsPanel";
import { useCapture } from "../hooks/useCapture";

interface Props {
  onFinished: () => void;
}

/** Tab 1: live stream from the capture device, with per-person marking details. */
export function LiveTab({ onFinished }: Props) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const { stats, marks, error, ensureCamera, markFromEvent, clearMarks, start, stop } =
    useCapture(videoRef);

  useEffect(() => {
    void ensureCamera().catch(() => {
      /* the camera may be blocked until the user grants permission; surfaced on start */
    });
  }, [ensureCamera]);

  const recording = stats.state === "recording";

  return (
    <div className="live-grid">
      <div className="preview-col">
        <div className="preview-wrap">
          <video
            ref={videoRef}
            className="preview"
            autoPlay
            playsInline
            muted
            onClick={markFromEvent}
            data-testid="preview"
          />
          <MarkOverlay marks={marks} videoRef={videoRef} />
          {recording && (
            <div className="rec-badge">
              <span className="recording-dot" /> REC
            </div>
          )}
        </div>

        <div className="controls">
          <button type="button" className="primary" onClick={() => void start()} disabled={recording}>
            ● Start capture
          </button>
          <button
            type="button"
            disabled={!recording}
            onClick={() => {
              void stop().then((sessionId) => {
                if (sessionId) onFinished();
              });
            }}
          >
            ■ Stop &amp; finalize
          </button>
        </div>

        <p className="hint">
          Tap the person you are following. Each tap drops a numbered mark on that subject; the
          marks travel with the take and steer the virtual-camera crop when you cut the reel.
        </p>
        {error && <p className="error" role="alert">{error}</p>}
      </div>

      <aside className="details-col">
        <MarkPanel marks={marks} onClear={clearMarks} />
        <StatsPanel stats={stats} />
      </aside>
    </div>
  );
}
