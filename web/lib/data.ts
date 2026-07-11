import "server-only";
import fs from "node:fs";
import path from "node:path";
import type { RadarSnapshot } from "./types";

const DATA_PATH = path.resolve(process.cwd(), "..", "data", "events.json");

export function loadSnapshot(): RadarSnapshot {
  try {
    const raw = fs.readFileSync(DATA_PATH, "utf-8");
    return JSON.parse(raw) as RadarSnapshot;
  } catch (e) {
    console.error("[radar] failed to load events.json from", DATA_PATH, e);
    return {
      generated_at: new Date().toISOString(),
      source: "https://www.tech-week.com/calendar/boston",
      event_count: 0,
      events: [],
      all_tags: [],
      all_filters: [],
      all_neighborhoods: [],
    };
  }
}
