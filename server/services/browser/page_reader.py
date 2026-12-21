"""Open a web page beside the conversation: "pull up the Wikipedia page on black holes", "open this story".

Articles open in Luna's reader (widgets.js renderPage): title, picture, text, and a link to the original. A website
("open the Python website") opens as itself: inside the panel when it allows that, else live in Luna's own browser
(site_view.py). The text stays with the conversation
(session_state.session_state_block), so "what does it say about cost?" is answered from the page on screen.
"""
from __future__ import annotations

import asyncio
import html as html_lib
import json
import logging
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit

import httpx

logger = logging.getLogger(__name__)

MAX_BYTES = 4 * 2**20
MAX_REDIRECTS = 5
SHOW_CHARS = 9000            # what the reader shows
KEEP_CHARS = 6000            # what stays with the conversation
MIN_TEXT = 200               # less than this and there is nothing to read
HEADERS = {"User-Agent": "Luna/1.0 (personal assistant, opens pages its user asks for)",
           "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5", "Accept-Language": "en-US,en;q=0.8"}


class PageError(Exception):
    """A reason the user can read."""


@dataclass
class Page:
    url: str
    title: str
    site: str
    image: str = ""
    about: str = ""              # the page's own one-line description
    embed: bool = False          # shown as the site itself (it allows that), not read by Luna
    view: str = ""               # shown live in Luna's own browser (site_view.py)
    closed: bool = False         # the site turned Luna away: only what it says about itself is shown
    blocks: list[dict] = field(default_factory=list)      # {"kind": "h" | "p" | "li", "text": …}

    @property
    def text(self) -> str:
        return "\n\n".join(b["text"] for b in self.blocks)


# ── What was asked ────────────────────────────────────────────────────────────

_POLITE = r"^\W*(?:(?:ok|okay|please|now|and|so|hey|luna)[\s,]+)*(?:(?:can|could|will|would)\s+(?:you|u)\s+)?(?:please\s+)?"
_SHOW = (r"(?:(?:pull|bring|open)\s+up|open|show(?:\s+me)?|read(?:\s+me)?|go\s+to|load|"
         r"let'?s\s+(?:discuss|talk\s+about|read|look\s+at)|(?:discuss|talk\s+about))")
_PAGE = r"(?:web\s*page|web\s*site|page|site|article|story|post|blog(?:\s+post)?)"
_URL = r"(?P<url>https?://[^\s<>\"')\]]+|(?:www\.)?(?:[a-z0-9-]+\.)+(?:com|org|net|io|ai|dev|edu|gov|co|in|uk|news|app|me|info|tv)(?:/[^\s<>\"')\]]*)?)"
_END = r"(?:\s+(?:please|now|for\s+me|here|on\s+(?:the\s+)?(?:screen|right|side)|and\s+(?:let'?s\s+)?(?:discuss|talk|read)(?:\s+(?:about\s+)?(?:it|this|that))?))*\s*[.?!]*\s*$"
_WIKI_RE = re.compile(rf"{_POLITE}{_SHOW}\s+(?:the\s+|a\s+)?wiki(?:pedia)?(?:\s+{_PAGE})?\s+(?:on|about|for|of)\s+(?P<topic>.{{2,80}}?){_END}", re.I)
_WIKI_TAIL_RE = re.compile(rf"{_POLITE}{_SHOW}\s+(?:the\s+)?(?P<topic>.{{2,80}}?)(?:'s)?\s+(?:on\s+wikipedia|wiki(?:pedia)?(?:\s+{_PAGE})?){_END}", re.I)
_LINK_RE = re.compile(rf"{_POLITE}(?:{_SHOW}\s+(?:the\s+|this\s+)?(?:{_PAGE}\s*:?\s+)?)?{_URL}{_END}", re.I)
_ABOUT_RE = re.compile(rf"{_POLITE}{_SHOW}\s+(?:the\s+|a\s+|an\s+)?(?:latest\s+|best\s+|official\s+)?{_PAGE}\s+(?:on|about|for|of)\s+(?P<topic>.{{2,100}}?){_END}", re.I)
_SITE = r"(?:(?:official|actual|real|own|main|home)\s+)*(?:web\s*site|web\s*page|site|home\s*page)"
_SITE_OF_RE = re.compile(rf"{_POLITE}{_SHOW}\s+(?:the\s+)?{_SITE}\s+(?:of|for)\s+(?P<topic>.{{2,80}}?){_END}", re.I)
_SITE_TAIL_RE = re.compile(rf"{_POLITE}{_SHOW}\s+(?:the\s+)?(?P<topic>.{{2,60}}?)(?:['’]s)?\s+{_SITE}{_END}", re.I)
# "Oh no, I want their official website": of whatever is on screen.
_SITE_THEIRS_RE = re.compile(rf"^\W*(?:(?:oh|no|nah|ok|okay|please|but|and|so|i\s+mean[t]?|not\s+(?:that|this|wikipedia))[\s,.]+)*"
                             rf"(?:i\s+(?:want(?:ed)?|mean[t]?|need|asked\s+for)\s+(?:to\s+(?:see|open)\s+)?|(?:(?:can|could)\s+you\s+)?{_SHOW}\s+)?"
                             rf"(?:their|its|the(?=\s+(?:official|actual|real)))\s+{_SITE}{_END}", re.I)
_NOT_A_NAME = re.compile(r"^(?:my|your|our|his|her|their|its|this|that|a|an|the|some|any|new|another|same|latest|best)\b|\b(?:wiki(?:pedia)?)\b", re.I)
# Places that write about a company, never its own site.
_NOT_OFFICIAL = re.compile(r"(?:^|\.)(?:wikipedia|wikimedia|wikidata|fandom|britannica|crunchbase|bloomberg|yelp|glassdoor|reddit|quora|medium|tiktok|pinterest|"
                           r"github|imdb|play\.google|apps\.apple|similarweb|trustpilot)\.(?:com|org|co)$", re.I)
_IN_BROWSER = re.compile(r"\b(?:in|on|with|using)\s+(?:my\s+|the\s+)?(?:google\s+)?(?:chrome|edge|firefox|brave|safari|browser|pc|computer|tv)\b|\bnew\s+tab\b", re.I)
# Sites that are nothing without the user's own sign-in: those still open in the browser.
_SIGNED_IN = re.compile(r"(?:^|\.)(?:mail|calendar|drive|docs|sheets|meet|accounts)\.google\.com$|(?:^|\.)(?:gmail|outlook|office|linkedin|facebook|"
                        r"instagram|whatsapp|netflix|youtube|chatgpt|claude|x|twitter|canvas|notion|slack|discord|spotify)\.(?:com|ai|so)$", re.I)


def request(text: str) -> dict | None:
    """{"url": …}, {"wiki": …}, {"site": a name, or "" for what is on screen} or {"search": …} when the message asks
    to see a page here, else None."""
    text = " ".join((text or "").split())
    if not text or len(text) > 400 or _IN_BROWSER.search(text):
        return None
    m = _LINK_RE.match(text)
    if m:
        url = m["url"].rstrip(".,;:!?")
        url = url if url.lower().startswith("http") else f"https://{url}"
        return None if _SIGNED_IN.search(urlsplit(url).hostname or "") else {"url": url}
    m = _WIKI_RE.match(text) or _WIKI_TAIL_RE.match(text)
    if m:
        return {"wiki": m["topic"].strip()}
    if _SITE_THEIRS_RE.match(text):
        return {"site": ""}
    m = _SITE_OF_RE.match(text) or _SITE_TAIL_RE.match(text)
    if m and not _NOT_A_NAME.search(m["topic"]):
        name = m["topic"].strip()
        return None if _SIGNED_IN.search(_squeeze(name) + ".com") else {"site": name}
    m = _ABOUT_RE.match(text)
    return {"search": m["topic"].strip()} if m else None


def _squeeze(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


# ── Getting it ────────────────────────────────────────────────────────────────

def _check_public(url: str) -> None:
    """Only public web addresses: a link in a message must not reach this network's own devices."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise PageError("That isn't a web address I can open.")
    from server.services.access.sandbox import _public_host
    if not _public_host(parts.hostname):
        raise PageError(f"I couldn't open {parts.hostname}: it isn't a public website.")


async def _get(client: httpx.AsyncClient, url: str, headers: dict | None = None) -> tuple[str, str]:
    """(final address, html), checking every hop of a redirect. `headers` receives the answer's headers."""
    for _ in range(MAX_REDIRECTS + 1):
        await asyncio.to_thread(_check_public, url)
        async with client.stream("GET", url, headers=HEADERS) as r:
            if r.is_redirect and r.headers.get("location"):
                url = urljoin(url, r.headers["location"])
                continue
            if r.status_code in (401, 402, 403, 429):
                raise PageError("That site doesn't let me read the page.")
            if r.status_code == 404:
                raise PageError("That page doesn't exist.")
            r.raise_for_status()
            if headers is not None:
                headers.update(r.headers)
            kind = r.headers.get("content-type", "")
            if "html" not in kind and "json" not in kind and "text/plain" not in kind:
                raise PageError("That link isn't a web page I can read here.")
            data = bytearray()
            async for chunk in r.aiter_bytes():
                data += chunk
                if len(data) > MAX_BYTES:
                    break
            return url, bytes(data).decode(r.encoding or "utf-8", errors="replace")
    raise PageError("That link keeps redirecting.")


_DROP = re.compile(r"<(script|style|noscript|svg|nav|header|footer|aside|form|iframe|button|template|figure|table|sup)\b[^>]*>.*?</\1\s*>|<!--.*?-->", re.S | re.I)
_BLOCK = re.compile(r"<(h[1-4]|p|li|blockquote)\b[^>]*>(.*?)</\1\s*>", re.S | re.I)
_JUNK = re.compile(r"\b(?:cookies?|subscribe|sign up|newsletter|all rights reserved|advertisement|privacy policy|log in|follow us|"
                   r"read more|share this|terms of (?:use|service))\b", re.I)


def _plain(fragment: str) -> str:
    return " ".join(html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment)).split()).replace(" ,", ",").replace(" .", ".")


def _meta(page: str, *names: str) -> str:
    for name in names:
        for tag in re.findall(r"<meta\b[^>]*>", page, re.I):
            if re.search(rf"(?:property|name)\s*=\s*[\"']{re.escape(name)}[\"']", tag, re.I):
                m = re.search(r"content\s*=\s*(\"([^\"]*)\"|'([^']*)')", tag, re.I)
                if m:
                    return html_lib.unescape(m.group(2) or m.group(3) or "").strip()
    return ""


def parse(url: str, page: str) -> Page:
    title = _meta(page, "og:title", "twitter:title")
    if not title:
        m = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
        title = _plain(m.group(1)) if m else ""
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    image = urljoin(url, _meta(page, "og:image", "twitter:image")) if _meta(page, "og:image", "twitter:image") else ""
    body = _DROP.sub(" ", page)
    main = max(re.findall(r"<(?:article|main)\b[^>]*>(.*?)</(?:article|main)\s*>", body, re.S | re.I), key=len, default="")
    blocks, used, seen = [], 0, set()
    for source in ([main] if len(_plain(main)) > 600 else []) + [body]:
        for tag, inner in _BLOCK.findall(source):
            text, tag = _plain(inner), tag.lower()
            kind = "h" if tag[0] == "h" else "li" if tag == "li" else "p"
            least = 3 if kind == "h" else 30 if kind == "li" else 40
            if len(text) < least or text in seen or (len(text) < 160 and _JUNK.search(text)):
                continue
            seen.add(text)
            blocks.append({"kind": kind, "text": text[:1500]})
            used += len(text)
            if used > SHOW_CHARS:
                break
        if used >= MIN_TEXT:
            break
    while blocks and blocks[-1]["kind"] == "h":
        blocks.pop()
    return Page(url=url, title=title[:200] or host, site=_meta(page, "og:site_name")[:60] or host,
                image=image if image.startswith("https://") else "", about=" ".join(_meta(page, "og:description", "description").split())[:400],
                blocks=blocks)


async def _msn(client: httpx.AsyncClient, url: str) -> Page | None:
    """MSN pages are empty until their script runs; the story itself is in this address."""
    m = re.search(r"/(?:ar|vi|ss)-([A-Za-z0-9]{6,12})(?:[/?#]|$)", url)
    if not m or not (urlsplit(url).hostname or "").endswith("msn.com"):
        return None
    _, raw = await _get(client, f"https://assets.msn.com/content/view/v2/Detail/en-us/{m.group(1)}")
    data = json.loads(raw)
    page = parse(url, f"<article>{data.get('body', '')}</article>")
    images = data.get("imageResources") or []
    page.title = str(data.get("title") or page.title)[:200]
    page.site = str((data.get("provider") or {}).get("name") or "MSN")[:60]
    if images and str(images[0].get("url", "")).startswith("http"):
        page.image = str(images[0]["url"]).replace("http://", "https://", 1)
    return page


async def open_page(url: str, client: httpx.AsyncClient | None = None) -> Page:
    """Read a page. Raises PageError with a reason the user can hear."""
    parts = urlsplit(url)
    if (parts.hostname or "").endswith("wikipedia.org"):
        # Wikipedia turns away automated readers without contact details, but may be shown inside other pages:
        # the user's own browser opens it.
        topic = parse_qs(parts.query).get("search", [parts.path.rsplit("/", 1)[-1].replace("_", " ")])[0]
        return Page(url=url, title=unquote(topic)[:200] or "Wikipedia", site="Wikipedia", embed=True)
    owns = client is None
    client = client or httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=5.0), follow_redirects=False)
    try:
        page = None
        try:
            page = await _msn(client, url)
        except (PageError, httpx.HTTPError, ValueError, AttributeError) as e:
            logger.info("MSN story not readable directly: %s", type(e).__name__)
        if page is None or len(page.text) < MIN_TEXT:
            page = parse(*await _get(client, url))
    except httpx.HTTPError as e:
        raise PageError("That page didn't load.") from e
    finally:
        if owns:
            await client.aclose()
    if len(page.text) < MIN_TEXT:
        raise PageError(f"{page.site} doesn't let me read that page here.")
    return page


def _may_embed(headers: dict) -> bool:
    """Does the site let itself be shown inside another page?"""
    if headers.get("x-frame-options"):
        return False
    rule = re.search(r"frame-ancestors([^;]*)", headers.get("content-security-policy", ""), re.I)
    return not rule or "*" in rule.group(1).split()


async def open_site(url: str, conversation_id: int | None = None, client: httpx.AsyncClient | None = None) -> Page:
    """A website as itself. Raises PageError."""
    from server.services.browser import site_view

    headers: dict = {}
    owns = client is None
    client = client or httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=5.0), follow_redirects=False)
    try:
        page = await asyncio.to_thread(parse, *await _get(client, url, headers))
    except httpx.HTTPError as e:
        raise PageError("That site didn't load.") from e
    finally:
        if owns:
            await client.aclose()
    if _may_embed(headers):
        page.embed = True
        return page
    try:
        page.view, final, html = await site_view.open_site(page.url, conversation_id)
        seen = await asyncio.to_thread(parse, final, html)       # what its scripts filled in
        seen.view = page.view
        return seen
    except site_view.SiteError as e:
        logger.info("%s isn't shown live: %s", urlsplit(url).hostname, e)
    if len(page.text) < MIN_TEXT:
        page.closed = True
        page.blocks = [{"kind": "p", "text": page.about}] if page.about else []
    return page


def is_site(asked: dict, url: str) -> bool:
    """A whole website (its front page), not an article."""
    return "site" in asked or (bool(asked.get("url")) and urlsplit(url).path in ("", "/"))


def _official(name: str, urls: list[str]) -> str | None:
    """The site that is the thing itself: its address is its name (openai.com) or its initials (mit.edu).
    None rather than a guess: a site that only mentions the name is not theirs."""
    words = re.findall(r"[a-z0-9]+", name.lower())
    whole, initials = "".join(words), "".join(w[0] for w in words if w not in ("of", "the", "and"))
    best, best_score = None, 0
    for url in urls:
        host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
        if not host or _NOT_OFFICIAL.search(host) or _SIGNED_IN.search(host):
            continue
        labels = host.split(".")[:-1]
        score = (4 if whole in labels else 3 if len(initials) > 2 and initials in labels
                 else 2 if any(len(label) > 3 and (label in whole or whole in label) for label in labels) else 0)
        if score > best_score:
            best, best_score = f"https://{urlsplit(url).hostname}/", score
    return best


async def find(asked: dict) -> str:
    """The address for a request(). Raises PageError."""
    if asked.get("url"):
        return asked["url"]
    if asked.get("wiki"):           # goes straight to the article when there is one by that name
        return f"https://en.wikipedia.org/w/index.php?search={quote(asked['wiki'])}&go=Go"
    from server.services.research.web_tools import _extract_reference_urls, web_search
    if "site" in asked:
        for query in (f"{asked['site']} official website", f"{asked['site']} homepage"):     # a search sometimes comes back without addresses
            url = _official(asked["site"], _extract_reference_urls(await web_search(query, max_results=8), limit=8))
            if url:
                return url
        raise PageError(f"I couldn't find the official website of {asked['site']}.")
    found = _extract_reference_urls(await web_search(asked["search"], max_results=5), limit=5)
    found = [u for u in found if not _SIGNED_IN.search(urlsplit(u).hostname or "")]
    if not found:
        raise PageError(f"I couldn't find a page on {asked['search']}.")
    return found[0]


# ── Showing it ────────────────────────────────────────────────────────────────

def opening(page: Page, limit: int = 260) -> str:
    """The first sentence or two, to say out loud."""
    # The page's own description first: the first paragraph is sometimes a teaser for another story.
    first = page.about if len(page.about) > 60 and page.about.endswith((".", "!", "?")) else next((b["text"] for b in page.blocks if b["kind"] == "p" and len(b["text"]) > 60), "")
    first = re.sub(r"\[\s*\w+\s*\]|\([^)]{0,160}\)", "", first)
    said = ""
    for sentence in re.split(r"(?<=[.!?])\s+", " ".join(first.split()).replace(" ,", ",")):
        if said and len(said) + len(sentence) > limit:
            break
        said = f"{said} {sentence}".strip()
    return said[:400]


def widget(page: Page) -> str:
    from server.services.hud import widgets
    return widgets.marker("page", url=page.url, title=page.title, site=page.site, image=page.image, embed=page.embed, blocks=page.blocks,
                          view=page.view)


def answer(page: Page) -> str:
    from server.services.hud import widgets
    if page.closed:
        return (f"**[{page.title}]({page.url})** · {page.site}\n\n{page.site} doesn't let me show its site here. Tap Open original to see it in your browser."
                + widget(page) + widgets.speak(f"This is {page.site}'s official site, but it doesn't let me show it here. Tap open original to see it."))
    if page.view or (page.embed and page.site != "Wikipedia"):
        return (f"**[{page.title}]({page.url})** · {page.site}" + widget(page)
                + widgets.speak(f"Here's {page.site}. What do you want to know about it?"))
    if page.embed:
        return (f"**[{page.title}]({page.url})** · {page.site}" + widget(page)
                + widgets.speak(f"Here's {page.site} on {page.title}. What do you want to know about it?"))
    said = opening(page)
    return (f"**[{page.title}]({page.url})** · {page.site}" + (f"\n\n{said}" if said else "") + widget(page)
            + widgets.speak(f"Here's {page.title}. {said} What do you want to know about it?"))


def remember(db, conversation_id: int, page: Page) -> None:
    """Keep the page's text with the conversation, newest last (one copy per page)."""
    from server.models.database import ConversationArtifact
    db.query(ConversationArtifact).filter(ConversationArtifact.conversation_id == conversation_id,
                                          ConversationArtifact.kind == "page", ConversationArtifact.names == page.url).delete()
    from server.services.conversation.session_state import _turn_number
    db.add(ConversationArtifact(conversation_id=conversation_id, kind="page", names=page.url, title=page.title,
                                turn=_turn_number(db, conversation_id), 
                                content=page.text[:KEEP_CHARS] or "(Luna can't read this page's text; answer from what you know, and say so if unsure.)"))
    db.commit()
