"""Where a recipe comes from: real recipe pages first, Luna's own words last.

find(dish) searches the web, reads the best recipe pages, and returns the recipe as the page
publishes it, with its source:

  1. "recipe-data": the page's schema.org Recipe (the JSON-LD block recipe sites publish for
     search engines): ingredients, steps, yield, times, author and rating exactly as written.
  2. "page-text": no such block on any page, so the model pulls the recipe out of the best
     page's text, told to use only what's there.
  3. "luna": nothing found or reachable. The model writes it, and the recipe says so.

Results from video and social sites are skipped; known recipe sites rank first. Other usable
pages are kept as alternatives, so you can switch to another version of the dish.
"""
from __future__ import annotations

import asyncio
import html as htmllib
import json
import logging
import re
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

LLM = Callable[[str, str, float], Awaitable[str]]
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
READ_AT_ONCE = 4                 # pages read in parallel per round
MAX_PAGE_BYTES = 3_000_000

# Sites that publish careful, tested recipes with full recipe data: ranked first.
TRUSTED = (
    "seriouseats.com", "bbcgoodfood.com", "recipetineats.com", "allrecipes.com", "simplyrecipes.com",
    "budgetbytes.com", "kingarthurbaking.com", "bonappetit.com", "epicurious.com", "food52.com",
    "thekitchn.com", "cookieandkate.com", "minimalistbaker.com", "smittenkitchen.com", "foodnetwork.com",
    "indianhealthyrecipes.com", "vegrecipesofindia.com", "hebbarskitchen.com", "loveandlemons.com",
    "bbc.co.uk", "jamieoliver.com", "delish.com", "tasty.co", "sallysbakingaddiction.com",
    "pinchofyum.com", "onceuponachef.com", "nytimes.com", "theguardian.com", "chefkoch.de", "maangchi.com",
    "justonecookbook.com", "thewoksoflife.com", "rainbowplantlife.com", "noracooks.com", "spendwithpennies.com",
)
# Not recipe pages, or nothing a page reader can use.
SKIP = (
    "youtube.com", "youtu.be", "pinterest.", "reddit.com", "facebook.com", "instagram.com", "tiktok.com",
    "x.com", "twitter.com", "quora.com", "amazon.", "wikipedia.org", "grokipedia.", "wikihow.", "yelp.",
    "doordash.", "ubereats.",
)

EXTRACT_PROMPT = """Below is the text of a recipe web page ({url}).
Pull out the recipe for: {dish}
Use ONLY what the page says: same amounts, same steps, same order. Don't add, fix or invent anything.
If the page has no recipe for it, answer {{"none": true}}.
Reply with JSON only:
{{"title": "...", "servings": 4, "time": "45 min", "ingredients": ["..."],
  "steps": [{{"text": "...", "minutes": 0}}]}}
"minutes" is how long that step waits or cooks if the page says so, else 0.

PAGE:
{text}"""

WRITE_PROMPT = """Write a home-cooking recipe for: {dish}
{notes}
Reply with JSON only, no other text:
{{"title": "Dish name", "servings": 4, "time": "45 min",
  "ingredients": ["2 tbsp butter", "1 onion, finely chopped"],
  "steps": [{{"text": "One clear action, with amounts and heat where it matters.", "minutes": 0}}]}}
Rules: 5 to 14 steps, one action each, in cooking order. "minutes" is how long that step waits
or cooks (simmer, bake, rest, marinate), else 0. Ingredients with amounts, in the order they're used."""
SYSTEM = "You are a careful recipe editor. You answer with valid JSON only."


# ── small parsers ───────────────────────────────────────────────────────────
def site_of(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _clean(text: Any, limit: int = 900) -> str:
    text = htmllib.unescape(re.sub(r"<[^>]+>", " ", str(text or "")))
    return " ".join(text.split())[:limit]


_DUR = re.compile(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?", re.I)


def duration(value: Any) -> int:
    """ISO 8601 duration (PT1H30M) → minutes; 0 when absent or unreadable."""
    m = _DUR.fullmatch(str(value or "").strip()) if value else None
    if not m or not any(m.groups()):
        return 0
    d, h, mi = (int(g) if g else 0 for g in m.groups())
    return d * 1440 + h * 60 + mi


def human_time(minutes: int) -> str:
    if not minutes:
        return ""
    h, m = divmod(minutes, 60)
    return f"{h} h {m} min" if h and m else f"{h} h" if h else f"{m} min"


_MIN_RX = re.compile(r"(\d+)(?:\s*(?:-|to|–)\s*(\d+))?\s*(?:min(?:ute)?s?\b|mins?\b)", re.I)
_HOUR_RX = re.compile(r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?)\b", re.I)


def minutes_in(text: str) -> int:
    """A step's wait, from its words: '... simmer for 15-20 minutes' → 20."""
    m = _MIN_RX.search(text)
    if m:
        return int(m.group(2) or m.group(1))
    h = _HOUR_RX.search(text)
    return int(float(h.group(1)) * 60) if h else 0


def _servings(value: Any) -> int | None:
    for v in value if isinstance(value, list) else [value]:
        m = re.search(r"\d+", str(v or ""))
        if m and 0 < int(m.group()) < 200:
            return int(m.group())
    return None


def _steps_from(instructions: Any) -> list[str]:
    """recipeInstructions comes as text, a list of strings, HowToSteps, or HowToSections of steps."""
    out: list[str] = []
    if isinstance(instructions, str):
        parts = re.split(r"\n+|(?<=\.)\s+(?=\d+[.)]\s)", _clean(instructions, 20000) if "<" in instructions else instructions)
        return [p for p in (_clean(re.sub(r"^\d+[.)]\s*", "", x)) for x in parts) if p]
    if isinstance(instructions, dict):
        instructions = [instructions]
    for item in instructions or []:
        if isinstance(item, str):
            out.append(_clean(item))
        elif isinstance(item, dict):
            kinds = item.get("@type")
            kinds = kinds if isinstance(kinds, list) else [kinds]
            if "HowToSection" in kinds or item.get("itemListElement"):
                out += _steps_from(item.get("itemListElement"))
            else:
                out.append(_clean(item.get("text") or item.get("name")))
    return [s for s in out if s]


def _recipe_nodes(data: Any) -> list[dict]:
    """Every schema.org Recipe object in a JSON-LD block (top level, lists, @graph)."""
    found: list[dict] = []
    stack = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, dict):
            kinds = node.get("@type")
            kinds = kinds if isinstance(kinds, list) else [kinds]
            if any(str(k).lower() == "recipe" for k in kinds):
                found.append(node)
            for key in ("@graph", "mainEntity", "itemListElement"):
                if key in node:
                    stack.append(node[key])
    return found


_LD = re.compile(r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.S | re.I)


def from_html(page: str, url: str) -> dict[str, Any] | None:
    """The page's own recipe data, or None when it has none worth using."""
    best = None
    for block in _LD.findall(page):
        try:
            data = json.loads(block.strip())
        except ValueError:
            try:   # some sites leave raw control characters in strings
                data = json.loads(re.sub(r"[\x00-\x1f]+", " ", block.strip()))
            except ValueError:
                continue
        for node in _recipe_nodes(data):
            ingredients = [_clean(i, 200) for i in node.get("recipeIngredient") or node.get("ingredients") or [] if _clean(i)]
            steps = _steps_from(node.get("recipeInstructions"))
            if len(ingredients) < 2 or len(steps) < 2:
                continue
            author = node.get("author")
            if isinstance(author, list):
                author = author[0] if author else None
            author = _clean(author.get("name") if isinstance(author, dict) else author, 80)
            rating = node.get("aggregateRating") if isinstance(node.get("aggregateRating"), dict) else {}
            image = node.get("image")
            if isinstance(image, list):
                image = image[0] if image else ""
            if isinstance(image, dict):
                image = image.get("url", "")
            total = duration(node.get("totalTime")) or duration(node.get("prepTime")) + duration(node.get("cookTime"))
            try:
                stars = round(float(rating.get("ratingValue")), 1) if rating.get("ratingValue") else None
            except (TypeError, ValueError):
                stars = None
            try:
                votes = int(float(rating.get("ratingCount") or rating.get("reviewCount") or 0)) or None
            except (TypeError, ValueError):
                votes = None
            recipe = {
                "title": _clean(node.get("name"), 120) or "Recipe",
                "servings": _servings(node.get("recipeYield")),
                "time": human_time(total),
                "ingredients": ingredients[:60],
                "steps": [{"text": s, "minutes": min(minutes_in(s), 24 * 60)} for s in steps[:40]],
                "source": {"how": "recipe-data", "url": url, "site": site_of(url), "author": author,
                           "rating": stars, "votes": votes, "image": str(image or "")[:500]},
            }
            if not best or len(recipe["steps"]) + len(recipe["ingredients"]) > len(best["steps"]) + len(best["ingredients"]):
                best = recipe
    return best


def page_text(page: str) -> str:
    for tag in ("script", "style", "nav", "header", "footer", "aside", "form", "noscript", "svg"):
        page = re.sub(rf"<{tag}[^>]*>.*?</{tag}>", " ", page, flags=re.S | re.I)
    return _clean(page, 14000)


def parse_llm(raw: str) -> dict[str, Any]:
    """The model's JSON answer → a recipe (without a source). ValueError if it isn't one."""
    text = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.S).strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no recipe in the answer")
    data = json.loads(text[start:end + 1])
    if data.get("none"):
        raise ValueError("the page has no recipe for it")
    title = _clean(data.get("title"), 120)
    ingredients = [_clean(i, 200) for i in data.get("ingredients") or [] if _clean(i)][:60]
    steps = []
    for s in data.get("steps") or []:
        body = _clean(s.get("text") if isinstance(s, dict) else s)
        if not body:
            continue
        try:
            minutes = int(float(s.get("minutes") or 0)) if isinstance(s, dict) else 0
        except (TypeError, ValueError):
            minutes = 0
        steps.append({"text": body, "minutes": max(0, min(minutes or minutes_in(body), 24 * 60))})
    if not title or not steps:
        raise ValueError("the recipe has no title or steps")
    return {"title": title, "servings": _servings(data.get("servings")), "time": _clean(data.get("time"), 40),
            "ingredients": ingredients, "steps": steps[:40]}


# ── search and read ─────────────────────────────────────────────────────────
async def search(query: str, limit: int = 10) -> list[dict[str, str]]:
    """Web results [{title, url, snippet}] (DuckDuckGo via ddgs)."""
    def run() -> list[dict]:
        from ddgs import DDGS
        return list(DDGS().text(query, max_results=limit))
    rows: list[dict] = []
    for attempt in range(2):            # DuckDuckGo sometimes answers a quick repeat search with nothing
        try:
            rows = await asyncio.to_thread(run)
        except Exception as exc:  # noqa: BLE001 — no search means we fall back, not fail
            logger.warning("recipe search failed: %s", exc)
        if rows:
            break
        await asyncio.sleep(1.5)
    return [{"title": r.get("title", ""), "url": r.get("href", ""), "snippet": r.get("body", "")} for r in rows if r.get("href")]


async def fetch(url: str) -> str:
    async with httpx.AsyncClient(timeout=12, follow_redirects=True, headers={"User-Agent": UA, "Accept-Language": "en"}) as c:
        r = await c.get(url)
        r.raise_for_status()
        if "html" not in r.headers.get("content-type", "html"):
            raise ValueError("not a web page")
        return r.text[:MAX_PAGE_BYTES]


def rank(results: list[dict[str, str]], dish: str) -> list[dict[str, str]]:
    words = {w for w in re.findall(r"[a-z]{3,}", dish.lower()) if w not in {"recipe", "the", "and", "with", "how", "make"}}
    seen, out = set(), []
    for r in results:
        site = site_of(r["url"])
        if not r["url"].startswith("http") or any(s in site for s in SKIP) or site in seen:
            continue
        seen.add(site)
        title = r["title"].lower()
        score = (3 if any(site.endswith(t) for t in TRUSTED) else 0) + sum(w in title for w in words) \
            + (1 if "recipe" in title else 0) - (2 if re.search(r"\b(?:best|top)\s+\d+|\d+\s+(?:best|easy)\b|\broundup\b", title) else 0)
        out.append({**r, "score": score})
    return sorted(out, key=lambda r: -r["score"])


def _quality(recipe: dict[str, Any], dish: str) -> float:
    s = recipe["source"]
    words = {w for w in re.findall(r"[a-z]{3,}", dish.lower())} - {"recipe", "the", "and", "with"}
    q = sum(w in recipe["title"].lower() for w in words) * 2.0
    q += 3 if any(s["site"].endswith(t) for t in TRUSTED) else 0
    if s.get("rating") and s.get("votes"):
        q += min(3.0, (s["rating"] - 3.5) * (1 + min(s["votes"], 2000) / 500))
    return q


async def find(dish: str, notes: str = "", *, url: str = "", llm: LLM,
               searcher: Callable[[str], Awaitable[list[dict]]] | None = None,
               fetcher: Callable[[str], Awaitable[str]] | None = None) -> dict[str, Any]:
    """The recipe for the dish with its source, plus alternatives. See the module docstring."""
    searcher = searcher or search
    fetcher = fetcher or fetch
    # Diet words change which recipe is right ("vegan brownies"); servings don't (scaled when cooking).
    diet = " ".join(re.findall(r"\b(?:vegan|vegetarian|gluten[- ]free|dairy[- ]free|keto|low[- ]carb|halal|eggless|nut[- ]free|"
                               r"instant pot|air fryer|slow cooker|oven|no[- ]bake)\b", notes.lower()))
    candidates = [{"title": "", "url": url, "snippet": "", "score": 99}] if url else \
        rank(await searcher(f"{dish} {diet} recipe".replace("  ", " ")), dish)
    if not candidates and not url:     # a second wording before giving up on real recipes
        candidates = rank(await searcher(f"how to make {dish} {diet}".strip()), dish)

    logger.info("recipe %r: %d candidate pages %s", dish, len(candidates), [site_of(c["url"]) for c in candidates[:8]])
    pages: dict[str, str] = {}
    found: list[dict[str, Any]] = []

    async def read(c: dict) -> None:
        try:
            page = await fetcher(c["url"])
        except Exception as exc:  # noqa: BLE001 — blocked or down: try the next page
            logger.warning("recipe page %s unreadable: %s", c["url"], exc)
            return
        pages[c["url"]] = page
        recipe = from_html(page, c["url"])
        if recipe:
            found.append(recipe)

    for i in range(0, min(len(candidates), 8), READ_AT_ONCE):
        await asyncio.gather(*(read(c) for c in candidates[i:i + READ_AT_ONCE]))
        if found:
            break
    if found:
        found.sort(key=lambda r: -_quality(r, dish))
        best = found[0]
        best["alternatives"] = [{"url": r["source"]["url"], "site": r["source"]["site"], "title": r["title"],
                                 "rating": r["source"].get("rating"), "votes": r["source"].get("votes")} for r in found[1:4]]
        best["alternatives"] += [{"url": c["url"], "site": site_of(c["url"]), "title": c["title"], "rating": None, "votes": None}
                                 for c in candidates[:6] if c["url"] not in {best["source"]["url"], *(a["url"] for a in best["alternatives"])}][:max(0, 3 - len(best["alternatives"]))]
        return best

    # No page published recipe data: have the model read the best page that loaded.
    for c in candidates[:4]:
        page = pages.get(c["url"])
        if not page:
            continue
        text = page_text(page)
        if len(text) < 400:
            continue
        try:
            recipe = parse_llm(await llm(EXTRACT_PROMPT.format(url=c["url"], dish=dish, text=text), SYSTEM, 0.1))
        except (ValueError, json.JSONDecodeError) as exc:
            logger.info("no recipe in %s: %s", c["url"], exc)
            continue
        recipe["source"] = {"how": "page-text", "url": c["url"], "site": site_of(c["url"]), "author": "",
                            "rating": None, "votes": None, "image": ""}
        recipe["alternatives"] = [{"url": x["url"], "site": site_of(x["url"]), "title": x["title"], "rating": None, "votes": None}
                                  for x in candidates[:5] if x["url"] != c["url"]][:3]
        return recipe
    if url:
        raise ValueError("That page doesn't have a recipe Luna can read.")

    # Nothing found or reachable: Luna writes it, and the recipe says so.
    logger.warning("recipe %r: no recipe page found (%d candidates, %d read); Luna writes it", dish, len(candidates), len(pages))
    prompt = WRITE_PROMPT.format(dish=dish, notes=f"Notes from the cook: {notes.strip()[:400]}" if notes.strip() else "")
    last: Exception | None = None
    for attempt in range(2):
        try:
            recipe = parse_llm(await llm(prompt + ("\nOnly the JSON object." if attempt else ""), SYSTEM, 0.3 if not attempt else 0.1))
            break
        except (ValueError, json.JSONDecodeError) as exc:
            last = exc
    else:
        raise ValueError(f"Couldn't find or write that recipe: {last}")
    recipe["source"] = {"how": "luna", "url": "", "site": "", "author": "", "rating": None, "votes": None, "image": ""}
    recipe["alternatives"] = []
    return recipe
