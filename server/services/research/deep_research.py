"""Deep research: plan, search and read over two rounds, then write a cited report.

`web_research` does one search and reads the top three pages. This goes further,
the way a person researching a question would:

1. plan   - split the question into a few focused web searches
2. read   - run them, fetch the best new pages (in parallel), keep each as a numbered source
3. gaps   - show the model what was found and ask what is still missing; search for that
4. write  - answer only from the numbered sources, citing [n] after each claim

The reference list is built here from the sources actually fetched, never by the
model, so every URL in the answer is real. Citations to sources that don't exist
are removed.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from typing import Awaitable, Callable
from urllib.parse import urldefrag

logger = logging.getLogger(__name__)

MAX_SOURCES = 10
SOURCE_CHARS = 2500
RESULTS_PER_QUERY = 5
PAGES_PER_QUERY = 2
MAX_PLANNED_QUERIES = 4
MAX_FOLLOW_UP_QUERIES = 2

# Pages that don't fetch as readable text: use their search snippet instead.
_SNIPPET_ONLY = re.compile(r"\.(?:pdf|docx?|pptx?|xlsx?|zip)(?:$|\?)|youtube\.com/|youtu\.be/|tiktok\.com/|instagram\.com/",
                           re.IGNORECASE)

LLM = Callable[[str, str, float], Awaitable[str]]
Search = Callable[[str, int], Awaitable[list[dict]]]
Fetch = Callable[[str], Awaitable[str]]

_PLAN_SYSTEM = ("You plan web research. Reply with a JSON array of search queries and nothing else. "
                "Each query is short and specific, the way you would type it into a search engine.")

_GAP_SYSTEM = ("You check whether research is complete. Reply with a JSON array of up to two more search queries "
               "that would fill the most important gaps, or [] if the sources already answer the question. "
               "JSON only.")

_WRITE_SYSTEM = (
    "You are a careful research analyst. Answer using ONLY the numbered sources you are given. "
    "Put the source number in square brackets after every claim that comes from a source, like [2] or [1][3]. "
    "Never cite a number that isn't in the list. If the sources disagree, say so and cite both sides. "
    "If the sources don't cover part of the question, say plainly that it isn't covered. "
    "Do not invent facts, numbers, dates or URLs, and do not write a reference list: it is added for you."
)


@dataclass
class Source:
    n: int
    url: str
    title: str
    query: str
    text: str
    fetched: bool


# ── default I/O: web search (SearXNG or DuckDuckGo), httpx fetch, Luna's LLM client ────────────

async def _default_search(query: str, limit: int) -> list[dict]:
    def run() -> list[dict]:
        from server.services.research.search_backend import search
        return search(query, limit)

    try:
        raw = await asyncio.to_thread(run)
    except Exception as exc:  # noqa: BLE001 — one failed search shouldn't end the research
        logger.warning("deep_research search failed for %r: %s", query, exc)
        return []
    return [{"title": r.get("title", ""), "url": r.get("href", ""), "snippet": r.get("body", "")} for r in raw]


async def _default_fetch(url: str) -> str:
    from server.services.research.web_tools import web_fetch

    text = await web_fetch(url, max_chars=SOURCE_CHARS + 200)
    if text.startswith("Fetch failed"):
        return ""
    return text.split("\n\n", 1)[1] if text.startswith("Source:") and "\n\n" in text else text


async def _default_llm(prompt: str, system: str, temperature: float) -> str:
    from server.services.llm import ollama

    return await ollama.complete(prompt, system=system, temperature=temperature)


# ── helpers ───────────────────────────────────────────────────────────────────

def _norm_url(url: str) -> str:
    return urldefrag(url.strip())[0].rstrip("/").lower()


def parse_queries(reply: str, limit: int) -> list[str]:
    """The JSON array in a model reply, or the quoted/bulleted lines if it didn't return JSON."""
    reply = re.sub(r"<think>.*?</think>", "", reply or "", flags=re.DOTALL)
    match = re.search(r"\[.*?\]", reply, re.DOTALL)
    queries: list[str] = []
    if match:
        try:
            parsed = json.loads(match.group(0))
            for q in parsed if isinstance(parsed, list) else []:
                if isinstance(q, dict):          # [{"query": "..."}] — a shape some models prefer
                    q = q.get("query") or q.get("q") or q.get("search") or next(iter(q.values()), "")
                if isinstance(q, (str, int, float)) and str(q).strip():
                    queries.append(str(q))
        except ValueError:
            queries = re.findall(r'"([^"]+)"', match.group(0))
    if not queries:
        queries = [re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line).strip(' "')
                   for line in reply.splitlines() if line.strip()]
    clean: list[str] = []
    for q in queries:
        q = " ".join(q.split())
        if 3 <= len(q) <= 200 and q.lower() not in {c.lower() for c in clean}:
            clean.append(q)
    return clean[:limit]


def _source_block(sources: list[Source], chars: int) -> str:
    return "\n\n".join(f"[{s.n}] {s.title}\nURL: {s.url}\n{s.text[:chars]}" for s in sources)


def _clean_citations(answer: str, valid: set[int]) -> tuple[str, list[int]]:
    """Drop [n] citations to sources that don't exist; return the text and the cited numbers in order."""
    cited: list[int] = []

    def keep(m: re.Match) -> str:
        nums = [int(x) for x in re.findall(r"\d+", m.group(0))]
        good = [n for n in nums if n in valid]
        for n in good:
            if n not in cited:
                cited.append(n)
        return "".join(f"[{n}]" for n in good)

    text = re.sub(r"\[\s*\d+(?:\s*[,;]\s*\d+)*\s*\]", keep, answer)
    return re.sub(r"[ \t]+([.,;:])", r"\1", text), cited


# ── the research loop ─────────────────────────────────────────────────────────

class _Collector:
    def __init__(self, search: Search, fetch: Fetch, max_sources: int):
        self.search, self.fetch, self.max_sources = search, fetch, max_sources
        self.sources: list[Source] = []
        self.seen: set[str] = set()
        self.queries_run: list[str] = []

    async def run(self, queries: list[str]) -> None:
        results = await asyncio.gather(*(self.search(q, RESULTS_PER_QUERY) for q in queries))
        picked: list[tuple[str, dict]] = []
        for query, hits in zip(queries, results):
            self.queries_run.append(query)
            taken = 0
            for hit in hits:
                key = _norm_url(hit.get("url", ""))
                if not key.startswith("http") or key in self.seen:
                    continue
                if len(self.sources) + len(picked) >= self.max_sources or taken >= PAGES_PER_QUERY:
                    break
                self.seen.add(key)
                picked.append((query, hit))
                taken += 1
        texts = await asyncio.gather(*(self._read(hit) for _, hit in picked))
        for (query, hit), (text, fetched) in zip(picked, texts):
            if not text.strip():
                continue
            self.sources.append(Source(len(self.sources) + 1, hit["url"], hit.get("title") or hit["url"],
                                       query, text, fetched))

    async def _read(self, hit: dict) -> tuple[str, bool]:
        snippet = " ".join((hit.get("snippet") or "").split())
        if _SNIPPET_ONLY.search(hit.get("url", "")):
            return snippet, False
        try:
            text = await asyncio.wait_for(self.fetch(hit["url"]), 20)
        except Exception:  # noqa: BLE001 — fall back to the search snippet
            text = ""
        text = " ".join((text or "").split())
        if len(text) < 200:                      # blocked, empty, or a cookie wall: the snippet says more
            return snippet, False
        return text[:SOURCE_CHARS], True


async def deep_research(question: str, *, rounds: int = 2, max_sources: int = MAX_SOURCES,
                        llm: LLM | None = None, search: Search | None = None, fetch: Fetch | None = None) -> str:
    """Research a question over up to `rounds` rounds of searching and return a cited report."""
    question = " ".join((question or "").split())
    if not question:
        return "error: deep_research needs a question."
    llm = llm or _default_llm
    collector = _Collector(search or _default_search, fetch or _default_fetch, max_sources)

    # 1. plan
    try:
        plan = await llm(f"Research question: {question}\n\nWrite {MAX_PLANNED_QUERIES - 1} to "
                         f"{MAX_PLANNED_QUERIES} web search queries that together would answer it well.",
                         _PLAN_SYSTEM, 0.2)
        queries = parse_queries(plan, MAX_PLANNED_QUERIES)
    except Exception as exc:  # noqa: BLE001 — research the question as asked
        logger.warning("deep_research planning failed: %s", exc)
        queries = []
    if question.lower() not in {q.lower() for q in queries}:
        queries = [question, *queries][:MAX_PLANNED_QUERIES]

    # 2. read
    await collector.run(queries)

    # 3. fill gaps
    for _ in range(max(0, rounds - 1)):
        if not collector.sources or len(collector.sources) >= max_sources:
            break
        try:
            reply = await llm(f"Research question: {question}\n\nSearches already run: "
                              f"{json.dumps(collector.queries_run)}\n\nWhat the sources say so far:\n"
                              f"{_source_block(collector.sources, 400)}", _GAP_SYSTEM, 0.2)
        except Exception as exc:  # noqa: BLE001 — write up what we have
            logger.warning("deep_research gap check failed: %s", exc)
            break
        ran = {q.lower() for q in collector.queries_run}
        follow_ups = [q for q in parse_queries(reply, MAX_FOLLOW_UP_QUERIES) if q.lower() not in ran]
        if not follow_ups:
            break
        await collector.run(follow_ups)

    sources = collector.sources
    if not sources:
        return (f"I couldn't find usable sources for “{question}”. Searched: "
                + "; ".join(collector.queries_run) + ".")

    # 4. write
    answer = await llm(
        f"Question: {question}\n\nSources:\n\n{_source_block(sources, SOURCE_CHARS)}\n\n"
        "Write the answer in this shape, without numbering the parts:\n"
        "First a direct answer in two or three sentences, with no heading.\n"
        "Then a line **Key findings** followed by bullet points, each with citations.\n"
        "Then a line **Caveats** followed by where sources disagree, are old, or don't cover the question.\n"
        "Cite with [n] after every sourced claim.",
        _WRITE_SYSTEM, 0.3)
    answer = re.sub(r"<think>.*?</think>", "", answer or "", flags=re.DOTALL).strip()
    # Small models often number the parts anyway ("1. The answer…", "2. **Key findings**:"); drop that.
    answer = re.sub(r"(?m)^[ \t]*[1-3][.)][ \t]+(?=\*\*|[A-Z])", "", answer)
    answer = re.split(r"\n\s*(?:#+\s*)?\**(?:references|sources)\**\s*:?\s*\n", answer, flags=re.IGNORECASE)[0].rstrip()
    answer, cited = _clean_citations(answer, {s.n for s in sources})

    listed = [s for s in sources if s.n in cited] or sources
    refs = "\n".join(f"[{s.n}] {s.title} - {s.url}" + ("" if s.fetched else " (search snippet only)") for s in listed)
    footer = (f"\n\nResearched with {len(collector.queries_run)} searches; read {sum(s.fetched for s in sources)} "
              f"of {len(sources)} sources in full.")
    logger.info("deep_research %r: %d queries, %d sources, %d cited", question, len(collector.queries_run),
                len(sources), len(cited))
    return f"{answer}\n\nReferences:\n{refs}{footer}"
