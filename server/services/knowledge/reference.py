"""Reference collections: big offline knowledge (Wikipedia, WikiMed, iFixit, …) served by Kiwix.

Too large to embed whole, so they are searched in three steps on demand:
  1. Kiwix full-text search in each collection (fast, local, word-based);
  2. the candidate articles re-ranked by meaning against the question (title + snippet embeddings);
  3. the best articles opened and cut into passages; the passages most like the question are returned.
Kiwix runs on the server (apps/kiwix, http://127.0.0.1:8098); without it this module reports no collections.
"""
from __future__ import annotations

import asyncio
import html
import logging
import re
import time
from urllib.parse import quote, unquote

import httpx
import numpy as np
from lxml import etree

from server.config import settings
from server.services.files.retrieval import chunk_text

logger = logging.getLogger(__name__)

# What each collection is for, so Luna (and the Library) can say it plainly. Keyed by name prefix.
ABOUT = [
    ("wikipedia_en_medicine", "WikiMed", "health", "Medical Wikipedia: conditions, medicines, anatomy, treatments"),
    ("wikipedia_en_all", "Wikipedia", "general", "Every English Wikipedia article, in full (text only)"),
    ("ifixit", "iFixit", "repair", "Step-by-step repair guides for phones, computers, appliances, cars"),
    ("wikibooks", "Wikibooks", "textbooks", "Open textbooks and manuals, including the Cookbook"),
    ("wikivoyage", "Wikivoyage", "travel", "Travel guides: places, getting around, what to see, safety"),
    ("cooking.stackexchange", "Cooking Q&A", "cooking", "Seasoned Advice: cooking questions answered by cooks"),
    ("archlinux", "Arch Wiki", "linux", "Linux how-tos: system setup, networking, packages, troubleshooting"),
    ("askubuntu.com", "Ask Ubuntu", "linux", "Ubuntu questions answered: installs, drivers, errors"),
    ("unix.stackexchange", "Unix & Linux Q&A", "linux", "Shell, command-line and Linux system questions answered"),
    ("superuser.com", "Super User", "computers", "PC, Windows, hardware and software troubleshooting"),
    ("diy.stackexchange", "Home Improvement Q&A", "repair", "House repairs: plumbing, electrics, walls, heating"),
    ("wiktionary", "Wiktionary", "dictionary", "Definitions, pronunciation, word origins, translations"),
    ("devdocs_en_", "Docs", "code", "Programming reference documentation"),
]
# Programming docs come as one small collection per language; the Library shows them as a single hub.
_DOC_NAMES = {"javascript": "JavaScript", "html": "HTML", "css": "CSS", "dom": "Web APIs (DOM)", "typescript": "TypeScript",
              "sqlite": "SQLite", "postgresql": "PostgreSQL", "node": "Node.js"}
# Translated copies of pages ("NetworkManager (Français)") are left out; Luna answers in English.
_OTHER_LANGUAGE = re.compile(
    r"\((?:Français|Português|Español|Deutsch|Italiano|Русский|日本語|简体中文|正體中文|Polski|Magyar|Čeština|"
    r"Nederlands|Українська|Türkçe|العربية|한국어|Ελληνικά|Suomi|Dansk|Svenska|Български|Indonesia|Tiếng Việt|"
    r"ไทย|Slovenčina|Hrvatski|Српски|Srpski|Română|עברית|فارسی|Lietuvių|Norsk Bokmål|Català|Esperanto|"
    r"Bahasa Indonesia|Português do Brasil|中文（简体）|中文（繁體）)\)\s*$")
_ATOM = "{http://www.w3.org/2005/Atom}"
_STOP = frozenset("the and for are was what when where how why who which with does did this that from have your about "
                  "into can should would could my you there their then than will just do is it in on to of an a me "
                  "get make use using tell show please".split())
_cache: dict = {"at": 0.0, "books": []}


def base_url() -> str:
    return (getattr(settings, "kiwix_url", "") or "http://127.0.0.1:8098").rstrip("/")


def _about(name: str) -> tuple[str, str, str]:
    for prefix, label, topic, desc in ABOUT:
        if name.startswith(prefix):
            if prefix == "devdocs_en_":
                lang = re.sub(r"_\d{4}-\d{2}$", "", name[len(prefix):])
                label = f"{_DOC_NAMES.get(lang, lang.replace('_', ' ').title())} docs"
            return label, topic, desc
    return "", "other", ""


async def collections(force: bool = False) -> list[dict]:
    """The collections Kiwix is serving: {book, name, title, topic, description, articles}. Cached 5 min."""
    if not force and time.time() - _cache["at"] < 300:
        return _cache["books"]
    books: list[dict] = []
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(4.0, connect=1.5)) as client:
            r = await client.get(f"{base_url()}/catalog/v2/entries", params={"count": 200})
            r.raise_for_status()
        root = etree.fromstring(r.content)
        for entry in root.iter(f"{_ATOM}entry"):
            link = next((lk.get("href") for lk in entry.iter(f"{_ATOM}link") if lk.get("type") == "text/html"), "")
            book = unquote(link.rsplit("/", 1)[-1]) if link else ""
            name = entry.findtext(f"{_ATOM}name") or book
            label, topic, desc = _about(book or name)
            books.append({"book": book, "name": name, "title": label or entry.findtext(f"{_ATOM}title") or book,
                          "topic": topic, "description": desc or entry.findtext(f"{_ATOM}summary") or "",
                          "articles": int(entry.findtext(f"{_ATOM}articleCount") or 0)})
    except (httpx.HTTPError, etree.XMLSyntaxError, ValueError) as e:
        logger.info("Reference collections unavailable: %s", e)
        books = []
    books.sort(key=lambda b: -b["articles"])
    _cache.update(at=time.time(), books=books)
    return books


def pick(books: list[dict], wanted: str | None) -> list[dict]:
    """Collections matching what the user or the model named ('medical', 'ifixit', 'wikipedia')."""
    w = (wanted or "").strip().lower()
    if not w:
        return books
    aliases = {"medical": "health", "medicine": "health", "health": "health", "repair": "repair", "fix": "repair",
               "home": "repair", "diy": "repair", "travel": "travel", "cooking": "cooking", "recipes": "textbooks",
               "cookbook": "textbooks", "linux": "linux", "ubuntu": "linux", "encyclopedia": "general",
               "computers": "computers", "computer": "computers", "pc": "computers", "windows": "computers",
               "dictionary": "dictionary", "words": "dictionary", "definition": "dictionary",
               "code": "code", "programming": "code", "docs": "code", "dev docs": "code"}
    topic = aliases.get(w)
    found = [b for b in books if (topic and b["topic"] == topic) or w in b["title"].lower() or w in b["book"].lower()]
    return found or books


async def _kiwix_search(client: httpx.AsyncClient, book: dict, query: str, n: int) -> list[dict]:
    try:
        r = await client.get(f"{base_url()}/search", params={"books.name": book["book"], "pattern": query,
                                                             "format": "xml", "pageLength": n})
        r.raise_for_status()
        root = etree.fromstring(r.content)
    except (httpx.HTTPError, etree.XMLSyntaxError) as e:
        logger.info("Kiwix search in %s failed: %s", book["book"], e)
        return []
    out = []
    for rank, item in enumerate(root.iter("item")):
        title = (item.findtext("title") or "").strip()
        if not title or _OTHER_LANGUAGE.search(title):
            continue
        snippet = re.sub(r"<[^>]+>", "", html.unescape(item.findtext("description") or "")).strip(" .")
        out.append({"book": book["book"], "collection": book["title"], "topic": book["topic"], "title": title,
                    "path": item.findtext("link") or "", "snippet": " ".join(snippet.split())[:500], "rank": rank})
    return out


# Words about the question itself, not the word it's about ("the etymology of the word salary").
_DICTIONARY_META = frozenset("etymology origin origins word words meaning mean means define definition pronounce "
                             "pronunciation pronounced spell spelling spelled synonym synonyms plural".split())


async def _dictionary_entries(client: httpx.AsyncClient, book: dict, terms: set[str]) -> list[dict]:
    """The entries titled exactly with the question's words: Kiwix's word search ranks them below look-alikes."""
    out = []
    for term in sorted(terms - _DICTIONARY_META, key=len, reverse=True)[:2]:
        path = f"/content/{book['book']}/{term}"
        try:
            r = await client.head(f"{base_url()}{quote(path)}", follow_redirects=True)
        except httpx.HTTPError:
            continue
        if r.status_code == 200:
            out.append({"book": book["book"], "collection": book["title"], "topic": book["topic"], "title": term,
                        "path": path, "snippet": "", "rank": 0, "exact": True})
    return out


async def article(path: str) -> dict:
    """One article as readable sections: {title, sections: [(label, text)], path}."""
    from server.services.knowledge.ingest import readable_html

    if not path.startswith("/content/"):
        raise ValueError("Not a reference article")
    async with httpx.AsyncClient(timeout=httpx.Timeout(8.0, connect=1.5), follow_redirects=True) as client:
        r = await client.get(f"{base_url()}{quote(path, safe='/%()_.,-~:')}")
        r.raise_for_status()
    title, sections = readable_html(r.text)
    return {"title": title, "sections": [(label, _tidy(text)) for label, text in sections], "path": path}


def _cos(matrix: np.ndarray, q: np.ndarray) -> np.ndarray:
    return (matrix @ q) / ((np.linalg.norm(matrix, axis=1) * (np.linalg.norm(q) or 1.0)) + 1e-9)


_FOOTNOTE = re.compile(r"\s*\[\s*(?:\d+|[a-z]|citation needed|note \d+)\s*\]")


def _tidy(text: str) -> str:
    """Drop Wikipedia footnote marks ("[ 50 ]", "[citation needed]")."""
    return _FOOTNOTE.sub("", text)


def _from_sentence(text: str) -> str:
    """Passages cut from the middle of a section start mid-sentence; begin at the next sentence instead."""
    if not text or text[0].isupper() or text[0].isdigit() or text[0] in "-•(\"'":
        return text
    m = re.search(r"[.!?]\s+(?=[A-Z0-9(\"'])", text[:400])
    return text[m.end():] if m else text


_samples: dict = {"at": 0.0, "articles": []}
_samples_lock = asyncio.Lock()
# Q&A pages are titled "Question - Site name".
_SITE_SUFFIX = re.compile(r"\s+-\s+(?:[\w&' ]+ Stack Exchange|Super User|Ask Ubuntu|Seasoned Advice[^-]*)$")
# Wiki housekeeping pages, not articles ("Category:…", "Template:…", "Wiktionary:…").
_NAMESPACE = re.compile(r"^(?:Category|Template|Appendix|Wiktionary|Wikipedia|Portal|Help|File|Index|Thesaurus|Rhymes|"
                        r"Reconstruction|Citations|Module|User|Talk)\b\s*:", re.I)


def _hub(book: dict) -> str:
    return "code" if book["topic"] == "code" else book["book"]


def _title_from_path(path: str) -> str:
    tail = unquote(path.rstrip("/").split("/", 3)[-1])
    return tail.rsplit("/", 1)[-1].replace("_", " ").strip() or tail


async def samples(per_book: int = 6, force: bool = False) -> list[dict]:
    """A few real articles from each collection (Kiwix picks them at random), refreshed daily: the outer web
    of the Library's sky. Each is {path, title, hub}; hub is the collection hub it sits around."""
    if not force and _samples["articles"] and time.time() - _samples["at"] < 86400:
        return _samples["articles"]
    async with _samples_lock:                   # one refresh at a time; others wait for it and reuse it
        if not force and _samples["articles"] and time.time() - _samples["at"] < 86400:
            return _samples["articles"]
        return await _fetch_samples(per_book)


async def _fetch_samples(per_book: int) -> list[dict]:
    books = await collections()
    if not books:
        return []
    per = {"code": max(1, per_book * 2 // max(1, sum(b["topic"] == "code" for b in books)))}

    async def one(client: httpx.AsyncClient, book: dict) -> list[dict]:
        want, out = per.get(book["topic"], per_book), []
        for _ in range(want * 4):
            if len(out) >= want:
                break
            try:
                r = await client.get(f"{base_url()}/random", params={"content": book["book"]})
                where = r.headers.get("location", "")
                path = unquote("/" + where.split("/", 3)[-1] if where.startswith("http") else where)
                if not path.startswith("/content/") or any(a["path"] == path for a in out):
                    continue
                page = await client.get(f"{base_url()}{quote(path, safe='/%()_.,-~:')}", follow_redirects=True)
            except httpx.HTTPError:
                break
            m = re.search(r"<title>(.*?)</title>", page.text[:20000], re.S)
            title = _SITE_SUFFIX.sub("", " ".join(html.unescape(m.group(1)).split())) if m else ""
            if (not title or _NAMESPACE.match(title) or (".stackexchange" in book["book"] or ".com_" in book["book"])
                    and title.startswith("User ") or _OTHER_LANGUAGE.search(title)
                    or (book["topic"] == "dictionary" and 'id="English"' not in page.text)):
                continue
            out.append({"path": path, "title": title, "hub": _hub(book)})
        return out

    async with httpx.AsyncClient(timeout=httpx.Timeout(4.0, connect=1.5), follow_redirects=False) as client:
        found = await asyncio.gather(*(one(client, b) for b in books))
    articles = [a for group in found for a in group]
    if articles:
        _samples.update(at=time.time(), articles=articles)
    return articles


async def sky_articles() -> list[dict]:
    """Recently opened reference articles first (marked recent), then the daily samples, as Library points."""
    from server.services.knowledge import store

    hub_of = {b["book"]: _hub(b) for b in await collections()}
    recent = [{"path": r["path"], "title": r["title"], "hub": hub_of[r["book"]], "recent": True}
              for r in store.reference_seen() if r["book"] in hub_of]
    seen = {a["path"] for a in recent}
    return recent + [a for a in await samples() if a["path"] not in seen]


def grouped(books: list[dict]) -> list[dict]:
    """Collections as the Library shows them: the per-language programming docs folded into one hub."""
    docs = [b for b in books if b["topic"] == "code"]
    out = [b for b in books if b["topic"] != "code"]
    if docs:
        names = ", ".join(sorted(b["title"].removesuffix(" docs") for b in docs))
        out.append({"book": "code", "name": "devdocs", "title": "Dev Docs", "topic": "code",
                    "description": f"Programming reference: {names}", "articles": sum(b["articles"] for b in docs)})
    return sorted(out, key=lambda b: -b["articles"])


async def search(query: str, wanted: str | None = None, k: int = 4, *, articles: int = 3) -> list[dict]:
    """The k best passages from the reference collections, each with its article and collection."""
    from server.services.knowledge.search import _embed

    query = " ".join((query or "").split())[:300]
    books = pick(await collections(), wanted)
    if not query or not books:
        return []
    # Kiwix matches words, so it gets the question's key words ("connect wifi terminal"), not the whole sentence.
    keywords = " ".join(w for w in re.findall(r"[\w'-]+", query.lower()) if w not in _STOP and len(w) > 1) or query
    terms = set(re.findall(r"[a-z0-9]{3,}", query.lower())) - _STOP
    async with httpx.AsyncClient(timeout=httpx.Timeout(6.0, connect=1.5)) as client:
        found = await asyncio.gather(*(_kiwix_search(client, b, keywords, 6) for b in books),
                                     *(_dictionary_entries(client, b, terms) for b in books if b["topic"] == "dictionary"))
    candidates: list[dict] = []
    for c in (c for group in found for c in group):
        same = next((x for x in candidates if x["path"] == c["path"]), None)
        if same:
            same["exact"] = same.get("exact") or c.get("exact", False)
        else:
            candidates.append(c)
    if not candidates:
        return []
    overlap = lambda text: sum(1 for t in terms if t in text.lower())  # noqa: E731
    for c in candidates:
        c["words"] = overlap(f"{c['title']} {c['snippet']}") + (3 if c.get("exact") else 0)
    # With many collections, only the 40 best word matches go on to be ranked by meaning.
    candidates = sorted(candidates, key=lambda c: (-c["words"], c["rank"]))[:40]
    # Re-rank the candidate articles by meaning (title + snippet), keeping Kiwix's order as a tiebreak.
    vectors = await _embed([f"search_query: {query}"] + [f"search_document: {c['title']}\n{c['snippet']}" for c in candidates],
                           quick=True)
    semantic = vectors is not None
    if semantic:
        sims = _cos(np.asarray(vectors[1:], dtype=np.float32), np.asarray(vectors[0], dtype=np.float32))
        for c, s in zip(candidates, sims):
            # In a dictionary, the entry for the word asked about ("salary") beats related words ("salarial").
            c["cos"] = float(s) + (0.12 if c.get("exact") else 0.0)
        candidates.sort(key=lambda c: (-c["cos"], c["rank"]))
    else:
        candidates.sort(key=lambda c: (-c["words"], c["rank"]))
    top = candidates[:articles]
    opened = await asyncio.gather(*(article(c["path"]) for c in top), return_exceptions=True)
    passages: list[dict] = []
    for c, art in zip(top, opened):
        if isinstance(art, Exception):
            passages.append({**c, "label": "", "text": c["snippet"]})
            continue
        for label, text in art["sections"]:
            for ch in chunk_text(_tidy(text), label):
                body = _from_sentence(ch.text)
                if len(body) > 80:
                    passages.append({**c, "label": ch.label, "text": body})
    if not passages:
        return []
    for p in passages:
        p["words"] = overlap(f"{p['label']} {p['text']}")
    # Embed only the passages most likely to matter: the most word overlap, plus each article's opening.
    openings = {id(next(p for p in passages if p["path"] == c["path"])) for c in top if any(p["path"] == c["path"] for p in passages)}
    passages = sorted(passages, key=lambda p: (id(p) not in openings, -p["words"]))[:24]
    if semantic:
        try:
            pv = await asyncio.wait_for(
                _embed([f"search_document: {p['title']} {p['label']}\n{p['text']}" for p in passages], quick=False), 25)
        except asyncio.TimeoutError:
            pv = None
        if pv is not None:
            qv = np.asarray(vectors[0], dtype=np.float32)
            for p, s in zip(passages, _cos(np.asarray(pv, dtype=np.float32), qv)):
                p["cos"] = float(s)
    for p in passages:
        # A section headed with a word of the question ("Etymology", "Symptoms", "Side effects") is where the answer is.
        heading = 0.06 if any(t in (p["label"] or "").lower() for t in terms) else 0.0
        p["score"] = (p["cos"] + 0.01 * p["words"] - 0.003 * p["rank"] + heading if "cos" in p
                      else p["words"] - 0.1 * p["rank"] + heading * 10)
    passages.sort(key=lambda p: -p["score"])
    best, per_article = [], {}
    for p in passages:
        if per_article.get(p["path"], 0) >= 2:
            continue
        per_article[p["path"]] = per_article.get(p["path"], 0) + 1
        best.append({"collection": p["collection"], "book": p["book"], "topic": p["topic"], "title": p["title"],
                     "path": p["path"], "label": p["label"], "text": p["text"], "cos": round(p.get("cos", 0.0), 3),
                     "words": p["words"], "semantic": semantic})
        if len(best) >= k:
            break
    return best


async def tool_search(args: dict) -> str:
    """reference_search: look something up in the offline collections and cite the article."""
    query = str(args.get("query") or "").strip()
    books = await collections()
    if not books:
        return "The reference collections aren't available right now (Kiwix isn't running on the server). Use web_search."
    if not query:
        return "Reference collections: " + "; ".join(f"{b['title']} ({b['articles']:,} articles): {b['description']}" for b in books)
    hits = await search(query, args.get("collection"), k=5)
    if not hits:
        names = ", ".join(b["title"] for b in pick(books, args.get("collection")))
        return f"Nothing about \"{query}\" in {names}. Try other words, or web_search."
    out = [f"Reference results for \"{query}\" (answer from these and name the article, e.g. \"according to "
           f"Wikipedia's article on …\"; if they don't answer it, say so and use web_search):"]
    for i, h in enumerate(hits, 1):
        where = f", {h['label']}" if h["label"] else ""
        text = " ".join(h["text"].split())
        out.append(f"[{i}] {h['collection']}: \"{h['title']}\"{where}\n{text[:1300]}")
    return "\n\n".join(out)
