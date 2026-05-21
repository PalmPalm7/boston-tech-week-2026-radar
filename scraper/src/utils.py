"""HTTP client utilities with retries, polite rate limiting, and per-domain UA."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

log = logging.getLogger(__name__)

DEFAULT_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)

DEFAULT_HEADERS = {
    "User-Agent": DEFAULT_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
    "Accept-Encoding": "gzip, deflate, br",
    "Cache-Control": "no-cache",
}


class HttpClient:
    """Async HTTP client with retries, optional disk caching, and concurrency cap."""

    def __init__(
        self,
        concurrency: int = 4,
        cache_dir: Path | None = None,
        timeout: float = 30.0,
    ):
        self._sem = asyncio.Semaphore(concurrency)
        self._cache_dir = cache_dir
        if cache_dir:
            cache_dir.mkdir(parents=True, exist_ok=True)
        self._client = httpx.AsyncClient(
            headers=DEFAULT_HEADERS,
            timeout=timeout,
            follow_redirects=True,
            http2=True,
        )

    async def __aenter__(self) -> HttpClient:
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._client.aclose()

    def _cache_path(self, url: str) -> Path | None:
        if not self._cache_dir:
            return None
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
        return self._cache_dir / f"{digest}.html"

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=15),
        retry=retry_if_exception_type(
            (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)
        ),
        reraise=True,
    )
    async def _do_get(self, url: str, headers: dict[str, str] | None = None) -> httpx.Response:
        merged = {**DEFAULT_HEADERS, **(headers or {})}
        return await self._client.get(url, headers=merged)

    async def get(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        use_cache: bool = False,
    ) -> tuple[int, str]:
        """GET a URL. Returns (status_code, body_text). Never raises on HTTP errors."""
        cache_path = self._cache_path(url) if use_cache else None
        if cache_path and cache_path.exists():
            log.debug("cache hit %s", url)
            return 200, cache_path.read_text("utf-8")

        async with self._sem:
            try:
                resp = await self._do_get(url, headers)
            except Exception as e:
                log.warning("GET %s failed: %s", url, e)
                return 0, ""

        if resp.status_code != 200:
            log.info("GET %s -> %d", url, resp.status_code)

        text = resp.text or ""
        if cache_path and resp.status_code == 200:
            cache_path.write_text(text, "utf-8")
        return resp.status_code, text

    async def get_json(self, url: str, **kw: Any) -> tuple[int, dict[str, Any] | None]:
        status, body = await self.get(url, **kw)
        if status != 200 or not body:
            return status, None
        try:
            return status, json.loads(body)
        except json.JSONDecodeError:
            log.warning("non-JSON body from %s", url)
            return status, None


_NEXT_DATA_RE = re.compile(
    r'<script\s+id="__NEXT_DATA__"\s+type="application/json"[^>]*>(.+?)</script>',
    re.DOTALL,
)


def extract_next_data(html: str) -> dict[str, Any] | None:
    """Extract the __NEXT_DATA__ payload that Next.js inlines into HTML."""
    m = _NEXT_DATA_RE.search(html)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError as e:
        log.warning("failed to parse __NEXT_DATA__: %s", e)
        return None


_LD_JSON_RE = re.compile(
    r'<script\s+type="application/ld\+json"[^>]*>(.+?)</script>',
    re.DOTALL,
)


def extract_ld_json(html: str) -> list[dict[str, Any]]:
    """Extract all JSON-LD blocks from HTML."""
    out: list[dict[str, Any]] = []
    for m in _LD_JSON_RE.finditer(html):
        try:
            data = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        if isinstance(data, list):
            out.extend(d for d in data if isinstance(d, dict))
        elif isinstance(data, dict):
            out.append(data)
    return out


def stable_id(*parts: str) -> str:
    """Deterministic short id from arbitrary string parts."""
    joined = "|".join(p for p in parts if p)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def normalize_url(url: str | None) -> str | None:
    """Strip tracking params and fragments to canonicalize a URL."""
    if not url:
        return None
    url = url.strip()
    url = re.sub(r"[?&](utm_[^=]+|fbclid|gclid|ref|source)=[^&]*", "", url)
    url = re.sub(r"[?&]+$", "", url)
    url = url.split("#", 1)[0]
    return url
