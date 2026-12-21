"""Today at a glance: the left page of the orb.

One call gathers what the work briefing knows (calendar, tasks, Taiga, Gmail, Luna's own
self-health tickets…) plus weather, music and deliveries, as plain data for live cards.
Each source is fetched with a time limit; a slow or broken one shows as unavailable
instead of holding up the page.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from typing import Any

log = logging.getLogger(__name__)

SOURCES = ("calendar", "tasks", "taiga", "gmail", "slack", "jira", "github")
CACHE_SECONDS = 60
_cache: tuple[float, dict[str, Any]] | None = None
_lock = asyncio.Lock()


def _item(it, source: str | None = None) -> dict[str, Any]:
    out = {"title": it.title, "detail": it.detail, "link": it.link, "why": it.why}
    if source:
        out["source"] = source
    return out


async def _weather() -> dict[str, Any] | None:
    from server.services.dashboard.weather import get_weather
    try:
        wx = await asyncio.wait_for(get_weather(), 8)
    except Exception:  # noqa: BLE001
        return None
    if not wx:
        return None
    return {"temp_f": wx.get("temp_f"), "feels_f": wx.get("feels_f"), "condition": wx.get("condition", ""),
            "city": wx.get("city", "")}


async def _music() -> dict[str, Any] | None:
    from server.plugins.spotify.client import spotify_service
    if not spotify_service.is_connected:
        return None
    try:
        current = await asyncio.wait_for(asyncio.to_thread(spotify_service.get_current), 6)
    except Exception:  # noqa: BLE001
        return None
    if not current:
        return None
    return {k: current.get(k) for k in ("title", "artist", "cover", "is_playing", "progress_ms", "duration_ms")}


def _deliveries(db) -> list[dict[str, Any]]:
    if db is None:
        return []
    from server.services.activity.delivery_watch import deliveries
    try:
        return [{"title": a.title or "Order", "detail": (a.description or "")[:140]} for a in deliveries(db)][:4]
    except Exception:  # noqa: BLE001
        return []


async def glance(db, *, fresh: bool = False) -> dict[str, Any]:
    """Everything for the glance page. Cached for a minute: the phone refreshes it often."""
    global _cache
    async with _lock:
        if not fresh and _cache and time.time() - _cache[0] < CACHE_SECONDS:
            return _cache[1]
        from server.services.work_integrations import work_briefing as wb

        (sections, now), weather, music = await asyncio.gather(
            wb.collect(db, list(SOURCES), 24), _weather(), _music())
        by = {s.source: s for s in sections}

        def items(source: str, limit: int) -> list[dict[str, Any]]:
            s = by.get(source)
            if not s or s.status != "ok":
                return []
            return [_item(it) for it in sorted(s.items, key=lambda i: i.rank)[:limit]]

        def count(source: str) -> int:
            s = by.get(source)
            return len(s.items) if s and s.status == "ok" else 0

        events = items("calendar", 4)
        data = {
            "now": now.isoformat(),
            "greeting": _greeting(now),
            "weather": weather,
            "next_event": events[0] if events else None,
            "events": events,
            "needs_you": [_item(it, wb.LABELS[src]) for it, src in wb.needs_first(sections, 6)],
            "tasks": {"count": count("tasks"), "items": items("tasks", 4)},
            "mail": {"count": sum(_unread(it.detail) for it in by["gmail"].items) if by.get("gmail")
                     and by["gmail"].status == "ok" else 0,
                     "senders": count("gmail"), "items": items("gmail", 8)},
            "work": {"count": count("taiga") + count("jira") + count("github"),
                     "items": (items("taiga", 3) + items("jira", 2) + items("github", 2))[:5]},
            "music": music,
            "deliveries": _deliveries(db),
            "sources": {s.source: {"status": s.status, "note": s.note} for s in sections},
        }
        _cache = (time.time(), data)
        return data


def _unread(detail: str) -> int:
    head = (detail or "").split(" unread", 1)[0]
    return int(head) if head.isdigit() else 1


def _greeting(now: datetime) -> str:
    h = now.hour
    return "Good morning" if 5 <= h < 12 else "Good afternoon" if 12 <= h < 17 else "Good evening" if 17 <= h < 22 \
        else "Late night"
