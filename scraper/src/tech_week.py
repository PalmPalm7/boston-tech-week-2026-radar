"""Scraper for tech-week.com/calendar/boston.

Strategy:
1. Try the page HTML and look for __NEXT_DATA__ (tech-week.com is Next.js).
2. If __NEXT_DATA__ shape changes, fall back to parsing rendered event cards.
3. Return a list of partial events with: tech-week URL, title, time, tags, filters,
   primary RSVP URL (Partiful / Luma / etc).

Detail fetching (RSVPs, host info) is delegated to platform-specific modules.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any
from urllib.parse import urljoin

from dateutil import parser as dateparser
from selectolax.parser import HTMLParser

from .models import Event, Host, Venue
from .utils import HttpClient, extract_next_data, normalize_url, stable_id

log = logging.getLogger(__name__)

BASE = "https://www.tech-week.com"
CALENDAR_URL = f"{BASE}/calendar/boston"

# Keys we expect inside __NEXT_DATA__.props.pageProps somewhere. The exact path
# changes between deploys; we walk the structure looking for event-shaped dicts.
_EVENT_KEYS = {"title", "name", "startsAt", "starts_at", "start", "url"}


def _walk_for_events(node: Any, out: list[dict[str, Any]]) -> None:
    """Recurse through __NEXT_DATA__ looking for event-shaped dicts."""
    if isinstance(node, dict):
        keys = set(node.keys())
        if len(keys & _EVENT_KEYS) >= 2 and any(
            k in node for k in ("startsAt", "starts_at", "start", "startTime", "start_time")
        ):
            out.append(node)
        for v in node.values():
            _walk_for_events(v, out)
    elif isinstance(node, list):
        for v in node:
            _walk_for_events(v, out)


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value / 1000 if value > 1e12 else value)
        except (ValueError, OSError):
            return None
    if isinstance(value, str):
        try:
            return dateparser.parse(value)
        except (ValueError, TypeError):
            return None
    return None


def _first(d: dict[str, Any], *keys: str) -> Any:
    for k in keys:
        if k in d and d[k] not in (None, ""):
            return d[k]
    return None


def _detect_platform(url: str | None) -> str:
    if not url:
        return "other"
    u = url.lower()
    if "partiful.com" in u:
        return "partiful"
    if "lu.ma" in u or "luma.com" in u:
        return "luma"
    if "eventbrite" in u:
        return "eventbrite"
    if "tech-week.com" in u:
        return "tech-week"
    return "other"


def _normalize_tags(raw: Any) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        return [t.strip() for t in raw.split(",") if t.strip()]
    if isinstance(raw, list):
        out: list[str] = []
        for item in raw:
            if isinstance(item, str):
                if item.strip():
                    out.append(item.strip())
            elif isinstance(item, dict):
                name = _first(item, "name", "label", "title", "value", "tag")
                if name:
                    out.append(str(name).strip())
        return out
    return []


def _from_next_data_event(raw: dict[str, Any], fetched_at: datetime) -> Event | None:
    title = _first(raw, "title", "name")
    if not title:
        return None

    rsvp_url_raw = _first(raw, "url", "rsvpUrl", "rsvp_url", "externalUrl", "link", "eventUrl")
    rsvp_url = normalize_url(rsvp_url_raw) if rsvp_url_raw else None

    tw_slug = _first(raw, "slug", "permalink")
    tech_week_url = (
        urljoin(BASE, str(tw_slug)) if tw_slug and isinstance(tw_slug, str) else None
    )

    start = _parse_dt(_first(raw, "startsAt", "starts_at", "start", "startTime", "start_time"))
    end = _parse_dt(_first(raw, "endsAt", "ends_at", "end", "endTime", "end_time"))

    venue_name = _first(raw, "venue", "venueName", "location")
    if isinstance(venue_name, dict):
        venue_name = _first(venue_name, "name", "title", "label")
    address = _first(raw, "address", "fullAddress", "street")
    if isinstance(address, dict):
        address = _first(address, "formatted", "full", "value")
    neighborhood = _first(raw, "neighborhood", "area", "district")

    desc = _first(raw, "description", "summary", "body", "about") or ""
    if isinstance(desc, dict):
        desc = _first(desc, "text", "value", "html") or ""

    tags = _normalize_tags(_first(raw, "tags", "categories", "topics"))
    filters = _normalize_tags(_first(raw, "filters", "filterTags", "audience"))

    hosts_raw = _first(raw, "hosts", "organizers", "host", "presentedBy") or []
    hosts: list[Host] = []
    if isinstance(hosts_raw, str):
        hosts = [Host(name=hosts_raw)]
    elif isinstance(hosts_raw, list):
        for h in hosts_raw:
            if isinstance(h, str) and h.strip():
                hosts.append(Host(name=h.strip()))
            elif isinstance(h, dict):
                name = _first(h, "name", "displayName", "fullName", "title")
                if not name:
                    continue
                hosts.append(
                    Host(
                        name=str(name),
                        affiliation=_first(h, "affiliation", "company", "org"),
                        title=_first(h, "title", "role"),
                        linkedin_url=_first(h, "linkedin", "linkedinUrl", "linkedin_url"),
                        twitter_url=_first(h, "twitter", "twitterUrl", "twitter_url"),
                    )
                )

    primary_url = rsvp_url or tech_week_url or ""
    if not primary_url:
        return None

    return Event(
        id=stable_id(primary_url, title),
        title=str(title).strip(),
        description=str(desc).strip(),
        url=primary_url,
        platform=_detect_platform(rsvp_url),
        tech_week_url=tech_week_url,
        start=start,
        end=end,
        venue=Venue(
            name=str(venue_name) if venue_name else None,
            address=str(address) if address else None,
            neighborhood=str(neighborhood) if neighborhood else None,
        ),
        hosts=hosts,
        tags=tags,
        filters=filters,
        fetched_at=fetched_at,
    )


# Fallback: parse rendered DOM. Selectors are best-effort; calibrate after first
# real fetch.
def _from_dom(html: str, fetched_at: datetime) -> list[Event]:
    tree = HTMLParser(html)
    events: list[Event] = []
    # Event cards on tech-week.com tend to live in <a> tags pointing to external
    # RSVP platforms with class containing "event" or "card". This is a defensive
    # fallback only; the __NEXT_DATA__ path is preferred.
    for a in tree.css("a[href]"):
        href = a.attributes.get("href") or ""
        if not any(plat in href for plat in ("partiful.com", "lu.ma", "eventbrite")):
            continue
        title_node = a.css_first("h2, h3, [class*=title], [class*=name]")
        title = (title_node.text(strip=True) if title_node else a.text(strip=True))[:200]
        if not title:
            continue
        events.append(
            Event(
                id=stable_id(href, title),
                title=title,
                url=normalize_url(href) or href,
                platform=_detect_platform(href),
                fetched_at=fetched_at,
            )
        )
    return events


async def fetch_calendar(client: HttpClient, fetched_at: datetime) -> list[Event]:
    """Fetch the Boston calendar and return a list of partial Events.

    Returned events still need detail-enrichment via the platform-specific
    scrapers (partiful.py, luma.py).
    """
    status, body = await client.get(CALENDAR_URL)
    if status != 200 or not body:
        log.error("tech-week.com calendar fetch failed: status=%s", status)
        return []

    next_data = extract_next_data(body)
    events: list[Event] = []
    if next_data:
        raw_events: list[dict[str, Any]] = []
        _walk_for_events(next_data, raw_events)
        log.info("found %d candidate event dicts in __NEXT_DATA__", len(raw_events))
        seen_ids: set[str] = set()
        for raw in raw_events:
            ev = _from_next_data_event(raw, fetched_at)
            if ev and ev.id not in seen_ids:
                seen_ids.add(ev.id)
                events.append(ev)

    if not events:
        log.warning("__NEXT_DATA__ path yielded no events; falling back to DOM parse")
        events = _from_dom(body, fetched_at)

    log.info("tech-week.com calendar: %d events parsed", len(events))
    return events
