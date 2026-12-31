import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type AngleInfo, type CaptureSession, type Reel } from "../lib/api";
import {
  DEFAULT_SEQUENCE,
  appendCut,
  buildSegments,
  fitsSource,
  removeCut,
  setCutDuration,
  totalDuration,
  type Cut,
} from "../lib/cutter";
import { fmtBytes, fmtSeconds } from "../lib/format";

interface Props {
  /** Bumped by the app when a new capture finishes, to force a reload. */
  refreshKey: number;
  onError: (message: string | null) => void;
}

/** Tab 2: raw captures (play / download / delete) and the cutter that renders vertical reels. */
export function StudioTab({ refreshKey, onError }: Props) {
  const [sessions, setSessions] = useState<CaptureSession[]>([]);
  const [angles, setAngles] = useState<AngleInfo[]>([]);
  const [reels, setReels] = useState<Reel[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [sequence, setSequence] = useState<Cut[]>(DEFAULT_SEQUENCE);
  const [startS, setStartS] = useState(0);
  const [caption, setCaption] = useState("");
  const [rendering, setRendering] = useState(false);
  const [progress, setProgress] = useState(0);
  const [note, setNote] = useState("");

  const reload = useCallback(async () => {
    try {
      const [nextSessions, nextAngles, nextReels] = await Promise.all([
        api.sessions(),
        api.angles(),
        api.reels(),
      ]);
      setSessions(nextSessions);
      setAngles(nextAngles);
      setReels(nextReels);
      setSelected((previous) => {
        if (previous && nextSessions.some((session) => session.id === previous)) return previous;
        const ready = nextSessions.find((session) => session.finalized);
        return ready ? ready.id : null;
      });
    } catch (loadError) {
      onError(loadError instanceof Error ? loadError.message : String(loadError));
    }
  }, [onError]);

  useEffect(() => {
    void reload();
  }, [reload, refreshKey]);

  const session = sessions.find((candidate) => candidate.id === selected) ?? null;
  const plan = useMemo(() => buildSegments(sequence, startS), [sequence, startS]);
  const planned = totalDuration(sequence);
  const overruns = !fitsSource(sequence, startS, session?.duration_s ?? null);

  const submit = useCallback(async () => {
    if (!session) return;
    onError(null);
    setRendering(true);
    setProgress(0.05);
    setNote("queued…");
    try {
      const job = await api.createReel(session.id, plan, caption.trim() || null);
      for (;;) {
        const reel = await api.reel(job.id);
        if (reel.status === "ready" || reel.status === "failed") {
          if (reel.status === "failed") onError(reel.error ?? "render failed");
          await reload();
          setNote("");
          return;
        }
        setProgress(Math.max(0.05, reel.progress));
        setNote(`rendering… ${Math.round(reel.progress * 100)}%`);
        await new Promise((resolve) => setTimeout(resolve, 1200));
      }
    } catch (renderError) {
      onError(renderError instanceof Error ? renderError.message : String(renderError));
      setNote("");
    } finally {
      setRendering(false);
    }
  }, [caption, onError, plan, reload, session]);

  return (
    <>
      <section className="panel">
        <h2>Raw captures</h2>
        <p className="hint">
          Exactly what the phone filmed: one continuous lens, unedited. Play it here, download it,
          or send it to the cutter below.
        </p>
        {sessions.length === 0 ? (
          <p className="muted">No captures yet — record one in the Live tab.</p>
        ) : (
          <div className="raw-list">
            {sessions.map((capture) => (
              <article
                key={capture.id}
                className={`raw-card${capture.id === selected ? " active" : ""}`}
                data-testid={`raw-${capture.id}`}
              >
                {capture.finalized ? (
                  <video
                    controls
                    playsInline
                    preload="metadata"
                    src={api.sourceUrl(capture.id)}
                    className="raw-video"
                  />
                ) : (
                  <div className="raw-placeholder">
                    <span className="badge warn">still uploading</span>
                  </div>
                )}
                <div className="mono muted raw-meta">
                  <div>{capture.label ?? capture.id}</div>
                  <div>
                    {fmtSeconds(capture.duration_s)} · {capture.width ?? "?"}×
                    {capture.height ?? "?"} · {capture.received_seqs.length} chunks ·{" "}
                    {fmtBytes(capture.bytes_received)} · {capture.track.length} mark
                    {capture.track.length === 1 ? "" : "s"}
                  </div>
                </div>
                <div className="row gap">
                  <button
                    type="button"
                    className="small"
                    disabled={!capture.finalized}
                    onClick={() => setSelected(capture.id)}
                  >
                    {capture.id === selected ? "Selected" : "Use in cutter"}
                  </button>
                  {capture.finalized && (
                    <a className="small" href={api.sourceUrl(capture.id)} download={`${capture.id}.webm`}>
                      ⬇ raw
                    </a>
                  )}
                  <button
                    type="button"
                    className="small ghost"
                    onClick={() => {
                      void api.deleteSession(capture.id).then(reload);
                    }}
                  >
                    Delete
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <div className="grid">
        <section className="panel">
          <h2>Generate a vertical reel</h2>
          <p className="hint">
            {session
              ? `Cutting ${session.label ?? session.id} · source ${fmtSeconds(session.duration_s)} · ${session.track.length} subject mark${
                  session.track.length === 1 ? "" : "s"
                } steer the crop`
              : "Select a raw capture above."}
          </p>

          <div className="chips-block">
            <label>Angles — click to append a cut</label>
            <div className="angle-chips">
              {angles.map((angle) => (
                <button
                  key={angle.id}
                  type="button"
                  className="chip"
                  title={angle.description}
                  onClick={() => setSequence((previous) => appendCut(previous, angle.id))}
                >
                  {angle.label}
                </button>
              ))}
            </div>
          </div>

          <div className="sequence">
            {sequence.length === 0 && <p className="hint">No angles yet — click a chip above.</p>}
            {sequence.map((cut, index) => {
              const angle = angles.find((candidate) => candidate.id === cut.angle);
              return (
                <div className="seq-row" key={`${cut.angle}-${index}`}>
                  <div>
                    <div>
                      {index + 1}. {angle?.label ?? cut.angle}
                    </div>
                    <div className="hint">{angle?.description ?? "unknown angle"}</div>
                  </div>
                  <input
                    type="number"
                    min={0.5}
                    max={30}
                    step={0.5}
                    value={cut.duration_s}
                    aria-label={`cut ${index + 1} seconds`}
                    onChange={(event) =>
                      setSequence((previous) =>
                        setCutDuration(previous, index, Number(event.target.value))
                      )
                    }
                  />
                  <button
                    type="button"
                    className="small ghost"
                    onClick={() => setSequence((previous) => removeCut(previous, index))}
                  >
                    ✕
                  </button>
                </div>
              );
            })}
          </div>

          <div className="form-row">
            <div>
              <label htmlFor="start-s">Start at (s)</label>
              <input
                id="start-s"
                type="number"
                min={0}
                step={0.1}
                value={startS}
                onChange={(event) => setStartS(Number(event.target.value) || 0)}
              />
            </div>
            <div>
              <label htmlFor="caption">Caption burned in (optional)</label>
              <input
                id="caption"
                type="text"
                maxLength={120}
                placeholder="e.g. Tirupati, first light"
                value={caption}
                onChange={(event) => setCaption(event.target.value)}
              />
            </div>
          </div>

          <div className="render-row">
            <button
              type="button"
              className="primary"
              disabled={!session || sequence.length === 0 || rendering || overruns}
              onClick={() => void submit()}
            >
              Render vertical reel
            </button>
            {rendering && <progress value={progress} max={1} />}
            <span className="hint">
              {overruns
                ? `the cuts run ${(startS + planned - (session?.duration_s ?? 0)).toFixed(1)}s past the take`
                : `${sequence.length} cuts · ${planned.toFixed(1)}s from ${startS.toFixed(1)}s`}
            </span>
          </div>
          {note && <p className="hint">{note}</p>}
        </section>

        <section className="panel">
          <h2>Rendered reels</h2>
          <p className="hint">
            1080×1920 · H.264 · 30 fps · −14 LUFS. Download and post; nothing is auto-published.
          </p>
          {reels.length === 0 ? (
            <p className="muted">no reels yet</p>
          ) : (
            <div className="reel-list">
              {reels.map((reel) => (
                <article key={reel.id} className="reel-card" data-testid={`reel-${reel.id}`}>
                  {reel.status === "ready" && reel.video_url ? (
                    <video
                      controls
                      playsInline
                      preload="metadata"
                      poster={reel.poster_url ?? undefined}
                      src={reel.video_url}
                    />
                  ) : (
                    <div className="reel-status">
                      <span className={`badge ${reel.status === "failed" ? "err" : "warn"}`}>
                        {reel.status}
                      </span>
                      <p className="hint">{reel.error ?? "rendering…"}</p>
                    </div>
                  )}
                  <div className="body">
                    <div className="mono muted">
                      {reel.id} · {reel.segment_count} cuts · {fmtSeconds(reel.duration_s)} ·{" "}
                      {new Date(reel.created_at).toLocaleString()}
                    </div>
                    <div className={reel.caption ? undefined : "hint"}>
                      {reel.caption ?? "no caption"}
                    </div>
                    <div className="row between">
                      <a href={reel.video_url ?? "#"} download={`${reel.id}.mp4`}>
                        ⬇ Download MP4
                      </a>
                      <button
                        type="button"
                        className="small ghost"
                        onClick={() => {
                          void api.deleteReel(reel.id).then(reload);
                        }}
                      >
                        Delete
                      </button>
                    </div>
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      </div>
    </>
  );
}
