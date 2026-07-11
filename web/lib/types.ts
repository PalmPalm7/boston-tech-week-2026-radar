// Mirror of scraper/src/models.py — keep these in sync.

export type Platform = "partiful" | "luma" | "eventbrite" | "tech-week" | "other";

export interface Host {
  name: string;
  affiliation?: string | null;
  title?: string | null;
  linkedin_url?: string | null;
  linkedin_followers?: number | null;
  twitter_url?: string | null;
}

export interface Venue {
  name?: string | null;
  address?: string | null;
  neighborhood?: string | null;
}

export interface Rsvps {
  going?: number | null;
  interested?: number | null;
  waitlist?: number | null;
  capacity?: number | null;
}

export interface ScoreBreakdown {
  rsvp_velocity?: number | null;
  capacity_pressure?: number | null;
  host_prominence: number;
  backer_signal: number;
  exclusivity_language: number;
  llm_qualitative?: number | null;
}

export interface Scoring {
  heat: number;
  scarcity: number;
  composite: number;
  breakdown: ScoreBreakdown;
  rationale: string;
}

export interface RsvpSnapshot {
  snapshot_at: string;
  going?: number | null;
  interested?: number | null;
  waitlist?: number | null;
}

export interface Event {
  id: string;
  title: string;
  description: string;
  url: string;
  platform: Platform;
  tech_week_url?: string | null;
  start?: string | null;
  end?: string | null;
  timezone: string;
  venue: Venue;
  hosts: Host[];
  tags: string[];
  filters: string[];
  rsvps: Rsvps;
  scoring: Scoring;
  history: RsvpSnapshot[];
  fetched_at: string;
}

export interface RadarSnapshot {
  generated_at: string;
  source: string;
  event_count: number;
  events: Event[];
  all_tags: string[];
  all_filters: string[];
  all_neighborhoods: string[];
}
