"""One search over everything Luna remembers, and where each memory came from.

search_past_conversations (the agent's tool for "what did we decide about…", "when did I tell you…") used to look
only at old messages. It now searches memories (facts, with how Luna knows them), the journal of your days
(the Library's Journal shelf) and earlier conversations together, and every result says where and when it is
from, so Luna can answer "you told me on 3 Dec" instead of just asserting it.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

_HOW = {"explicit": "you told me", "pattern_mining": "a pattern I noticed in your activity",
        "consolidation": "something you did on several days", "compaction": "summed up from earlier memories"}
_STOP = frozenset("""a an and are as at be but by can could did do does for from had has have how i if in into is it
its me my of on or our so than that the their them then there these they this to too was we were what when where
which who why will with would you your about just any some please tell show find luna remember told said""".split())
_WORD_RE = re.compile(r"[a-z0-9']{3,}")


def when(dt: Optional[datetime], now: Optional[datetime] = None) -> str:
    """'3 Dec' this year, '3 Dec 2025' otherwise."""
    if not dt:
        return ""
    now = now or datetime.utcnow()
    if dt.tzinfo is None and (dt.hour or dt.minute or dt.second):        # stored in UTC; the user's day is local
        dt = dt.replace(tzinfo=timezone.utc).astimezone()
    return f"{dt.day} {dt:%b}" + (f" {dt.year}" if dt.year != now.year else "")


def provenance(fact) -> str:
    """How Luna knows a fact and since when: "you told me on 3 Dec", "you confirmed it on 4 Dec", …"""
    if fact.trust == "confirmed":
        how, at = "you confirmed it", fact.updated_at or fact.created_at
    else:
        how, at = _HOW.get(fact.source or ""), fact.created_at
        if how is None:                     # inferred: say so, or Luna turns it into "you told me"
            return f"not said outright: I inferred it from a conversation{' on ' + when(at) if at else ''}"
    return f"{how} on {when(at)}" if at else how


def _terms(query: str) -> list[str]:
    return [w for w in _WORD_RE.findall((query or "").lower()) if w not in _STOP]


def matching_facts(db: Session, query: str, limit: int = 6) -> list[str]:
    from server.models.database import Fact
    terms = _terms(query)
    if not terms:
        return []
    now = datetime.utcnow()
    scored = []
    for f in db.query(Fact).filter(Fact.is_active.is_(True), Fact.is_private.is_(False),
                                   (Fact.expires_at == None) | (Fact.expires_at > now)):    # noqa: E711
        words = _WORD_RE.findall(f.content.lower())
        hits = sum(1 for t in terms if any(w.startswith(t[: max(4, len(t) - 2)]) for w in words))
        if hits:
            scored.append((hits, f.importance or 0.5, f))
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    return [f"{f.content} ({provenance(f)})" for _, _, f in scored[:limit]]


def matching_journal(query: str, limit: int = 4) -> list[str]:
    from server.services.knowledge import store
    try:
        hits = store.keyword_search(query, shelf_id="journal", limit=limit * 3)
    except Exception:                                   # noqa: BLE001 — the journal is optional
        return []
    chunks = store.chunks_by_id([h[0] for h in hits])
    out, seen = [], set()
    for chunk_id, *_ in hits:
        c = chunks.get(chunk_id)
        if not c or c.get("doc_id") in seen:
            continue
        seen.add(c.get("doc_id"))
        title = c.get("title") or "Journal"
        text = " ".join((c.get("text") or "").split())
        out.append(f"[journal: {title}] {text[:500]}{'…' if len(text) > 500 else ''}")
        if len(out) >= limit:
            break
    return out


def recall(db: Session, query: str, *, exclude_conversation_id: Optional[int] = None,
           days: Optional[int] = None) -> str:
    """Memories, journal entries and earlier conversations matching the query, each with where it came from."""
    from server.services.conversation.session_state import search_past_conversations
    parts = []
    facts = matching_facts(db, query)
    if facts:
        parts.append("What you remember about the user:\n" + "\n".join(f"- {f}" for f in facts))
    journal = matching_journal(query)
    if journal:
        parts.append("From the journal of their days:\n" + "\n".join(journal))
    convs = search_past_conversations(db, query, exclude_conversation_id=exclude_conversation_id, days=days)
    if not convs.startswith(("No earlier conversation", "Give search_past_conversations")) or not parts:
        parts.append("From earlier conversations:\n" + convs)
    return "\n\n".join(parts) + ("\n\nSay where something came from when it helps (\"you told me on 3 Dec\", "
                                 "\"we talked about it on Monday\"); if none of this answers it, say you don't know.")
