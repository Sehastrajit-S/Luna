"""Deskspace: Luna's voice-first desk page. The page itself is interfaces/desktop/src/renderer/deskspace.js;
this finds the live stream a news channel is broadcasting right now, for its live-news widget.

GET /api/deskspace/live?channel=abc   →  {"key", "name", "video_id", "title", "url"}
GET /api/deskspace/player?v=…     →  a page with just that video (the desktop app's own page has no web address,
                                     and YouTube refuses to play on those)
GET /api/deskspace/channels           →  [{"key", "name"}]
"""
from __future__ import annotations

import re
import time

import httpx
from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse, JSONResponse

router = APIRouter(prefix="/api/deskspace", tags=["deskspace"])

# key → (name, YouTube handle). The first is the default.
CHANNELS = {
    "abc": ("ABC News Live", "@ABCNews"),
    "sky": ("Sky News", "@SkyNews"),
    "aljazeera": ("Al Jazeera English", "@aljazeeraenglish"),
    "nbc": ("NBC News NOW", "@NBCNews"),
    "dw": ("DW News", "@dwnews"),
    "thanthi": ("Thanthi TV (Tamil)", "@thanthitv"),
}
CACHE_SECONDS = 600
_cache: dict[str, tuple[float, dict]] = {}
_CANONICAL = re.compile(r'<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([\w-]{11})"')
_TITLE = re.compile(r"<title>(.*?)(?: - YouTube)?</title>", re.S)


async def resolve(key: str) -> dict | None:
    """The video a channel is live with now (its /live page points at it), or None when it isn't live."""
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    name, handle = CHANNELS[key]
    async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
        r = await client.get(f"https://www.youtube.com/{handle}/live",
                             headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US,en;q=0.9"},
                             cookies={"CONSENT": "YES+1"})
    m = _CANONICAL.search(r.text) if r.status_code == 200 else None
    if not m or "isLiveBroadcast" not in r.text:
        return None
    t = _TITLE.search(r.text)
    out = {"key": key, "name": name, "video_id": m.group(1),
           "title": (t.group(1).strip() if t else name)[:200], "url": f"https://www.youtube.com/watch?v={m.group(1)}"}
    _cache[key] = (time.monotonic(), out)
    return out


@router.get("/channels")
async def channels():
    return [{"key": k, "name": v[0]} for k, v in CHANNELS.items()]


@router.get("/player", response_class=HTMLResponse)
async def player(v: str = Query(..., pattern=r"^[\w-]{11}$")):
    return (f'<!doctype html><meta name="referrer" content="strict-origin-when-cross-origin"><title>Live news</title>'
            f'<style>html,body,iframe{{margin:0;width:100%;height:100%;border:0;background:#000;display:block}}</style>'
            f'<iframe src="https://www.youtube-nocookie.com/embed/{v}?autoplay=1&playsinline=1&rel=0" '
            f'allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen></iframe>')


@router.get("/live")
async def live(channel: str = Query("abc", max_length=32)):
    key = channel if channel in CHANNELS else "abc"
    try:
        found = await resolve(key)
    except httpx.HTTPError:
        return JSONResponse({"error": "Couldn't reach YouTube.", "code": "upstream"}, status_code=502)
    if not found:
        return JSONResponse({"error": f"{CHANNELS[key][0]} isn't live right now.", "code": "not_live", "key": key},
                            status_code=404)
    return found
