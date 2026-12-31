import type { CaptureStats } from "../hooks/useCapture";
import { fmtBytes } from "../lib/format";

interface Props {
  stats: CaptureStats;
}

/** Stream + upload facts. `pending` is the honest measure of unuploaded footage. */
export function StatsPanel({ stats }: Props) {
  const rows: Array<[string, string]> = [
    ["state", stats.state],
    ["camera", stats.camera],
    ["session", stats.sessionId ?? "—"],
    ["chunks", String(stats.chunks)],
    ["uploaded", fmtBytes(stats.bytes)],
    ["pending", String(stats.pending)],
    ["codec", stats.codec],
  ];
  return (
    <section className="panel">
      <h2>Stream &amp; upload</h2>
      <dl className="stats">
        {rows.map(([label, value]) => (
          <div key={label} className="stat-row">
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
