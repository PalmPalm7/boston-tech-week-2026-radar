import type { Event } from "@/lib/types";
import { formatEventTime, formatFollowers } from "@/lib/format";
import { ScoreBar } from "./ScoreBar";

function PlatformBadge({ platform }: { platform: Event["platform"] }) {
  const colors: Record<Event["platform"], string> = {
    partiful: "#ff6b35",
    luma: "#7c3aed",
    eventbrite: "#f97316",
    "tech-week": "#10b981",
    other: "#6b7280",
  };
  return (
    <span
      className="font-mono text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded border"
      style={{ borderColor: colors[platform], color: colors[platform] }}
    >
      {platform}
    </span>
  );
}

function Chip({ children, accent }: { children: React.ReactNode; accent?: boolean }) {
  return (
    <span
      className={`inline-block text-[11px] px-2 py-0.5 rounded-full ${
        accent
          ? "bg-accent/15 text-accent border border-accent/30"
          : "bg-edge text-muted border border-edge"
      }`}
    >
      {children}
    </span>
  );
}

export function EventCard({ event }: { event: Event }) {
  const { rsvps, scoring, hosts, venue } = event;
  const capacityRatio =
    rsvps.going != null && rsvps.capacity != null && rsvps.capacity > 0
      ? rsvps.going / rsvps.capacity
      : null;

  return (
    <article className="bg-panel border border-edge rounded-lg p-4 hover:border-accent/40 transition-colors flex flex-col gap-3">
      <header className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-base font-semibold leading-tight">
            <a
              href={event.url}
              target="_blank"
              rel="noopener noreferrer"
              className="hover:text-accent transition-colors"
            >
              {event.title}
            </a>
          </h3>
          <div className="mt-1 flex items-center gap-2 text-xs text-muted">
            <span>{formatEventTime(event.start, event.timezone)}</span>
            {venue.neighborhood && (
              <>
                <span aria-hidden>·</span>
                <span>{venue.neighborhood}</span>
              </>
            )}
          </div>
        </div>
        <PlatformBadge platform={event.platform} />
      </header>

      <div className="flex flex-wrap gap-1.5">
        {event.tags.map((t) => (
          <Chip key={t}>{t}</Chip>
        ))}
        {event.filters.map((f) => (
          <Chip key={f} accent>
            {f}
          </Chip>
        ))}
      </div>

      {event.description && (
        <p className="text-xs text-muted leading-relaxed line-clamp-3">{event.description}</p>
      )}

      {hosts.length > 0 && (
        <div className="text-xs">
          <span className="text-muted">Hosts: </span>
          {hosts.slice(0, 4).map((h, i) => (
            <span key={`${h.name}-${i}`}>
              {i > 0 && <span className="text-muted">, </span>}
              {h.linkedin_url ? (
                <a
                  href={h.linkedin_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-ink hover:text-accent transition-colors"
                >
                  {h.name}
                </a>
              ) : (
                <span>{h.name}</span>
              )}
              {h.linkedin_followers != null && (
                <span className="text-muted font-mono ml-1">
                  ({formatFollowers(h.linkedin_followers)})
                </span>
              )}
            </span>
          ))}
          {hosts.length > 4 && (
            <span className="text-muted"> +{hosts.length - 4} more</span>
          )}
        </div>
      )}

      <div className="grid grid-cols-3 gap-3 pt-1 border-t border-edge text-xs">
        <Stat
          label="Going"
          value={rsvps.going}
          sub={
            capacityRatio != null
              ? `${Math.round(capacityRatio * 100)}% of ${rsvps.capacity}`
              : rsvps.capacity != null
              ? `cap ${rsvps.capacity}`
              : null
          }
        />
        <Stat label="Interested" value={rsvps.interested} />
        <Stat label="Waitlist" value={rsvps.waitlist} />
      </div>

      <div className="flex flex-col gap-1.5 pt-1">
        <ScoreBar
          label="Heat"
          value={scoring.heat}
          color="#ef4444"
          title="RSVP velocity, capacity pressure, absolute size"
        />
        <ScoreBar
          label="Scarcity"
          value={scoring.scarcity}
          color="#a855f7"
          title="Host prominence, backer signals, exclusivity language"
        />
        <ScoreBar
          label="Composite"
          value={scoring.composite}
          color="#ff6b35"
          title="50% Heat + 50% Scarcity"
        />
      </div>

      {scoring.rationale && (
        <p className="text-[11px] text-muted italic leading-relaxed border-l-2 border-edge pl-2">
          {scoring.rationale}
        </p>
      )}
    </article>
  );
}

function Stat({
  label,
  value,
  sub,
}: {
  label: string;
  value: number | null | undefined;
  sub?: string | null;
}) {
  return (
    <div>
      <div className="text-muted text-[10px] uppercase tracking-wide">{label}</div>
      <div className="font-mono tabular-nums text-base text-ink">
        {value != null ? value.toLocaleString() : "—"}
      </div>
      {sub && <div className="text-[10px] text-muted">{sub}</div>}
    </div>
  );
}

