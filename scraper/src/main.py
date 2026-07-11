"""Scraper entry point.

Run via:
    python -m scraper.src.main

Reads optional env vars:
    ANTHROPIC_API_KEY  - enables LLM-based scarcity scoring
    SCRAPER_OUTPUT     - path to events.json (default: data/events.json)
    SCRAPER_SNAPSHOTS  - dir for timestamped snapshots (default: data/snapshots)
    SCRAPER_CONCURRENCY - max in-flight HTTP requests (default: 4)
    SCRAPER_MAX_EVENTS - cap for debugging (default: unlimited)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from anthropic import AsyncAnthropic

from . import luma, partiful, scoring, tech_week
from .linkedin import enrich_hosts
from .models import Event, RadarSnapshot
from .utils import HttpClient

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = ROOT / "data" / "events.json"
DEFAULT_SNAPSHOTS = ROOT / "data" / "snapshots"


def _setup_logging() -> None:
    level = os.environ.get("SCRAPER_LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    # httpx is chatty
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("hpack").setLevel(logging.WARNING)


log = logging.getLogger("scraper")


def _env_int(name: str, default: int) -> int:
    """Parse an int env var, treating unset/empty/whitespace as the default.

    os.environ.get's fallback only applies when the key is absent; a present-but-
    empty value (e.g. SCRAPER_MAX_EVENTS="" from a workflow input default) would
    otherwise reach int("") and raise ValueError.
    """
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    return int(raw)


def _load_previous(path: Path) -> dict[str, Event]:
    """Load prior events from data/events.json keyed by id, for history continuity."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text("utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        log.warning("could not load previous snapshot: %s", e)
        return {}
    out: dict[str, Event] = {}
    for raw in data.get("events", []):
        try:
            ev = Event.model_validate(raw)
            out[ev.id] = ev
        except Exception as e:
            log.debug("skipping malformed prior event: %s", e)
    return out


async def _enrich_event(client: HttpClient, ev: Event) -> Event:
    """Dispatch to the platform-specific scraper."""
    try:
        if ev.platform == "partiful":
            ev = await partiful.enrich(client, ev)
        elif ev.platform == "luma":
            ev = await luma.enrich(client, ev)
        # Other platforms: skip enrichment, rely on tech-week's metadata
    except Exception as e:
        log.warning("enrichment failed for %s: %s", ev.title, e)
    return ev


async def run() -> int:
    _setup_logging()
    output = Path(os.environ.get("SCRAPER_OUTPUT") or DEFAULT_OUTPUT)
    snapshots_dir = Path(os.environ.get("SCRAPER_SNAPSHOTS") or DEFAULT_SNAPSHOTS)
    concurrency = _env_int("SCRAPER_CONCURRENCY", 4)
    max_events = _env_int("SCRAPER_MAX_EVENTS", 0) or None

    output.parent.mkdir(parents=True, exist_ok=True)
    snapshots_dir.mkdir(parents=True, exist_ok=True)

    fetched_at = datetime.now(timezone.utc)
    previous = _load_previous(output)
    log.info("loaded %d events from previous snapshot", len(previous))

    anthropic_key = os.environ.get("ANTHROPIC_API_KEY")
    anthropic = AsyncAnthropic(api_key=anthropic_key) if anthropic_key else None
    if not anthropic:
        log.warning("ANTHROPIC_API_KEY not set — LLM scarcity scoring disabled")

    async with HttpClient(concurrency=concurrency) as client:
        events = await tech_week.fetch_calendar(client, fetched_at)
        if not events:
            log.error("no events parsed from tech-week.com; aborting before overwrite")
            return 1
        if max_events:
            events = events[:max_events]
            log.info("debug cap: limited to %d events", max_events)

        # Enrich in parallel (HttpClient internally caps concurrency)
        log.info("enriching %d events", len(events))
        events = list(await asyncio.gather(*(_enrich_event(client, ev) for ev in events)))

        # LinkedIn enrichment per event (sequential within event, parallel across)
        async def _linkedin(ev: Event) -> Event:
            ev.hosts = await enrich_hosts(client, ev.hosts)
            return ev

        events = list(await asyncio.gather(*(_linkedin(ev) for ev in events)))

        # Carry forward history + add current snapshot
        for ev in events:
            prior = previous.get(ev.id)
            history = list(prior.history) if prior else []
            if prior and prior.rsvps.going is not None:
                # Append the prior reading to history if it's different from now
                from .models import RsvpSnapshot
                history.append(
                    RsvpSnapshot(
                        snapshot_at=prior.fetched_at,
                        going=prior.rsvps.going,
                        interested=prior.rsvps.interested,
                        waitlist=prior.rsvps.waitlist,
                    )
                )
            # Trim to last 96 snapshots (~2 days at 30min cadence)
            ev.history = history[-96:]

        # Score
        log.info("scoring events")
        scored: list[Event] = []
        for ev in events:
            scored.append(await scoring.score_event(ev, anthropic, ev.history))

    # Aggregate facets for frontend filters
    all_tags = sorted({t for ev in scored for t in ev.tags})
    all_filters = sorted({f for ev in scored for f in ev.filters})
    all_neighborhoods = sorted(
        {ev.venue.neighborhood for ev in scored if ev.venue.neighborhood}
    )

    snapshot = RadarSnapshot(
        generated_at=fetched_at,
        event_count=len(scored),
        events=scored,
        all_tags=all_tags,
        all_filters=all_filters,
        all_neighborhoods=all_neighborhoods,
    )

    # Write canonical + timestamped
    serialized = snapshot.model_dump_json(indent=2, exclude_none=False)
    output.write_text(serialized, "utf-8")
    snap_path = snapshots_dir / f"{fetched_at.strftime('%Y-%m-%dT%H-%M')}.json"
    snap_path.write_text(serialized, "utf-8")

    # Compact log line for CI
    hot = sorted(scored, key=lambda e: e.scoring.composite, reverse=True)[:5]
    log.info(
        "wrote %d events to %s (top: %s)",
        len(scored),
        output.relative_to(ROOT),
        "; ".join(f"{e.title[:40]}={e.scoring.composite:.0f}" for e in hot),
    )
    return 0


def main() -> None:
    sys.exit(asyncio.run(run()))


if __name__ == "__main__":
    main()
