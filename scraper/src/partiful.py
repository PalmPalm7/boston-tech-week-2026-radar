"""Scraper for Partiful event pages.

Partiful event pages embed structured data in two places:
1. <script id="__NEXT_DATA__"> with full event payload including RSVPs.
2. <script type="application/ld+json"> Event schema with attendeeCount.

We try (1) first because it includes more granular fields (hosts, capacity,
waitlist), then fall back to (2), then to OG meta tag parsing.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from selectolax.parser import HTMLParser

from .models import Event, Host, Rsvps
from .utils import HttpClient, extract_ld_json, extract_next_data

log = logging.getLogger(__name__)


def _find_in_dict(node: Any, key_substrings: tuple[str, ...]) -> Any:
    """DFS find first value whose key contains any of the substrings (case-insensitive)."""
    if isinstance(node, dict):
        for k, v in node.items():
            if isinstance(k, str) and any(s in k.lower() for s in key_substrings):
                if v not in (None, "", [], {}):
                    return v
        for v in node.values():
            r = _find_in_dict(v, key_substrings)
            if r is not None:
                return r
    elif isinstance(node, list):
        for v in node:
            r = _find_in_dict(v, key_substrings)
            if r is not None:
                return r
    return None


def _coerce_int(v: Any) -> int | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        m = re.search(r"\d+", v)
        return int(m.group()) if m else None
    if isinstance(v, list):
        return len(v)
    return None


def _parse_rsvps_from_next(next_data: dict[str, Any]) -> Rsvps:
    going = _coerce_int(
        _find_in_dict(next_data, ("goingcount", "rsvpcount", "attendeecount", "guestcount"))
    )
    # Some payloads store guests as a list — count if so
    if going is None:
        guests = _find_in_dict(next_data, ("guests", "attendees", "rsvps"))
        if isinstance(guests, list):
            going = len(guests)
    interested = _coerce_int(
        _find_in_dict(next_data, ("interestedcount", "maybecount"))
    )
    waitlist = _coerce_int(_find_in_dict(next_data, ("waitlistcount", "waitlistsize")))
    capacity = _coerce_int(_find_in_dict(next_data, ("capacity", "maxguests", "limit")))
    return Rsvps(going=going, interested=interested, waitlist=waitlist, capacity=capacity)


def _parse_hosts_from_next(next_data: dict[str, Any]) -> list[Host]:
    host_raw = _find_in_dict(next_data, ("hosts", "organizers", "createdby", "creator"))
    out: list[Host] = []
    if isinstance(host_raw, dict):
        host_raw = [host_raw]
    if isinstance(host_raw, list):
        for h in host_raw:
            if isinstance(h, str) and h.strip():
                out.append(Host(name=h.strip()))
                continue
            if not isinstance(h, dict):
                continue
            name = (
                h.get("displayName")
                or h.get("name")
                or h.get("fullName")
                or h.get("username")
            )
            if not name:
                continue
            out.append(
                Host(
                    name=str(name),
                    affiliation=h.get("affiliation") or h.get("company"),
                    title=h.get("title") or h.get("role"),
                    linkedin_url=h.get("linkedin") or h.get("linkedinUrl"),
                    twitter_url=h.get("twitter") or h.get("twitterUrl"),
                )
            )
    return out


_OG_DESC_RE = re.compile(
    r'<meta\s+property=["\']og:description["\']\s+content=["\'](.+?)["\']', re.IGNORECASE
)


def _parse_description(html: str, next_data: dict[str, Any] | None) -> str:
    if next_data:
        desc = _find_in_dict(next_data, ("description", "summary", "body"))
        if isinstance(desc, str) and desc.strip():
            return desc.strip()
    m = _OG_DESC_RE.search(html)
    if m:
        return m.group(1).strip()
    tree = HTMLParser(html)
    meta = tree.css_first('meta[name="description"]')
    if meta:
        return meta.attributes.get("content", "").strip()
    return ""


async def enrich(client: HttpClient, event: Event) -> Event:
    """Fetch the Partiful page and merge RSVP/host/description into `event`."""
    status, html = await client.get(event.url)
    if status != 200 or not html:
        log.info("partiful %s -> status=%s; leaving event unenriched", event.url, status)
        return event

    next_data = extract_next_data(html)
    if next_data:
        rsvps = _parse_rsvps_from_next(next_data)
        if any(v is not None for v in rsvps.model_dump().values()):
            event.rsvps = rsvps
        hosts = _parse_hosts_from_next(next_data)
        if hosts and not event.hosts:
            event.hosts = hosts

    if not event.description:
        event.description = _parse_description(html, next_data)

    # JSON-LD fallback for attendee count
    if event.rsvps.going is None:
        for block in extract_ld_json(html):
            if block.get("@type") in ("Event", "SocialEvent"):
                count = _coerce_int(
                    block.get("attendeeCount")
                    or block.get("remainingAttendeeCapacity")
                )
                if count is not None:
                    event.rsvps.going = count
                    break

    return event
