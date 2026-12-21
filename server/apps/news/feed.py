"""News by category, straight from publishers' RSS feeds (BBC, The Guardian, NPR).

Used by the News tab (GET /api/news) and by chat: "what's the news today?" or
"tech news" is answered from these feeds directly, as headline cards with
images plus category buttons, so every headline is real and linked.
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

logger = logging.getLogger("luna.news")

MEDIA = "{http://search.yahoo.com/mrss/}"
CACHE_TTL_S = 600
TOPIC_DAYS = 7              # news on a topic older than this isn't "latest"
HEADERS = {"User-Agent": "Mozilla/5.0 (Luna news reader)", "Accept": "application/rss+xml,application/xml,text/xml,*/*"}


@dataclass(frozen=True)
class Category:
    key: str
    label: str
    feeds: tuple[tuple[str, str], ...]


CATEGORIES: tuple[Category, ...] = (
    Category("top", "Top stories", (
        ("BBC", "https://feeds.bbci.co.uk/news/rss.xml"),
        ("The Guardian", "https://www.theguardian.com/world/rss"),
        ("NPR", "https://feeds.npr.org/1001/rss.xml"),
    )),
    Category("world", "World", (
        ("BBC", "https://feeds.bbci.co.uk/news/world/rss.xml"),
        ("The Guardian", "https://www.theguardian.com/world/rss"),
        ("NPR", "https://feeds.npr.org/1004/rss.xml"),
    )),
    Category("us", "U.S.", (
        ("BBC", "https://feeds.bbci.co.uk/news/world/us_and_canada/rss.xml"),
        ("The Guardian", "https://www.theguardian.com/us-news/rss"),
        ("NPR", "https://feeds.npr.org/1003/rss.xml"),
    )),
    Category("business", "Business", (
        ("BBC", "https://feeds.bbci.co.uk/news/business/rss.xml"),
        ("The Guardian", "https://www.theguardian.com/business/rss"),
        ("NPR", "https://feeds.npr.org/1006/rss.xml"),
    )),
    Category("tech", "Tech", (
        ("BBC", "https://feeds.bbci.co.uk/news/technology/rss.xml"),
        ("The Guardian", "https://www.theguardian.com/technology/rss"),
        ("NPR", "https://feeds.npr.org/1019/rss.xml"),
    )),
    Category("science", "Science", (
        ("BBC", "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml"),
        ("The Guardian", "https://www.theguardian.com/science/rss"),
        ("NPR", "https://feeds.npr.org/1007/rss.xml"),
    )),
    Category("health", "Health", (
        ("BBC", "https://feeds.bbci.co.uk/news/health/rss.xml"),
        ("The Guardian", "https://www.theguardian.com/society/health/rss"),
        ("NPR", "https://feeds.npr.org/1128/rss.xml"),
    )),
    Category("sports", "Sports", (
        ("BBC", "https://feeds.bbci.co.uk/sport/rss.xml"),
        ("The Guardian", "https://www.theguardian.com/sport/rss"),
        ("NPR", "https://feeds.npr.org/1055/rss.xml"),
    )),
    Category("entertainment", "Entertainment", (
        ("BBC", "https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml"),
        ("The Guardian", "https://www.theguardian.com/culture/rss"),
        ("NPR", "https://feeds.npr.org/1008/rss.xml"),
    )),
)
BY_KEY = {c.key: c for c in CATEGORIES}

# Words people use for each category, as in "tech news" or "sports headlines".
_ALIASES = {
    "top": r"top|latest|breaking|today'?s|daily|main|big|general",
    "world": r"world|international|global",
    "us": r"u\.?s\.?|us|american|national|domestic",
    "business": r"business|finance|financial|economy|economic|market|markets|money",
    "tech": r"tech|technology",
    "science": r"science|scientific|climate|environment|space",
    "health": r"health|medical|medicine",
    "sports": r"sports?|football|soccer|nba|nfl",
    "entertainment": r"entertainment|celebrity|celebrities|movies?|film|music|arts?|culture|showbiz",
}
_NEWS_WORD = r"(?:news|headlines?|stories|updates?)"
_CATEGORY_RES = {
    key: re.compile(
        rf"\b(?:{alias})\s+{_NEWS_WORD}\b|\b{_NEWS_WORD}\s+(?:on|in|for|from|about)\s+(?:the\s+)?(?:{alias})\b",
        re.I,
    )
    for key, alias in _ALIASES.items()
}
_GENERAL_RE = re.compile(
    rf"^\s*(?:(?:what'?s|what\s+is|any|give\s+me|show\s+me|tell\s+me|get\s+me|catch\s+me\s+up\s+on)\s+)?"
    rf"(?:the\s+)?(?:latest\s+|today'?s\s+|top\s+|breaking\s+)?{_NEWS_WORD}(?:\s+(?:update|today|now|for\s+today|this\s+morning|tonight))*"
    rf"(?:\s+today)?\s*[?.!]*\s*$",
    re.I,
)


@dataclass
class Story:
    title: str
    link: str
    source: str
    image: str
    summary: str
    published: str          # ISO 8601, UTC; "" when the feed gave no date


_cache: dict[str, tuple[float, list[Story]]] = {}
_locks: dict[str, asyncio.Lock] = {}


def news_category_request(text: str) -> str | None:
    """The category a chat message asks for ("tech news" → "tech", "what's the news today?" → "top"),
    or None when it isn't a plain news request (news *about* something goes to the news-search skill)."""
    text = (text or "").strip()
    if not text or len(text) > 120:
        return None
    for key, pattern in _CATEGORY_RES.items():
        if pattern.search(text) and key != "top":
            return key
    if _CATEGORY_RES["top"].search(text) or _GENERAL_RE.match(text):
        return "top"
    return None


# ── News on any topic ("latest AI news", "news about Tesla") and live TV news ──
# The topic is searched on Bing News' feed, which carries each story's source, time and picture.
_ASK = (r"^\W*(?:(?:hey|ok|okay|luna|so|and|now|please)[\s,]+)*(?:(?:can|could|will|would)\s+(?:you|u)\s+)?(?:please\s+)?"
        r"(?:can\s+i\s+(?:get|see|have)\s+|(?:what'?s|what\s+is|what\s+are|whats|any|is\s+there\s+any|give\s+me|show\s+me|tell\s+me|get\s+me|"
        r"pull\s+up|bring\s+up|put\s+on|find(?:\s+me)?|check|show|get|read(?:\s+me)?|i\s+want(?:\s+to\s+see)?)\s+)?"
        r"(?:(?:the|some|all|me)\s+)*(?:(?:latest|newest|recent|current|today'?s|breaking|top|new)\s+)*(?:the\s+)?")
_END = r"(?:\s+(?:today|now|right\s+now|rn|for\s+today|this\s+(?:morning|week)|tonight|please|luna|update|updates))*\s*[?.!]*\s*$"
_TOPIC_RES = (
    re.compile(_ASK + r"(?:news|headlines)\s+(?:about|on|regarding|from|in|for|of)\s+(?P<topic>.{2,60}?)" + _END, re.I),
    re.compile(_ASK + r"(?P<topic>[^\s].{0,50}?)\s+(?:news|headlines)" + _END, re.I),
)
# Words in front of "news" that aren't a topic, and things of the user's own ("news in my inbox").
_NOT_TOPIC = re.compile(
    r"^(?:good|bad|great|fake|sad|big|old|other|more|any|no|the|this|that|live|daily|main|general|latest|breaking|hacker|bbc|cnn|fox|abc|nbc|cbs|sky|npr)$"
    r"|\b(?:my|your|our|his|her|their|this|that|it|inbox|e-?mails?|article|send|save|open|play|summari[sz]e|write|stop|close|remind|add|create|make|turn|"
    r"screen|monitor|pc|computer|laptop|tv|why|how|when|who|did|does|do|i|is|are|was|were)\b", re.I)
_LIVE_RE = re.compile(
    _ASK.replace("show|get|", "show|get|play|open|turn\\s+on|switch\\s+to|start|stream|watch|")
    + r"(?:(?P<a>abc|sky|al\s?jazeera|nbc|dw|thanthi)\s+)?(?:live\s+(?:(?P<b>abc|sky|al\s?jazeera|nbc|dw|thanthi)\s+)?(?:tv\s+)?news(?:\s+(?:stream|channel|tv|video))?"
    r"|live\s+tv|news\s+(?:live(?:\s+stream)?|channel|live\s?stream)|(?:news\s+)?live\s?stream\s+(?:of\s+|for\s+)?(?:the\s+)?news)"
    r"(?:\s+(?:on|from)\s+(?P<c>abc|sky|al\s?jazeera|nbc|dw|thanthi)(?:\s+news)?)?" + _END, re.I)


def live_request(text: str) -> str | None:
    """The channel for "live news", "pull up live news", "Sky News live", or None when it isn't asking for live TV."""
    from server.apps.deskspace.channels import CHANNELS

    text = " ".join((text or "").split())
    # Spoken requests come as several sentences: "Could you open up the latest news stream? Live news?"
    parts = [p for p in re.split(r"(?<=[.?!])\s+", text) if p]
    if 1 < len(parts) <= 3:
        return next((found for p in parts if (found := live_request(p))), None)
    named = re.match(_ASK + r"(?P<n>abc|sky|al\s?jazeera|nbc|dw|thanthi)\s+(?:news\s+)?live" + _END, text, re.I)
    m = named or (_LIVE_RE.match(text) if len(text) <= 120 else None)
    if not m:
        return None
    said = next((v for v in m.groupdict().values() if v), "")
    key = re.sub(r"\s", "", said.lower())
    return key if key in CHANNELS else next(iter(CHANNELS))


def topic_request(text: str) -> str | None:
    """What a news request is about ("latest AI news" → "AI", "news about Tesla" → "Tesla"), or None when it's a
    plain or category request (news_category_request, unchanged), or not a news request."""
    text = " ".join((text or "").split())
    if not text or len(text) > 120 or news_category_request(text):
        return None
    for pattern in _TOPIC_RES:
        m = pattern.match(text)
        if m:
            topic = re.sub(r"^(?:(?:the|latest|some|live)\s+)+|[\s?.!,]+$", "", m.group("topic").strip(), flags=re.I).strip()
            return topic if topic and len(topic.split()) <= 7 and not _NOT_TOPIC.search(topic) else None
    return None


def _topic_story(item) -> Story | None:
    from urllib.parse import parse_qs, urlsplit

    title = _clean(item.findtext("title") or "")
    link = (item.findtext("link") or "").strip()
    link = parse_qs(urlsplit(link).query).get("url", [link])[0]      # Bing's click counter → the publisher's own page
    if not title or not re.match(r"https?://", link):
        return None
    extra = {el.tag.rsplit("}", 1)[-1]: (el.text or "").strip() for el in item}
    image = extra.get("Image", "").replace("http://", "https://", 1)
    return Story(title=title, link=link, source=_clean(extra.get("Source", "")) or urlsplit(link).netloc.removeprefix("www."),
                 image=f"{image}&w=600&h=340&c=14" if image else "", summary=_clean(item.findtext("description") or "")[:240],
                 published=_bing_time(_published(item)))


def _bing_time(published: str) -> str:
    """Bing writes US Pacific time and calls it GMT, which would make every story 7 or 8 hours too old."""
    from zoneinfo import ZoneInfo

    if not published:
        return ""
    said = datetime.fromisoformat(published).replace(tzinfo=ZoneInfo("America/Los_Angeles")).astimezone(timezone.utc)
    return min(said, datetime.now(timezone.utc)).isoformat()


def _relevant(topic: str, story: Story) -> bool:
    words = [w for w in re.findall(r"\w+", topic.lower()) if w not in ("the", "of", "and", "in", "on", "a", "for")]
    said = f"{story.title} {story.summary}".lower()
    return not words or any(re.search(rf"\b{re.escape(w)}" + (r"\b" if len(w) <= 3 else ""), said) for w in words)


async def get_topic(topic: str, *, limit: int = 12, refresh: bool = False, client: httpx.AsyncClient | None = None) -> list[Story]:
    """The newest stories on a topic. Raises nothing: an unreachable feed is logged and gives the last good set, or []."""
    topic = " ".join(topic.split())[:80]
    key = f"topic:{topic.lower()}"
    cached = _cache.get(key)
    if cached and not refresh and time.time() - cached[0] < CACHE_TTL_S:
        return cached[1][:limit]
    owns = client is None
    client = client or httpx.AsyncClient()

    found: list[Story] = []
    try:
        # With "news" in the search: the bare word brings back unrelated stories.
        r = await client.get("https://www.bing.com/news/search", headers=HEADERS, timeout=10.0, follow_redirects=True,
                             params={"q": f"{topic} news", "format": "rss", "mkt": "en-US", "qft": f'interval="{TOPIC_DAYS}"'})
        r.raise_for_status()
        found = [s for s in map(_topic_story, ET.fromstring(r.content).iter("item")) if s]
    except (httpx.HTTPError, ET.ParseError) as e:
        logger.warning("News on a topic failed: %s", type(e).__name__)
    finally:
        if owns:
            await client.aclose()
    # Only stories that are recent and on the topic; "couldn't find any" beats somebody else's news.
    oldest = datetime.fromtimestamp(time.time() - TOPIC_DAYS * 86400, timezone.utc).isoformat()
    stories = _mix([[s for s in found if s.published >= oldest and _relevant(topic, s)]], 24)
    if stories:
        for old in [k for k, v in _cache.items() if k.startswith("topic:") and time.time() - v[0] > 3600]:
            _cache.pop(old, None)
        _cache[key] = (time.time(), stories)
    elif cached:
        return cached[1][:limit]
    return stories[:limit]


def topic_category(topic: str) -> Category:
    """A topic shown through the same cards, widget and speech as a category."""
    # Speech writes "Ai" and "Nba": short names are capitals, a plain word gets one.
    label = topic.upper() if len(topic) <= 3 else topic if any(ch.isupper() for ch in topic) else topic[:1].upper() + topic[1:]
    return Category(f"topic:{topic}", label, ())


def _clean(text: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return " ".join(text.split())


def _image(item) -> str:
    best, best_width = "", -1
    for tag in ("content", "thumbnail"):
        for el in item.findall(MEDIA + tag):
            url = el.get("url", "")
            if not url.startswith("https://") or (el.get("medium") and el.get("medium") != "image"):
                continue
            width = int(el.get("width") or 0)
            if width > best_width:
                best, best_width = url, width
    if not best:
        enclosure = item.find("enclosure")
        if enclosure is not None and "image" in (enclosure.get("type") or "") and enclosure.get("url", "").startswith("https://"):
            best = enclosure.get("url")
    # BBC thumbnails come at 240px; the same image exists at 480px.
    return re.sub(r"(ichef\.bbci\.co\.uk/(?:ace/standard|news))/240/", r"\1/480/", best)


def _published(item) -> str:
    raw = item.findtext("pubDate") or item.findtext("{http://purl.org/dc/elements/1.1/}date") or ""
    try:
        when = parsedate_to_datetime(raw) if "," in raw or raw[:3].isalpha() else datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return when.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError, IndexError):
        return ""


def parse_feed(source: str, xml_bytes: bytes) -> list[Story]:
    root = ET.fromstring(xml_bytes)
    stories = []
    for item in root.findall(".//item")[:30]:
        title = _clean(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        if len(title) < 12 or not link.startswith("http"):
            continue
        summary = _clean(item.findtext("description") or "")
        stories.append(Story(title=title, link=link, source=source, image=_image(item),
                             summary=summary[:240], published=_published(item)))
    return stories


async def _fetch(client: httpx.AsyncClient, source: str, url: str) -> list[Story]:
    try:
        response = await client.get(url, headers=HEADERS, timeout=10.0, follow_redirects=True)
        response.raise_for_status()
        return parse_feed(source, response.content)
    except (httpx.HTTPError, ET.ParseError) as e:
        logger.warning("News feed %s (%s) failed: %s", source, url, type(e).__name__)
        return []


def _title_key(story: Story) -> str:
    return re.sub(r"[^a-z0-9]+", " ", story.title.lower())[:70]


def _mix(groups: list[list[Story]], limit: int) -> list[Story]:
    """Newest first, but no more than two from one source in a row, and no repeats.

    Each step takes the newest story whose source hasn't just had two in a row;
    only when nothing else is left does a source get a third.
    """
    queues: dict[str, list[Story]] = {}
    for story in sorted((s for g in groups for s in g), key=lambda s: s.published or "", reverse=True):
        queues.setdefault(story.source, []).append(story)
    out, seen, run_source, run = [], set(), None, 0
    while len(out) < limit and any(queues.values()):
        heads = sorted((q[0] for q in queues.values() if q), key=lambda s: s.published or "", reverse=True)
        allowed = [s for s in heads if not (s.source == run_source and run >= 2)] or heads
        story = allowed[0]
        queues[story.source].pop(0)
        if _title_key(story) in seen:
            continue
        seen.add(_title_key(story))
        out.append(story)
        run = run + 1 if story.source == run_source else 1
        run_source = story.source
    return out


async def get_category(key: str, *, limit: int = 30, refresh: bool = False,
                       client: httpx.AsyncClient | None = None) -> list[Story]:
    category = BY_KEY.get(key) or BY_KEY["top"]
    cached = _cache.get(category.key)
    if cached and not refresh and time.time() - cached[0] < CACHE_TTL_S:
        return cached[1][:limit]
    lock = _locks.setdefault(category.key, asyncio.Lock())
    async with lock:
        cached = _cache.get(category.key)
        if cached and not refresh and time.time() - cached[0] < CACHE_TTL_S:
            return cached[1][:limit]
        owns = client is None
        client = client or httpx.AsyncClient()
        try:
            groups = await asyncio.gather(*(_fetch(client, source, url) for source, url in category.feeds))
        finally:
            if owns:
                await client.aclose()
        stories = _mix(list(groups), 40)
        if stories:
            _cache[category.key] = (time.time(), stories)
        elif cached:
            return cached[1][:limit]            # keep showing the last good set
        return stories[:limit]


def ago(published: str, now: datetime | None = None) -> str:
    if not published:
        return ""
    try:
        seconds = ((now or datetime.now(timezone.utc)) - datetime.fromisoformat(published)).total_seconds()
    except ValueError:
        return ""
    if seconds < 3600:
        return f"{max(1, int(seconds // 60))}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    return f"{int(seconds // 86400)}d ago"


SUGGEST_MARKER = "luna-suggest"


def embed_suggestions(text: str, suggestions: list[dict]) -> str:
    """Buttons under a reply (<!--luna-suggest:[{label, message}]-->); tapping one sends its message."""
    if not suggestions:
        return text
    payload = json.dumps(suggestions, ensure_ascii=True, separators=(",", ":")).replace("--", "-\\u002d")
    return f"{text}\n\n<!--{SUGGEST_MARKER}:{payload}-->"


def category_suggestions(current: str) -> list[dict]:
    return [{"label": c.label if c.key != "top" else "Top", "message": f"{c.label if c.key != 'top' else 'Top'} news"}
            for c in CATEGORIES if c.key != current]


def render_answer(key: str, stories: list[Story], now: datetime | None = None, category: Category | None = None) -> str:
    """Chat reply: headline cards with images, more headlines as a list, and category buttons."""
    from server.services.skill_runtime.runner import embed_cards

    category = category or BY_KEY.get(key) or BY_KEY["top"]
    day = (now or datetime.now()).strftime("%A, %B %d").replace(" 0", " ")
    if not stories:
        text = (f"I couldn't find any recent news on {category.label} just now." if category.key.startswith("topic:")
                else f"I couldn't reach the {category.label.lower()} news feeds just now. Try again in a minute.")
        return embed_suggestions(text, category_suggestions(category.key))
    with_images = [s for s in stories if s.image][:6]
    rest = [s for s in stories if s not in with_images][:6]
    lines = [f"**{category.label}** · {day}"]
    if rest:
        lines += ["", "More headlines:"]
        lines += [f"- [{s.title}]({s.link}) · {s.source}" + (f" · {ago(s.published, now)}" if s.published else "") for s in rest]
    cards = [{"title": s.title, "url": s.link, "image": s.image,
              "site": " · ".join(x for x in (s.source, ago(s.published, now)) if x)} for s in with_images]
    text = embed_suggestions(embed_cards("\n".join(lines), cards), category_suggestions(category.key))
    # Clients that can draw it show a live news widget instead (and voice reads three headlines);
    # the cards and list above stay for clients that can't.
    return text + news_widget_marker(category, stories, now) + speak_marker(spoken_headlines(category, stories))


def _marker(name: str, payload) -> str:
    body = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).replace("--", "-\\u002d")
    return f"\n<!--{name}:{body}-->"


def news_widget_marker(category: Category, stories: list[Story], now: datetime | None = None) -> str:
    """<!--luna-news:{...}-->: the headlines for the chat/voice news widget, which keeps itself live via /api/news."""
    items = [{"title": s.title, "link": s.link, "source": s.source, "image": s.image,
              "published": s.published, "ago": ago(s.published, now), "summary": s.summary, "say": story_speech(s)}
             for s in stories[:10]]
    return _marker("luna-news", {
        "category": category.key, "label": category.label,
        "categories": [{"key": c.key, "label": c.label} for c in CATEGORIES],
        "stories": items, "at": int(time.time()),
        # Voice reads them one at a time while the screen follows (voice-only.js): what comes before and after.
        "lead": _lead(category), "end": "That's all of them. Ask me about any one, or say open it.",
    })


def _short(title: str) -> str:             # "Story – Europe live" / "Story | Politics" → "Story"
    return re.split(r"\s+[–—|]\s+", title, maxsplit=1)[0].strip().rstrip(".")


def _lead(category: Category) -> str:
    what = "the top stories" if category.key == "top" else f"the latest {category.label} news" if category.key != "us" else "the latest U.S. news"
    return f"Here are {what}." if category.key == "top" else f"Here's {what}."


def story_speech(story: Story) -> str:
    """One story out loud: the headline, then the first sentence of its summary when that adds something."""
    title = _short(story.title)
    said = f"{title}{'' if title[-1:] in '?!' else '.'}" if not story.source else f"From {story.source}: {title}{'' if title[-1:] in '?!' else '.'}"
    first = re.split(r"(?<=[.!?])\s+", " ".join((story.summary or "").split()))[0]
    words = {w for w in re.findall(r"\w{4,}", first.lower())}
    new = words - set(re.findall(r"\w{4,}", title.lower()))
    whole = first.endswith((".", "!", "?")) and not first.endswith("...")      # feeds cut summaries mid-sentence
    return f"{said} {first}" if whole and 30 <= len(first) <= 260 and len(new) >= 3 else said


def spoken_headlines(category: Category, stories: list[Story], count: int = 3) -> str:
    """What voice mode says instead of reading the whole list."""
    picks = [s for s in stories if s.title][:count]
    if not picks:
        return ""
    said = ". ".join(f"{_short(s.title)}, from {s.source}" if s.source else _short(s.title) for s in picks)
    return f"{_lead(category)} {said}. The rest are on screen."


def speak_marker(text: str) -> str:
    """<!--luna-speak:"..."-->: voice mode says this in place of the reply text."""
    return _marker("luna-speak", text) if text else ""


def stories_json(stories: list[Story]) -> list[dict]:
    return [{**asdict(s), "ago": ago(s.published)} for s in stories]
