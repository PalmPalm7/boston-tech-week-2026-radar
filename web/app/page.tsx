import { loadSnapshot } from "@/lib/data";
import { formatRelative } from "@/lib/format";
import { RadarBody } from "./components/Filters";

export const dynamic = "force-static";

export default function Page() {
  const snapshot = loadSnapshot();
  const top = [...snapshot.events]
    .sort((a, b) => b.scoring.composite - a.scoring.composite)
    .slice(0, 3);

  return (
    <main className="min-h-screen px-4 md:px-8 py-6 max-w-7xl mx-auto">
      <header className="flex flex-col md:flex-row md:items-end md:justify-between gap-3 mb-6 pb-6 border-b border-edge">
        <div>
          <h1 className="text-2xl md:text-3xl font-bold tracking-tight">
            Boston Tech Week <span className="text-accent">2026</span> Radar
          </h1>
          <p className="text-sm text-muted mt-1">
            Real-time heat & scarcity ranking. Source:{" "}
            <a
              href={snapshot.source}
              target="_blank"
              rel="noopener noreferrer"
              className="underline decoration-dotted hover:text-accent"
            >
              tech-week.com/calendar/boston
            </a>
          </p>
        </div>
        <div className="text-xs text-muted font-mono">
          <div>
            {snapshot.event_count} events ·{" "}
            <span title={snapshot.generated_at}>{formatRelative(snapshot.generated_at)}</span>
          </div>
        </div>
      </header>

      {top.length > 0 && (
        <section className="mb-6 grid grid-cols-1 md:grid-cols-3 gap-3">
          {top.map((ev, i) => (
            <a
              key={ev.id}
              href={ev.url}
              target="_blank"
              rel="noopener noreferrer"
              className="bg-panel border border-edge rounded-lg p-3 hover:border-accent transition-colors flex items-center gap-3"
            >
              <div
                className="font-mono text-2xl font-bold w-10 text-center shrink-0"
                style={{ color: ["#ff6b35", "#a855f7", "#ef4444"][i] }}
              >
                #{i + 1}
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-sm font-semibold truncate">{ev.title}</div>
                <div className="text-[11px] text-muted font-mono">
                  H {Math.round(ev.scoring.heat)} · S {Math.round(ev.scoring.scarcity)} · C{" "}
                  {Math.round(ev.scoring.composite)}
                </div>
              </div>
            </a>
          ))}
        </section>
      )}

      <RadarBody snapshot={snapshot} />

      <footer className="mt-12 pt-6 border-t border-edge text-xs text-muted text-center">
        <p>
          Updated every 30 min via GitHub Actions. Scarcity scoring by Claude Haiku 4.5 +
          heuristics. Source on{" "}
          <a
            href="https://github.com/palmpalm7/boston-tech-week-2026-radar"
            target="_blank"
            rel="noopener noreferrer"
            className="underline decoration-dotted hover:text-accent"
          >
            GitHub
          </a>
          .
        </p>
      </footer>
    </main>
  );
}
