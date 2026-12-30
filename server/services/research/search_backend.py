"""Where Luna's web searches go: a SearXNG instance when `searxng_url` is set, else DuckDuckGo.

SearXNG (self-hosted meta-search) is private, has no rate limits of its own and asks
several engines at once. Its JSON API must be enabled (settings.yml: search.formats
includes json). If it fails or finds nothing, the search falls back to DuckDuckGo so
a SearXNG outage never leaves Luna without web search.

Results use the ddgs row shape every caller already reads:
{"title", "href", "body"} plus "date" and "source" for news.
"""
from __future__ import annotations

import logging

import httpx

from server.config import settings

logger = logging.getLogger("luna.search")

# ddgs time limits → SearXNG time_range
_TIME_RANGE = {"d": "day", "w": "week", "m": "month", "y": "year"}
_TIMEOUT = 12.0


def _searxng(query: str, max_results: int, timelimit: str | None, backend: str) -> list[dict]:
    params = {"q": query, "format": "json", "categories": "news" if backend == "news" else "general",
              "safesearch": "0", "language": "auto"}
    if timelimit in _TIME_RANGE:
        params["time_range"] = _TIME_RANGE[timelimit]
    base = settings.searxng_url.rstrip("/")
    response = httpx.get(f"{base}/search", params=params, timeout=_TIMEOUT,
                         headers={"Accept": "application/json", "User-Agent": "Luna"})
    response.raise_for_status()
    rows = []
    for item in response.json().get("results", []):
        url = item.get("url") or ""
        if not url.startswith("http"):
            continue
        rows.append({
            "title": item.get("title") or "",
            "href": url,
            "url": url,
            "body": item.get("content") or "",
            "date": (item.get("publishedDate") or "")[:10],
            "source": ", ".join(item.get("engines") or []) if backend == "news" else "",
        })
        if len(rows) >= max_results:
            break
    return rows


def _duckduckgo(query: str, max_results: int, timelimit: str | None, backend: str) -> list[dict]:
    from ddgs import DDGS

    kwargs = {"max_results": max_results}
    if timelimit:
        kwargs["timelimit"] = timelimit
    ddgs = DDGS()
    return list(ddgs.news(query, **kwargs) if backend == "news" else ddgs.text(query, **kwargs))


def search(query: str, max_results: int = 6, timelimit: str | None = None, backend: str = "text") -> list[dict]:
    """Blocking search; call through asyncio.to_thread from async code. Never raises."""
    if settings.searxng_url:
        try:
            rows = _searxng(query, max_results, timelimit, backend)
            if rows:
                return rows
            logger.info("SearXNG found nothing for %r; trying DuckDuckGo", query)
        except Exception as e:  # noqa: BLE001 — fall back rather than fail the tool call
            logger.warning("SearXNG search failed for %r (%s); trying DuckDuckGo", query, e)
    try:
        return _duckduckgo(query, max_results, timelimit, backend)
    except Exception as e:  # ddgs raises on "no results" as well as real failures
        logger.info("Search %r (timelimit=%s) returned nothing: %s", query, timelimit, e)
        return []
