import type { Mark } from "../hooks/useCapture";
import { fmtPercent } from "../lib/format";

interface Props {
  marks: Mark[];
  onClear: () => void;
}

/** Details for the marked person: current mark, its coordinates, and the full mark history. */
export function MarkPanel({ marks, onClear }: Props) {
  const current = marks[marks.length - 1];

  return (
    <section className="panel">
      <h2>Subject marking</h2>
      {current ? (
        <div className="mark-current" data-testid="current-mark">
          <strong>#{current.n}</strong>
          <span className="mono">
            {"  "}
            {fmtPercent(current.x)} / {fmtPercent(current.y)} · t={current.t.toFixed(1)}s
          </span>
        </div>
      ) : (
        <div className="mark-current muted">No mark yet — tap the person in the preview.</div>
      )}

      <div className="row between">
        <span className="hint">
          {marks.length} mark{marks.length === 1 ? "" : "s"} · drives the reel crop
        </span>
        <button type="button" className="small ghost" onClick={onClear} disabled={marks.length === 0}>
          Clear
        </button>
      </div>

      {marks.length > 0 && (
        <ol className="mark-list">
          {[...marks]
            .slice(-40)
            .reverse()
            .map((mark) => (
              <li key={`${mark.n}-${mark.t}`}>
                <span className="mark-index">#{mark.n}</span>
                <span className="mono">
                  t={mark.t.toFixed(1)}s · {fmtPercent(mark.x)} / {fmtPercent(mark.y)}
                </span>
              </li>
            ))}
        </ol>
      )}
    </section>
  );
}
