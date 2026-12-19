"""Finding things in the library, and handing them to Luna.

search()          words (FTS5/BM25) and meaning (nomic-embed vectors) ranked together with reciprocal
                  rank fusion; at most two passages per document so one long file can't crowd out the rest.
context_block()   run on every chat message: passages that clearly answer it go into the prompt as
                  "## From your library", with the document each came from. Weak matches stay out.
tool_search / tool_save   the search_library and save_to_library tools.
embed_pending()   fills in vectors in the background; when the embedding model is away (the PC is off),
                  passages stay word-searchable and are embedded on a later pass.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time

import httpx

from server.config import settings
from server.services.knowledge import store

logger = logging.getLogger(__name__)

RRF_K = 60
STRONG = 0.70            # cosine at which a passage is on-topic by meaning alone (nomic-embed-text)
SUPPORTED = 0.58         # cosine that counts when the passage also shares the message's words
_EMBED_DOWN_FOR = 90     # seconds to stop asking a model that just failed, so chats don't wait on it
_down_until = 0.0
_embed_lock = asyncio.Lock()
_task: asyncio.Task | None = None

# "in my notes", "my documents", "the manual", "what did I save about": the user means the library.
ASKS_LIBRARY = re.compile(
    r"\b(?:my|the)\s+(?:notes?|library|docs?|documents?|files?|manual|handbook|guide|saved\s+\w+|pdfs?|bookmarks?)\b"
    r"|\b(?:i|we)\s+(?:saved|wrote\s+down|noted|kept)\b|\bfrom\s+(?:my\s+)?(?:library|notes?)\b",
    re.IGNORECASE)


def _base_url() -> str:
    from server.services.llm import targets as llm_targets
    return settings.ollama_embed_base_url or llm_targets.ollama_base_url()


async def _embed(texts: list[str], *, quick: bool) -> list[list[float]] | None:
    """Vectors from Ollama, or None. quick=True (a chat turn) gives up fast and backs off for a while."""
    global _down_until
    if quick and time.time() < _down_until:
        return None
    timeout = httpx.Timeout(6.0, connect=1.5) if quick else httpx.Timeout(180.0, connect=5.0)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.post(f"{_base_url()}/api/embed", json={
                "model": settings.ollama_embed_model, "input": texts, "keep_alive": "60m", "options": {"num_gpu": 0}})
            r.raise_for_status()
            vectors = r.json().get("embeddings") or []
        if len(vectors) != len(texts):
            raise ValueError("embedding count mismatch")
        _down_until = 0.0
        return vectors
    except (httpx.HTTPError, ValueError) as e:
        _down_until = time.time() + _EMBED_DOWN_FOR
        logger.info("Library embedding unavailable (%s)", e)
        return None


async def embed_pending(max_batches: int = 200) -> int:
    """Embed passages that don't have vectors yet. Returns how many were done."""
    if _embed_lock.locked():
        return 0
    done = 0
    async with _embed_lock:
        for _ in range(max_batches):
            batch = store.pending_chunks(32)
            if not batch:
                break
            vectors = await _embed([f"search_document: {c['title']} {c['label']}\n{c['text']}" for c in batch], quick=False)
            if vectors is None:
                break
            store.set_vectors([(c["id"], v) for c, v in zip(batch, vectors)])
            done += len(batch)
    if done:
        logger.info("Library: embedded %d passages", done)
    return done


def kick_embedding() -> None:
    """Start embedding new passages in the background, if a loop is running and no pass is under way."""
    global _task
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    if _task is None or _task.done():
        _task = loop.create_task(embed_pending())


async def run_forever(every: int = 600) -> None:
    """Background pass for passages added while the embedding model was away."""
    await asyncio.sleep(30)
    while True:
        try:
            if store.stats()["waiting"]:
                await embed_pending()
        except Exception as e:  # noqa: BLE001 — the loop must outlive one bad pass
            logger.warning("Library embedding pass failed: %s", e)
        await asyncio.sleep(every)


async def search(query: str, shelf_id: str | None = None, k: int = 6, *, quick: bool = False) -> list[dict]:
    """The k best passages: {doc_id, title, shelf, label, text, source, cos, words, score}."""
    query = " ".join((query or "").split())[:1000]
    if not query:
        return []
    words = store.keyword_search(query, shelf_id, 40)
    vector = await _embed([f"search_query: {query}"], quick=True) if store.stats()["passages"] else None
    meaning = store.vector_search(vector[0], shelf_id, 40) if vector else []
    fused: dict[int, float] = {}
    for rank, (cid, _bm25, _n) in enumerate(words):
        fused[cid] = fused.get(cid, 0.0) + 1.0 / (RRF_K + rank)
    for rank, (cid, _cos) in enumerate(meaning):
        fused[cid] = fused.get(cid, 0.0) + 1.0 / (RRF_K + rank)
    cos = dict(meaning)
    shared = {cid: n for cid, _bm25, n in words}
    rows = store.chunks_by_id(sorted(fused, key=fused.get, reverse=True)[:60])
    hits, per_doc = [], {}
    for cid in sorted(rows, key=lambda c: fused[c], reverse=True):
        r = rows[cid]
        if per_doc.get(r["doc_id"], 0) >= 2:
            continue
        per_doc[r["doc_id"]] = per_doc.get(r["doc_id"], 0) + 1
        hits.append({"chunk_id": cid, "doc_id": r["doc_id"], "title": r["title"], "shelf_id": r["shelf_id"],
                     "shelf": r["shelf_name"], "label": r["label"], "text": r["text"], "source": r["source"],
                     "source_type": r["source_type"], "kind": r["kind"], "cos": round(cos.get(cid, 0.0), 3),
                     "words": shared.get(cid, 0), "score": round(fused[cid] * 1000, 2), "semantic": vector is not None})
        if len(hits) >= k:
            break
    return hits


def _relevant(hit: dict, terms: int, explicit: bool) -> bool:
    """Is this passage clearly about the message? Strict unless the user pointed at the library."""
    if hit["semantic"]:
        if hit["cos"] >= STRONG or (hit["cos"] >= SUPPORTED and hit["words"] >= 1):
            return True
        return explicit and hit["cos"] >= SUPPORTED - 0.08
    # No vectors to judge meaning by: only near-complete word matches, or anything when they asked for the library.
    return explicit and hit["words"] >= 1 or (terms >= 2 and hit["words"] >= max(2, round(terms * 0.75)))


def cite(hit: dict) -> str:
    where = f", {hit['label']}" if hit["label"] and hit["label"] != "overview" else ""
    return f"\"{hit['title']}\" ({hit['shelf']}{where})"


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " …"


async def context_block(message: str, *, budget_chars: int = 3600) -> str:
    """Library passages for the system prompt, or "" when nothing clearly answers the message."""
    message = (message or "").strip()
    terms = len(store.query_terms(message))
    explicit = bool(ASKS_LIBRARY.search(message))
    if terms < 2 and not explicit:
        return ""
    if not store.stats()["documents"]:
        return ""
    try:
        hits = await asyncio.wait_for(search(message, k=5, quick=True), timeout=8)
    except asyncio.TimeoutError:
        return ""
    hits = [h for h in hits if _relevant(h, terms, explicit)][:4]
    if not hits:
        return ""
    store.mark_used([h["doc_id"] for h in hits])
    lines = ["## From your library",
             "Passages from documents the user saved. When they answer the message, answer from them and say which "
             "document, by its own title below. If they don't answer it, ignore them; never claim "
             "the library says something it doesn't."]
    used = 0
    for i, h in enumerate(hits, 1):
        body = _clip(h["text"], min(1400, budget_chars - used))
        used += len(body)
        lines.append(f"[{i}] {cite(h)}{' · ' + h['source'] if h['source_type'] == 'url' else ''}\n{body}")
        if used >= budget_chars:
            break
    return "\n\n".join(lines)


# ── Tools ─────────────────────────────────────────────────────────────────────

def overview() -> str:
    s = store.stats()
    if not s["documents"]:
        return ("The library is empty. The user can save files, web links and text to it (say 'save this to my "
                "library'), and notes from the Notes app appear on the Notes shelf.")
    lines = [f"Library: {s['documents']} documents on these shelves:"]
    for sh in store.shelves():
        if sh["documents"]:
            recent = store.documents(sh["id"], limit=5)
            names = ", ".join(f"\"{d['title']}\"" for d in recent)
            more = f" and {sh['documents'] - len(recent)} more" if sh["documents"] > len(recent) else ""
            lines.append(f"- {sh['name']} ({sh['documents']}): {names}{more}")
    if s["waiting"]:
        lines.append(f"({s['waiting']} passages not yet searchable by meaning; word search covers them.)")
    return "\n".join(lines)


async def tool_search(args: dict) -> str:
    query = str(args.get("query") or "").strip()
    shelf_id = None
    if args.get("shelf"):
        try:
            shelf_id = store.resolve_shelf(str(args["shelf"]))
        except store.NotFound as e:
            return f"{e.args[0]}. Shelves: {', '.join(s['name'] for s in store.shelves())}."
    if not query or re.fullmatch(r"(?:what'?s\s+in\s+)?(?:my\s+)?(?:library|everything|all)", query, re.I):
        return overview()
    hits = await search(query, shelf_id, k=6)
    if not hits:
        return f"Nothing in the library matches \"{query}\".\n\n{overview()}"
    store.mark_used([h["doc_id"] for h in hits])
    out = [f"Library results for \"{query}\" (cite the document by name when you use one):"]
    for i, h in enumerate(hits, 1):
        src = f"\n    source: {h['source']}" if h["source_type"] == "url" else ""
        out.append(f"[{i}] {cite(h)}{src}\n{_clip(h['text'], 1200)}")
    return "\n\n".join(out)


async def tool_save(args: dict, db=None, conversation_id: int | None = None) -> str:
    """save_to_library: a link, some text, or the file attached in this chat."""
    from server.services.knowledge import ingest

    try:
        shelf_id = store.resolve_shelf(args.get("shelf"), default="") if args.get("shelf") else ""
    except store.NotFound:
        shelf_id = store.create_shelf(str(args["shelf"]).strip().title())["id"]
    url = str(args.get("url") or "").strip()
    text = str(args.get("text") or "").strip()
    title = str(args.get("title") or "").strip()
    try:
        if url:
            doc = await ingest.add_url(url, shelf_id or "web", title)
        elif text:
            doc = ingest.add_text(text, title, shelf_id or "documents")
        else:
            attachment = _latest_attachment(db, conversation_id)
            if attachment is None:
                return ("Nothing to save: give a link or the text to keep, or attach the file in this chat first.")
            doc = ingest.add_attachment(attachment, shelf_id or "documents")
    except (ValueError, httpx.HTTPError) as e:
        return f"Couldn't save it: {e}"
    shelf_name = store.shelf(doc["shelf_id"])["name"]
    if doc.get("duplicate"):
        return f"\"{doc['title']}\" is already in the library on {shelf_name}."
    pages = f", {doc['pages']} pages" if doc.get("pages") else ""
    return (f"Saved \"{doc['title']}\" to the library on {shelf_name} ({doc['chunks']} passages{pages}). "
            f"Luna can now find it from any chat; it's also in the Library app.")


def _latest_attachment(db, conversation_id: int | None):
    if db is None or not conversation_id:
        return None
    from server.models.database import Attachment
    return (db.query(Attachment).filter(Attachment.conversation_id == conversation_id, Attachment.status == "ready")
            .order_by(Attachment.created_at.desc()).first())
