"""Scraper for lu.ma event pages.

Lu.ma exposes a public JSON endpoint that returns full event detail:
    https://api.lu.ma/url?url=<event_url>

That endpoint includes guest_count, host info (with profile links and
sometimes follower counts on social profiles), capacity, etc. Falls back to
parsing the HTML __NEXT_DATA__ + JSON-LD if the API call fails.
"""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import quote

from .models import Event, Host, Rsvps
from .utils import HttpClient, extract_ld_json, extract_next_data

log = logging.getLogger(__name__)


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
    return None


def _hosts_from_payload(payload: dict[str, Any]) -> list[Host]:
    hosts_raw = payload.get("hosts") or payload.get("organizers") or []
    if isinstance(hosts_raw, dict):
        hosts_raw = [hosts_raw]
    out: list[Host] = []
    for h in hosts_raw:
        if not isinstance(h, dict):
            continue
        name = h.get("name") or h.get("display_name") or h.get("username")
        if not name:
            continue
        out.append(
            Host(
                name=str(name),
                affiliation=h.get("company") or h.get("affiliation"),
                title=h.get("title") or h.get("bio_short"),
                linkedin_url=h.get("linkedin_handle")
                or h.get("linkedin_url")
                or _social(h, "linkedin"),
                twitter_url=h.get("twitter_handle")
                or h.get("twitter_url")
                or _social(h, "twitter"),
            )
        )
    return out


def _social(host: dict[str, Any], platform: str) -> str | None:
    socials = host.get("social_links") or host.get("socials") or []
    if not isinstance(socials, list):
        return None
    for s in socials:
        if not isinstance(s, dict):
            continue
        if platform in (s.get("platform") or s.get("type") or "").lower():
            return s.get("url") or s.get("link")
    return None


async def _try_api(client: HttpClient, url: str) -> dict[str, Any] | None:
    """Try lu.ma's public event API. Returns parsed event dict or None."""
    api = f"https://api.lu.ma/url?url={quote(url, safe='')}"
    status, body = await client.get_json(
        api, headers={"Accept": "application/json"}
    )
    if status == 200 and body:
        return body
    return None


async def enrich(client: HttpClient, event: Event) -> Event:
    payload = await _try_api(client, event.url)
    if payload:
        ev = payload.get("event") or payload
        event.rsvps = Rsvps(
            going=_coerce_int(ev.get("guest_count") or ev.get("attendee_count")),
            waitlist=_coerce_int(ev.get("waitlist_count")),
            capacity=_coerce_int(ev.get("capacity") or ev.get("max_capacity")),
        )
        hosts = _hosts_from_payload(ev)
        if hosts and not event.hosts:
            event.hosts = hosts
        if not event.description:
            desc = ev.get("description") or ev.get("description_md") or ""
            if isinstance(desc, str):
                event.description = desc.strip()
        return event

    # Fallback: scrape HTML
    status, html = await client.get(event.url)
    if status != 200 or not html:
        log.info("luma %s -> status=%s; leaving unenriched", event.url, status)
        return event

    next_data = extract_next_data(html)
    if next_data:
        # Walk for guest_count
        gc = _find_int(next_data, ("guest_count", "attendee_count", "going"))
        cap = _find_int(next_data, ("capacity", "max_capacity"))
        wl = _find_int(next_data, ("waitlist_count",))
        if gc or cap or wl:
            event.rsvps = Rsvps(going=gc, capacity=cap, waitlist=wl)

    if event.rsvps.going is None:
        for block in extract_ld_json(html):
            if block.get("@type") in ("Event", "SocialEvent"):
                count = _coerce_int(block.get("attendeeCount"))
                if count is not None:
                    event.rsvps.going = count
                    break

    return event


def _find_int(node: Any, keys: tuple[str, ...]) -> int | None:
    if isinstance(node, dict):
        for k, v in node.items():
            if isinstance(k, str) and any(target == k.lower() for target in keys):
                n = _coerce_int(v)
                if n is not None:
                    return n
        for v in node.values():
            r = _find_int(v, keys)
            if r is not None:
                return r
    elif isinstance(node, list):
        for v in node:
            r = _find_int(v, keys)
            if r is not None:
                return r
    return None
