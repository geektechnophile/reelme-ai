import { useCallback, useEffect, useState } from "react";
import { LiveTab } from "./tabs/LiveTab";
import { StudioTab } from "./tabs/StudioTab";
import { LiveViewer } from "./components/LiveViewer";
import { api } from "./lib/api";

type Tab = "live" | "studio";

/** `?watch=<session>` renders a read-only live viewer for another device. */
function watchTarget(): string | null {
  return new URLSearchParams(window.location.search).get("watch");
}

function initialTab(): Tab {
  const hash = window.location.hash.replace("#", "");
  if (hash === "live" || hash === "studio") return hash;
  // The phone opens /capture and should land straight on the camera.
  return window.location.pathname.startsWith("/capture") ? "live" : "studio";
}

export function App() {
  const [tab, setTab] = useState<Tab>(initialTab);
  const [watch] = useState<string | null>(watchTarget);
  const [health, setHealth] = useState<{ ffmpeg: boolean; ffmpeg_source: string | null } | null>(
    null
  );
  const [error, setError] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const loadHealth = useCallback(async () => {
    try {
      const next = await api.health();
      setHealth({ ffmpeg: next.ffmpeg, ffmpeg_source: next.ffmpeg_source });
    } catch {
      setHealth(null);
    }
  }, []);

  useEffect(() => {
    void loadHealth();
  }, [loadHealth]);

  useEffect(() => {
    window.history.replaceState(null, "", `#${tab}`);
  }, [tab]);

  const onFinished = useCallback(() => {
    setRefreshKey((key) => key + 1);
    setTab("studio");
  }, []);

  const badge = health
    ? health.ffmpeg
      ? { text: `ffmpeg: ${health.ffmpeg_source}`, kind: "ok" as const }
      : { text: "ffmpeg missing — renders disabled", kind: "err" as const }
    : { text: "server unreachable", kind: "err" as const };

  return (
    <>
      <header>
        <h1>Reel Studio</h1>
        <nav className="tabs" role="tablist" aria-label="studio tabs">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "live"}
            className={`tab${tab === "live" ? " on" : ""}`}
            onClick={() => setTab("live")}
          >
            Live
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "studio"}
            className={`tab${tab === "studio" ? " on" : ""}`}
            onClick={() => setTab("studio")}
          >
            Studio
          </button>
        </nav>
        <span className="spacer" />
        <span className={`badge ${badge.kind}`}>{badge.text}</span>
        <button
          type="button"
          className="small ghost"
          onClick={() => {
            void loadHealth();
            setRefreshKey((key) => key + 1);
          }}
        >
          Refresh
        </button>
      </header>

      <main>
        {watch ? (
          <>
            <h2 className="viewer-title">Live view · {watch}</h2>
            <LiveViewer sessionId={watch} />
          </>
        ) : (
          <>
        {error && (
          <p className="error banner" role="alert">
            {error}
          </p>
        )}
        <section role="tabpanel" hidden={tab !== "live"}>
          <LiveTab onFinished={onFinished} />
        </section>
        <section role="tabpanel" hidden={tab !== "studio"}>
          <StudioTab refreshKey={refreshKey} onError={setError} />
        </section>
          </>
        )}
      </main>
    </>
  );
}
