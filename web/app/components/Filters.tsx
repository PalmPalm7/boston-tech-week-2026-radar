"use client";

import { useMemo, useState } from "react";
import type { Event, RadarSnapshot } from "@/lib/types";
import { EventCard } from "./EventCard";

type SortKey = "composite" | "heat" | "scarcity" | "going" | "start";

const SORT_OPTIONS: { value: SortKey; label: string }[] = [
  { value: "composite", label: "Composite" },
  { value: "heat", label: "Heat" },
  { value: "scarcity", label: "Scarcity" },
  { value: "going", label: "RSVPs" },
  { value: "start", label: "When" },
];

export function RadarBody({ snapshot }: { snapshot: RadarSnapshot }) {
  const [query, setQuery] = useState("");
  const [selectedTags, setSelectedTags] = useState<Set<string>>(new Set());
  const [selectedFilters, setSelectedFilters] = useState<Set<string>>(new Set());
  const [selectedNeighborhoods, setSelectedNeighborhoods] = useState<Set<string>>(new Set());
  const [sortKey, setSortKey] = useState<SortKey>("composite");

  const filtered = useMemo(() => {
    return snapshot.events.filter((ev) => {
      if (selectedTags.size > 0 && !ev.tags.some((t) => selectedTags.has(t))) return false;
      if (selectedFilters.size > 0 && !ev.filters.some((f) => selectedFilters.has(f)))
        return false;
      if (
        selectedNeighborhoods.size > 0 &&
        !(ev.venue.neighborhood && selectedNeighborhoods.has(ev.venue.neighborhood))
      )
        return false;
      if (query) {
        const q = query.toLowerCase();
        const haystack = [
          ev.title,
          ev.description,
          ...ev.hosts.map((h) => h.name + " " + (h.affiliation ?? "")),
          ev.venue.name ?? "",
        ]
          .join(" ")
          .toLowerCase();
        if (!haystack.includes(q)) return false;
      }
      return true;
    });
  }, [snapshot.events, query, selectedTags, selectedFilters, selectedNeighborhoods]);

  const sorted = useMemo(() => {
    const arr = [...filtered];
    arr.sort((a, b) => sortValue(b, sortKey) - sortValue(a, sortKey));
    return arr;
  }, [filtered, sortKey]);

  const toggle = (set: Set<string>, value: string, update: (s: Set<string>) => void) => {
    const next = new Set(set);
    next.has(value) ? next.delete(value) : next.add(value);
    update(next);
  };

  return (
    <>
      <section className="bg-panel border border-edge rounded-lg p-4 mb-6 flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <input
            type="search"
            placeholder="Search title, host, description…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="flex-1 min-w-[240px] bg-bg border border-edge rounded px-3 py-2 text-sm placeholder:text-muted focus:outline-none focus:border-accent/60"
          />
          <div className="flex items-center gap-2 text-xs">
            <span className="text-muted">Sort:</span>
            {SORT_OPTIONS.map((opt) => (
              <button
                key={opt.value}
                onClick={() => setSortKey(opt.value)}
                className={`px-2 py-1 rounded border ${
                  sortKey === opt.value
                    ? "bg-accent/15 text-accent border-accent/40"
                    : "bg-bg text-muted border-edge hover:border-muted"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <FilterRow
          label="Tags"
          values={snapshot.all_tags}
          selected={selectedTags}
          onToggle={(v) => toggle(selectedTags, v, setSelectedTags)}
        />
        <FilterRow
          label="Filters"
          values={snapshot.all_filters}
          selected={selectedFilters}
          onToggle={(v) => toggle(selectedFilters, v, setSelectedFilters)}
          accent
        />
        <FilterRow
          label="Areas"
          values={snapshot.all_neighborhoods}
          selected={selectedNeighborhoods}
          onToggle={(v) => toggle(selectedNeighborhoods, v, setSelectedNeighborhoods)}
        />

        <div className="text-xs text-muted">
          Showing <span className="text-ink font-mono">{sorted.length}</span> of{" "}
          <span className="text-ink font-mono">{snapshot.events.length}</span> events
        </div>
      </section>

      <section className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        {sorted.map((ev) => (
          <EventCard key={ev.id} event={ev} />
        ))}
      </section>

      {sorted.length === 0 && (
        <div className="text-center text-muted py-16 text-sm">
          No events match the current filters.
        </div>
      )}
    </>
  );
}

function FilterRow({
  label,
  values,
  selected,
  onToggle,
  accent,
}: {
  label: string;
  values: string[];
  selected: Set<string>;
  onToggle: (v: string) => void;
  accent?: boolean;
}) {
  if (values.length === 0) return null;
  return (
    <div className="flex flex-wrap items-baseline gap-1.5">
      <span className="text-[11px] uppercase tracking-wide text-muted w-16 shrink-0">
        {label}
      </span>
      {values.map((v) => {
        const on = selected.has(v);
        return (
          <button
            key={v}
            onClick={() => onToggle(v)}
            className={`text-[11px] px-2 py-0.5 rounded-full border transition-colors ${
              on
                ? accent
                  ? "bg-accent text-bg border-accent"
                  : "bg-ink text-bg border-ink"
                : accent
                ? "bg-bg text-accent border-accent/30 hover:border-accent/60"
                : "bg-bg text-muted border-edge hover:border-muted"
            }`}
          >
            {v}
          </button>
        );
      })}
    </div>
  );
}

function sortValue(ev: Event, key: SortKey): number {
  switch (key) {
    case "composite":
      return ev.scoring.composite;
    case "heat":
      return ev.scoring.heat;
    case "scarcity":
      return ev.scoring.scarcity;
    case "going":
      return ev.rsvps.going ?? 0;
    case "start":
      // Ascending by date: return negative timestamp so descending sort still works
      return ev.start ? -new Date(ev.start).getTime() : -Infinity;
  }
}
