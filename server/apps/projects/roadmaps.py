"""Roadmaps: fixed study lists (lists/*.json) with what's done, and optional LeetCode ticking.

Only the ticks are stored, one item at a time, so an old open page can't undo anything.
LeetCode shows only a user's latest 20 solves publicly, so each check adds to what is already known.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from pathlib import Path

import httpx

from server.apps.projects import store

logger = logging.getLogger(__name__)
MAPS = [json.loads((Path(__file__).parent / "lists" / f"{n}.json").read_text(encoding="utf-8")) for n in ("neetcode", "aws")]
KNOWN = {m["id"]: {i["id"] for t in m["topics"] for i in t["items"]} for m in MAPS}
LEETCODE = "https://leetcode.com/graphql"
QUERY = ("query($u:String!){matchedUser(username:$u){username} "
         "recentAcSubmissionList(username:$u,limit:20){titleSlug timestamp}}")
EVERY, GAP = 600, 60              # seconds: the background check; least time between two checks
_last_try = 0.0


def _load() -> dict:
    return store.load("roadmaps", {"leetcode": {}, "marks": {}})


def _mark(state: dict, map_id: str, item: str, done: bool, by: str, at: int | None = None) -> None:
    state["marks"].setdefault(map_id, {})[item] = {"done": done, "by": by, "at": at or int(time.time() * 1000)}


def view() -> dict:
    state = _load()
    lc = state["leetcode"]
    return {"done": {m: [k for k, v in state["marks"].get(m, {}).items() if v.get("done") and k in known]
                     for m, known in KNOWN.items()},
            "leetcode": {"username": lc.get("username") or "", "syncedAt": lc.get("syncedAt"), "error": lc.get("error")}}


def set_done(map_id: str, item: str, done: bool) -> dict:
    if item not in KNOWN.get(map_id, ()):
        raise KeyError(item)
    with store.LOCK:
        state = _load()
        _mark(state, map_id, item, done, "me")
        store.save("roadmaps", state)
    return view()


def set_username(value: str) -> None:
    name = re.sub(r"/.*$", "", re.sub(r"^https?://leetcode\.com/(u/)?", "", value.strip(), flags=re.I))
    if name and not re.fullmatch(r"[\w.-]{1,40}", name):
        raise ValueError("That doesn't look like a LeetCode username.")
    with store.LOCK:
        state = _load()
        state["leetcode"] = {"username": name}
        store.save("roadmaps", state)


def add_solved(solved: list[str]) -> int:
    with store.LOCK:
        state = _load()
        have = state["marks"].get("neetcode", {})
        new = [s for s in dict.fromkeys(solved) if s in KNOWN["neetcode"] and not have.get(s, {}).get("done")]
        for slug in new:
            _mark(state, "neetcode", slug, True, "import")
        store.save("roadmaps", state)
    return len(new)


def merge(other: dict) -> int:
    """Marks from a Progress backup. A newer mark here wins."""
    added = 0
    with store.LOCK:
        state = _load()
        for map_id, marks in (other.get("marks") or {}).items():
            for item, m in marks.items() if map_id in KNOWN else ():
                old = state["marks"].get(map_id, {}).get(item)
                at = int(m.get("at") or 0)
                if item not in KNOWN[map_id] or (old and old["at"] >= at):
                    continue
                _mark(state, map_id, item, bool(m.get("done")), str(m.get("by") or "import")[:20], at)
                added += bool(m.get("done"))
        name = str((other.get("leetcode") or {}).get("username") or "")
        if not state["leetcode"].get("username") and re.fullmatch(r"[\w.-]{1,40}", name):
            state["leetcode"] = {"username": name}
        store.save("roadmaps", state)
    return added


async def sync(force: bool = False) -> None:
    global _last_try
    username = _load()["leetcode"].get("username")
    if not username or (not force and time.monotonic() - _last_try < GAP):
        return
    _last_try = time.monotonic()
    solved, error = None, None
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(LEETCODE, headers={"Referer": "https://leetcode.com"},
                                  json={"query": QUERY, "variables": {"u": username}})
        data = r.json().get("data") if r.status_code == 200 else None
        if r.status_code != 200:
            error = f"LeetCode answered with error {r.status_code}."
        elif not (data or {}).get("matchedUser"):
            error = f"LeetCode has no user called {username}."
        else:
            solved = data.get("recentAcSubmissionList") or []
    except (httpx.HTTPError, ValueError):
        error = "Couldn't reach LeetCode."
    with store.LOCK:
        state = _load()                       # fresh: marks may have changed while waiting
        if state["leetcode"].get("username") != username:
            return
        state["leetcode"]["error"] = error
        if solved is not None:
            state["leetcode"]["syncedAt"] = int(time.time() * 1000)
            for s in solved:
                slug, at = s["titleSlug"], int(s["timestamp"]) * 1000
                old = state["marks"].get("neetcode", {}).get(slug)
                # Unticked by hand stays unticked until it's solved again.
                if slug in KNOWN["neetcode"] and not (old and (old["done"] or old["at"] >= at)):
                    _mark(state, "neetcode", slug, True, "leetcode", at)
        store.save("roadmaps", state)


async def keep_synced() -> None:
    while True:
        try:
            await sync()
        except Exception as e:
            logger.warning("LeetCode check failed: %s", e)
        await asyncio.sleep(EVERY)
