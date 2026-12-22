"""Luna tests her own memory: can she still answer questions about the user that she should know?

Once a day, and only right after Luna has learned from a conversation (so the PC's model is already awake;
it is never woken for this), she:
  1. picks up to MAX_FACTS memories she should be able to recall: what you told her or confirmed first, then
     the most important ones;
  2. turns them into the questions you would ask ("What helps me fall asleep?") and the key words a right
     answer must contain, in one model call;
  3. asks herself each question as a real chat, in a temporary chat (nothing learned, nothing refreshed,
     the conversation deleted afterwards), and checks the answer for the key words.

Results are kept in DATA_DIR/memory_selftest.json (last 30 runs) and shown in the Library. A score below
PASS_MARK, or a drop of DROP or more since the last run, is reported to self-health, which files a ticket.
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import httpx
from sqlalchemy.orm import Session

from server.config import DATA_DIR, settings
from server.models.database import Fact

logger = logging.getLogger(__name__)

HISTORY_PATH = DATA_DIR / "memory_selftest.json"
MAX_FACTS = 8
EVERY_HOURS = 20
PASS_MARK = 0.75
DROP = 0.25
KEEP_RUNS = 30

QUESTIONS_SYSTEM = """You write test questions for a personal assistant's memory.
For each numbered fact about the user, write the short question the user would ask to check that the assistant
remembers it, in the user's own voice, with "I", "me" or "my" in it ("What's my name?", "What helps me fall asleep?",
"What am I writing a paper about?"): it asks what the assistant knows about the user, never a general question
("What's the paper about…?" is wrong). The question must not contain the answer, and only this fact may answer it: name
what it is about ("What do I still have to do for my CPT application?", not "What task do I need to complete?").
Leave out a fact that can't be asked about that way, such as one about "someone" or "something" unnamed. Also give 1 to 3 key words from the fact that a correct answer
has to contain (names, places, things: not generic words like "user" or "likes").
Output only a JSON array: [{"n": 1, "q": "...", "keys": ["..."]}]"""


def history(path: Path = HISTORY_PATH) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def due(now: Optional[float] = None, path: Path = HISTORY_PATH) -> bool:
    runs = history(path)
    return not runs or (now or time.time()) - runs[-1].get("ts", 0) >= EVERY_HOURS * 3600


def pick_facts(db: Session, limit: int = MAX_FACTS) -> list[Fact]:
    """Memories Luna should be able to recall: in use, not private, not a passing moment."""
    now = datetime.utcnow()
    rows = (db.query(Fact).filter(Fact.is_active.is_(True), Fact.is_private.is_(False), Fact.superseded_by.is_(None),
                                  Fact.category.notin_(("context", "event", "moment")),
                                  (Fact.memory_type == None) | (Fact.memory_type != "moment"),     # noqa: E711
                                  (Fact.expires_at == None) | (Fact.expires_at > now))             # noqa: E711
            .all())
    rows.sort(key=lambda f: (f.trust == "confirmed" or f.source == "explicit", f.importance or 0.5, f.id), reverse=True)
    return rows[:limit]


def _parse_questions(raw: str, facts: list[Fact]) -> list[dict]:
    m = re.search(r"\[.*\]", raw or "", re.S)
    try:
        items = json.loads(m.group(0)) if m else []
    except ValueError:
        return []
    out = []
    for item in items if isinstance(items, list) else []:
        try:
            fact = facts[int(item["n"]) - 1]
        except (KeyError, ValueError, TypeError, IndexError):
            continue
        q = str(item.get("q") or "").strip()
        keys = [str(k).strip() for k in (item.get("keys") or []) if str(k).strip()][:3]
        keys = [k for k in keys if k.lower() in fact.content.lower()] or keys   # keys should come from the fact
        about_me = re.search(r"\b(?:i|i'm|me|my|mine)\b", q, re.IGNORECASE)
        if q and keys and about_me and not all(k.lower() in q.lower() for k in keys):
            out.append({"fact_id": fact.id, "fact": fact.content, "q": q, "keys": keys})
    return out


def answered(answer: str, keys: list[str]) -> bool:
    """At least half the key words (by their stem) are in the answer."""
    low = (answer or "").lower()
    found = sum(1 for k in keys if all(w[: max(4, len(w) - 2)] in low for w in re.findall(r"[a-z0-9]+", k.lower())))
    return found * 2 >= len(keys)


async def _ask(client: httpx.AsyncClient, question: str) -> tuple[str, Optional[int]]:
    """Ask Luna as the user would, in a temporary chat. Returns her answer and the conversation id."""
    parts, conv_id = [], None
    async with client.stream("POST", "/api/chat/stream", json={"message": question, "temporary": True},
                             headers={"X-Luna-Selftest": "memory"}) as r:
        async for line in r.aiter_lines():
            if not line.startswith("data: "):
                continue
            try:
                event = json.loads(line[6:])
            except ValueError:
                continue
            if event.get("type") == "message_part":
                parts.append(event.get("content") or "")
            elif event.get("type") == "done":
                conv_id = event.get("conversation_id")
    return "".join(parts).strip(), conv_id


def _drop_conversation(db: Session, conv_id: Optional[int]) -> None:
    from server.models.database import Conversation, Message
    if not conv_id:
        return
    conv = db.get(Conversation, conv_id)
    if conv is not None and conv.temporary:
        db.query(Message).filter(Message.conversation_id == conv_id).delete()
        db.delete(conv)
        db.commit()


async def run(db: Session, base_url: Optional[str] = None, path: Path = HISTORY_PATH) -> Optional[dict]:
    """One self-test. Returns the run, or None when there's nothing to test or the model didn't answer."""
    from server.services.llm import ollama
    facts = pick_facts(db)
    if len(facts) < 2:
        return None
    listing = "\n".join(f"{i}. {f.content}" for i, f in enumerate(facts, 1))
    try:
        raw = await ollama.complete(prompt=listing, system=QUESTIONS_SYSTEM, temperature=0.2)
    except Exception as e:                                  # noqa: BLE001 — try again another day
        logger.warning("Memory self-test: couldn't write the questions: %s", e)
        return None
    tests = _parse_questions(raw, facts)
    if not tests:
        return None
    base_url = base_url or f"http://127.0.0.1:{settings.port}"
    async with httpx.AsyncClient(base_url=base_url, timeout=180) as client:
        for t in tests:
            try:
                answer, conv_id = await _ask(client, t["q"])
            except httpx.HTTPError as e:
                answer, conv_id = f"(no answer: {e.__class__.__name__})", None
            _drop_conversation(db, conv_id)
            t["answer"] = answer[:400]
            t["ok"] = answered(answer, t["keys"])
    passed = sum(t["ok"] for t in tests)
    result = {"ts": time.time(), "at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
              "passed": passed, "total": len(tests), "score": round(passed / len(tests), 2), "tests": tests}
    runs = history(path)
    previous = runs[-1]["score"] if runs else None
    runs = (runs + [result])[-KEEP_RUNS:]
    try:
        path.write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as e:
        logger.warning("Memory self-test: couldn't save the result: %s", e)
    logger.info("Memory self-test: %d/%d recalled", passed, len(tests))
    if result["score"] < PASS_MARK or (previous is not None and previous - result["score"] >= DROP):
        _report(result, previous)
    return result


def _report(result: dict, previous: Optional[float]) -> None:
    from server.services.diagnostics import self_health
    missed = [t for t in result["tests"] if not t["ok"]]
    details = "\n\n".join(f"Q: {t['q']}\nExpected (key words): {', '.join(t['keys'])} — memory #{t['fact_id']}\n"
                          f"Luna answered: {t['answer'][:300]}" for t in missed)
    was = f" (was {previous:.0%})" if previous is not None else ""
    self_health.report_problem(
        f"Memory recall test: {result['passed']}/{result['total']} recalled{was}",
        "Luna asked herself questions about the user that her memory should answer, in temporary chats.\n"
        "The ones she got wrong:\n\n" + details + "\n\nCheck memory retrieval (memory_manager.retrieve_relevant), "
        "the profile in the system prompt (memory_manager/profile.py) and whether these memories are still active.",
        source="memory_recall")
