"""Best-effort public LinkedIn profile follower scraping.

Heads-up: LinkedIn aggressively rate-limits and gates most profile content to
logged-in users. This module:
- Makes ONE polite GET per profile (no proxies, no rotation).
- Parses follower count from JSON-LD or visible HTML if present.
- Returns None silently if blocked, gated, or rate-limited.

This is intentionally a low-effort signal — the scoring module treats a missing
follower count as zero confidence rather than zero followers.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from .models import Host
from .utils import HttpClient, extract_ld_json

log = logging.getLogger(__name__)

_FOLLOWER_RE = re.compile(r"([\d,]+)\s*followers", re.IGNORECASE)
_CONNECTIONS_RE = re.compile(r"([\d,]+)\+?\s*connections", re.IGNORECASE)


def _parse_count(text: str) -> int | None:
    for rx in (_FOLLOWER_RE, _CONNECTIONS_RE):
        m = rx.search(text)
        if m:
            try:
                return int(m.group(1).replace(",", ""))
            except ValueError:
                continue
    return None


async def fetch_followers(client: HttpClient, host: Host) -> Host:
    """Augment host.linkedin_followers if we can parse it. Mutates and returns host."""
    if not host.linkedin_url:
        return host

    url = host.linkedin_url
    if not url.startswith("http"):
        url = "https://www.linkedin.com" + ("" if url.startswith("/") else "/") + url.lstrip("/")

    status, html = await client.get(url, headers={"Accept-Language": "en-US,en;q=0.9"})
    if status != 200 or not html:
        log.debug("linkedin gated/blocked for %s: status=%s", host.name, status)
        return host

    # JSON-LD often carries a Person object on company / school pages
    for block in extract_ld_json(html):
        for key in ("interactionStatistic", "memberOf"):
            stat = block.get(key)
            if isinstance(stat, dict):
                count = stat.get("userInteractionCount")
                if isinstance(count, int):
                    host.linkedin_followers = count
                    return host

    # Visible-text fallback
    found = _parse_count(html)
    if found:
        host.linkedin_followers = found
    return host


async def enrich_hosts(client: HttpClient, hosts: list[Host]) -> list[Host]:
    """Enrich a list of hosts; tolerant of partial failures."""
    out: list[Host] = []
    for h in hosts:
        try:
            out.append(await fetch_followers(client, h))
        except Exception as e:
            log.warning("linkedin enrichment failed for %s: %s", h.name, e)
            out.append(h)
    return out
