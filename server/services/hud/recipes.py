"""Recipes you cook with Luna, step by step.

A recipe isn't just a reply that scrolls away: asking Luna for one ("how do I make butter
chicken") saves it here and makes it the one you're cooking. The orb shows a cooking card
(current step, timer, next/back) that stays until you finish, whatever else you talk about,
and the Recipes app on the right page keeps every recipe with ingredients to tick off.

Voice on the orb ("next step", "go back", "repeat", "step 4", "start the timer",
"ingredients", "I'm done") is handled on the page without the model; typed chat uses the
recipe_control tool. While you cook, Luna's prompt carries the recipe and your step, so
"how much butter?" is answered from it.

Store: DATA_DIR/recipes.json, newest first, at most 60.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from typing import Any, Awaitable, Callable

from server.config import DATA_DIR
from server.services.hud import recipe_sources

LLM = Callable[[str, str, float], Awaitable[str]]

logger = logging.getLogger(__name__)

STORE = DATA_DIR / "recipes.json"
KEEP = 60
ACTIVE_FOR_S = 8 * 3600          # a recipe left mid-way stops being "cooking now" after this
_lock = threading.Lock()
_cache: list[dict[str, Any]] | None = None

# ── store ───────────────────────────────────────────────────────────────────
def _load() -> list[dict[str, Any]]:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(STORE.read_text(encoding="utf-8")) if STORE.exists() else []
        except (OSError, ValueError):
            logger.warning("recipes.json unreadable; starting empty")
            _cache = []
    return _cache


def _save() -> None:
    items = _load()
    del items[KEEP:]
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(STORE)


def reset_for_tests() -> None:
    global _cache
    _cache = None


def list_recipes() -> list[dict[str, Any]]:
    with _lock:
        return [dict(r) for r in _load()]


def get(rid: str) -> dict[str, Any] | None:
    with _lock:
        return next((dict(r) for r in _load() if r["id"] == rid), None)


def active() -> dict[str, Any] | None:
    """The recipe being cooked now, if one was touched in the last few hours."""
    now = time.time()
    with _lock:
        for r in _load():
            if r.get("status") == "cooking" and now - r.get("updated", 0) < ACTIVE_FOR_S:
                return dict(r)
    return None


def _find(rid: str) -> dict[str, Any]:
    for r in _load():
        if r["id"] == rid:
            return r
    raise KeyError(rid)


# ── making a recipe ─────────────────────────────────────────────────────────
async def _default_llm(prompt: str, system: str, temperature: float) -> str:
    from server.services.llm import ollama

    return await ollama.complete(prompt, system=system, temperature=temperature)


def _wanted_servings(notes: str) -> int | None:
    m = re.search(r"\b(?:for|serves?|feeds?)\s+(\d{1,2})\b|\b(\d{1,2})\s+(?:people|persons|servings|portions|of\s+us)\b", notes or "", re.I)
    return int(m.group(1) or m.group(2)) if m else None


async def create(request: str, notes: str = "", *, url: str = "", llm: LLM | None = None,
                 finder: Callable[..., Awaitable[dict[str, Any]]] | None = None, start: bool = True) -> dict[str, Any]:
    """Find the recipe (a real recipe page first, see recipe_sources), save it, and start cooking it."""
    request = " ".join(str(request or "").split())[:300]
    if not request and not url:
        raise ValueError("Say what you'd like to cook.")
    found = await (finder or recipe_sources.find)(request, notes or "", url=url, llm=llm or _default_llm)
    now = time.time()
    recipe = {
        "id": uuid.uuid4().hex[:10], "request": request or found["title"], "notes": (notes or "").strip()[:400],
        "title": found["title"], "servings": found.get("servings"), "time": found.get("time") or "",
        "wanted_servings": _wanted_servings(notes or ""),
        "ingredients": [{"text": i, "done": False} for i in found["ingredients"]],
        "steps": found["steps"], "source": found["source"], "alternatives": found.get("alternatives", []),
        "status": "new", "step": 0, "timer": None, "created": now, "updated": now, "cooked": 0,
    }
    with _lock:
        _load().insert(0, recipe)
        _save()
    return cook(recipe["id"]) if start else get(recipe["id"])


async def switch_source(rid: str, url: str, *, llm: LLM | None = None,
                        finder: Callable[..., Awaitable[dict[str, Any]]] | None = None) -> dict[str, Any]:
    """Replace a recipe with another page's version of the dish (one of its alternatives)."""
    old = get(rid)
    if not old:
        raise KeyError(rid)
    new = await create(old["request"], old.get("notes", ""), url=url, llm=llm, finder=finder,
                       start=old.get("status") == "cooking")
    others = [a for a in old.get("alternatives", []) if a["url"] != url]
    if old.get("source", {}).get("url"):
        others.insert(0, {"url": old["source"]["url"], "site": old["source"]["site"], "title": old["title"],
                          "rating": old["source"].get("rating"), "votes": old["source"].get("votes")})
    with _lock:
        r = _find(new["id"])
        r["alternatives"] = others[:4]
        delete_locked(rid)
        return _touch(r)


def source_line(r: dict[str, Any]) -> str:
    """'From RecipeTin Eats (Nagi, 4.9 from 1,204 ratings)' or Luna's own words."""
    src = r.get("source") or {}
    if src.get("how") == "luna" or not src.get("url"):
        return "Written by Luna: no recipe page was found, so amounts and times are her own; check them as you go"
    bits = [b for b in (src.get("author"), f"{src['rating']:g}★ from {src['votes']:,} ratings" if src.get("rating") and src.get("votes") else "") if b]
    how = "" if src.get("how") == "recipe-data" else " (read from the page text)"
    detail = f" ({', '.join(bits)})" if bits else ""
    return f"From {src['site']}{detail}{how}: {src['url']}"


# ── cooking ─────────────────────────────────────────────────────────────────
def _touch(r: dict[str, Any]) -> dict[str, Any]:
    r["updated"] = time.time()
    _save()
    return dict(r)


def cook(rid: str, step: int | None = None) -> dict[str, Any]:
    """Make this the recipe being cooked (any other one is paused where it was)."""
    with _lock:
        r = _find(rid)
        for other in _load():
            if other is not r and other.get("status") == "cooking":
                other["status"] = "paused"
        if r.get("status") == "done":
            r["step"], r["timer"] = 0, None
            for i in r["ingredients"]:
                i["done"] = False
        r["status"] = "cooking"
        if step is not None:
            r["step"] = max(0, min(step, len(r["steps"]) - 1))
        # move it to the top: newest activity first
        items = _load()
        items.remove(r)
        items.insert(0, r)
        return _touch(r)


def move(rid: str, action: str, step: int | None = None) -> dict[str, Any]:
    """next / back / goto (1-based step) / finish / pause."""
    with _lock:
        r = _find(rid)
        last = len(r["steps"]) - 1
        if action == "next":
            if r["step"] >= last:
                r["status"], r["timer"], r["cooked"] = "done", None, r.get("cooked", 0) + 1
            else:
                r["step"] += 1
        elif action == "back":
            r["step"] = max(0, r["step"] - 1)
        elif action == "goto":
            if step is None:
                raise ValueError("Which step?")
            r["step"] = max(0, min(int(step) - 1, last))
        elif action == "finish":
            r["status"], r["timer"], r["cooked"] = "done", None, r.get("cooked", 0) + 1
        elif action == "pause":
            r["status"] = "paused"
        else:
            raise ValueError(f"Unknown action {action!r}")
        if action in ("next", "back", "goto") and r["status"] != "done":
            r["status"] = "cooking"
        return _touch(r)


def tick_ingredient(rid: str, index: int, done: bool | None = None) -> dict[str, Any]:
    with _lock:
        r = _find(rid)
        if not 0 <= index < len(r["ingredients"]):
            raise IndexError("No such ingredient.")
        item = r["ingredients"][index]
        item["done"] = (not item["done"]) if done is None else bool(done)
        return _touch(r)


def timer(rid: str, minutes: float | None = None, *, cancel: bool = False) -> dict[str, Any]:
    """Start a timer for the current step (its own minutes unless given), or cancel it."""
    with _lock:
        r = _find(rid)
        if cancel:
            r["timer"] = None
        else:
            mins = minutes if minutes else r["steps"][r["step"]].get("minutes") or 0
            if not mins or mins <= 0:
                raise ValueError("How many minutes?")
            r["timer"] = {"step": r["step"], "minutes": mins, "ends": time.time() + float(mins) * 60}
        return _touch(r)


def delete(rid: str) -> None:
    with _lock:
        delete_locked(rid)


def delete_locked(rid: str) -> None:
    items = _load()
    items[:] = [r for r in items if r["id"] != rid]
    _save()


# ── what Luna knows while you cook ──────────────────────────────────────────
def prompt_block() -> str:
    r = active()
    if not r:
        return ""
    n = len(r["steps"])
    i = r["step"]
    lines = [
        "## Cooking now",
        f"{_who()} is cooking **{r['title']}** with you"
        + (f" (serves {r['servings']}, {r['time']})" if r.get("servings") and r.get("time") else "")
        + f", on step {i + 1} of {n}. The recipe and the step are on their screen.",
        f"Current step {i + 1}: {r['steps'][i]['text']}",
    ]
    if i + 1 < n:
        lines.append(f"Next, step {i + 2}: {r['steps'][i + 1]['text']}")
    lines.append("Ingredients: " + "; ".join(x["text"] for x in r["ingredients"]))
    lines.append("Source: " + source_line(r))
    if r.get("wanted_servings") and r.get("servings") and r["wanted_servings"] != r["servings"]:
        lines.append(f"The recipe serves {r['servings']}; they're cooking for {r['wanted_servings']}: "
                     f"scale amounts by {r['wanted_servings'] / r['servings']:.2g} when you give them.")
    if r.get("timer") and r["timer"]["ends"] > time.time():
        left = int(r["timer"]["ends"] - time.time())
        lines.append(f"A timer is running: {left // 60} min {left % 60:02d} s left.")
    lines.append("Answer amounts, times and steps from this recipe exactly as written, not from memory; for swaps "
                 "or problems not covered, say it's your suggestion. To move on, go back, "
                 "jump to a step, start a timer or finish, call recipe_control. Don't repeat the whole recipe.")
    return "\n".join(lines)


def _who() -> str:
    try:
        from server.config import settings
        return settings.user_name or "The user"
    except Exception:  # noqa: BLE001
        return "The user"


def summary(r: dict[str, Any], *, full: bool = False) -> str:
    """Tool result: what Luna can say about the recipe."""
    n = len(r["steps"])
    i = r["step"]
    head = f"On screen and saved in Recipes: {r['title']}"
    meta = ", ".join(x for x in (f"serves {r['servings']}" if r.get("servings") else "", r.get("time") or "", f"{n} steps") if x)
    if r.get("status") == "done":
        return f"{r['title']} is finished and stays in Recipes."
    out = [f"{head} ({meta})." if full else f"{r['title']}: step {i + 1} of {n}."]
    if full:
        out.append(source_line(r) + ".")
        out.append("Ingredients: " + "; ".join(x["text"] for x in r["ingredients"]) + ".")
    out.append(f"Step {i + 1}: {r['steps'][i]['text']}")
    if r.get("timer"):
        out.append(f"Timer set: {r['timer']['minutes']:g} min.")
    if full:
        out.append("Tell them the dish and where the recipe is from (or that you wrote it), what they need in a "
                   "sentence or two, then step 1. "
                   "They can say 'next step', 'go back', 'repeat' or 'start the timer'. Don't list every step.")
    return " ".join(out)


async def tool_start(args: dict[str, Any]) -> str:
    dish = str(args.get("dish") or args.get("request") or args.get("query") or "")
    try:
        r = await create(dish, str(args.get("notes") or ""))
    except ValueError as exc:
        return f"error: {exc}"
    return summary(r, full=True)


def tool_control(args: dict[str, Any]) -> str:
    r = active()
    if not r:
        return "No recipe is being cooked right now. Use start_recipe to begin one."
    action = str(args.get("action") or "").lower().strip()
    try:
        if action in ("next", "back", "goto", "finish", "pause"):
            r = move(r["id"], action, args.get("step"))
        elif action == "timer":
            r = timer(r["id"], float(args.get("minutes") or 0) or None)
        elif action == "cancel_timer":
            r = timer(r["id"], cancel=True)
        elif action in ("repeat", "where", ""):
            pass
        else:
            return f"error: unknown action {action!r}"
    except (ValueError, IndexError) as exc:
        return f"error: {exc}"
    return summary(r)
