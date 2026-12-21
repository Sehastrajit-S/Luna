"""MemoryManager: SQLite facts, ChromaDB vector search, conversation context."""
import asyncio
import json as _json
import logging
import re as _re
from datetime import datetime, timedelta, timezone
from typing import Optional

import chromadb
from chromadb.config import Settings as ChromaSettings
from sqlalchemy.orm import Session

from server.config import settings
from server.models.database import Conversation, Fact, Message
from server.services.llm import ollama
from server.services.memory_manager import trust as _trust

logger = logging.getLogger(__name__)

_FORGET_STOPWORDS = frozenset({
    "the", "and", "you", "your", "know", "about", "everything", "anything", "all", "that", "this", "what",
    "forget", "remember", "memory", "memories", "please", "user", "user's", "luna", "my", "mine", "stuff",
    "things", "info", "information", "details", "delete", "erase", "remove", "wipe", "from",
    # Never expand a forget to every fact sharing a day or month name.
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "january", "february",
    "march", "april", "may", "june", "july", "august", "september", "october", "november", "december",
})


# ── Memory quality rules ──────────────────────────────────────────────────────

# Default importance by category, used when nothing better is known. Facts saved
# before importance was extracted all carry the old flat default (0.5).
_CATEGORY_IMPORTANCE = {"personal": 0.8, "relationship": 0.8, "health": 0.75, "goal": 0.6}
_LEGACY_IMPORTANCE = 0.5

# How fast a memory's recency score fades, per day. Who you are and who is in
# your life don't go stale; what happened last week does.
_RECENCY_DECAY = {"personal": 0.0, "relationship": 0.0, "health": 0.005,
                  "preference": 0.01, "behavior": 0.01, "goal": 0.05}
_DEFAULT_DECAY = 0.15
# Categories the memory limit never retires (they don't decay either).
_NEVER_RETIRED = frozenset({"personal", "relationship"})

# Near neighbours worth comparing for duplicates. Embedding distance alone can't
# tell a duplicate from a change ("lives in Porto" vs "lives in Lisbon" sit as close
# as two paraphrases), so a close neighbour is only merged by the word rule below;
# paraphrases are left to the background LLM check.
DUPLICATE_DISTANCE = 0.2

# Episodes ("moments"): what the user did, kept briefly; habits come from repeats (consolidate()).
MOMENT_DAYS = 2
MOMENT_IMPORTANCE = 0.3
HABIT_LOOKBACK_DAYS = 21
HABIT_MIN_DAYS = 3                 # on this many different days before a moment becomes a habit
# Recall strengthens a memory (bumps its recency), at most this often per fact.
RECALL_BUMP_EVERY = timedelta(days=1)

_FILLER = frozenset({
    "user", "a", "an", "the", "is", "are", "was", "were", "be", "been", "has", "have", "had", "of", "to",
    "in", "on", "at", "and", "for", "with", "named", "called", "their", "they", "them", "who", "which",
    "that", "as", "by", "s",
})
_NEGATION = frozenset({
    "not", "no", "never", "dont", "doesnt", "didnt", "isnt", "wasnt", "arent", "cant", "cannot", "wont",
    "longer", "anymore", "stopped", "quit", "former", "formerly", "ex", "used", "without", "but", "hate",
    "hates", "dislike", "dislikes",
})


def effective_importance(category: str | None, importance: float | None) -> float:
    """A fact's importance, with untouched legacy defaults raised for core categories."""
    if importance is None or importance == _LEGACY_IMPORTANCE:
        return max(_LEGACY_IMPORTANCE, _CATEGORY_IMPORTANCE.get(category or "", _LEGACY_IMPORTANCE))
    return float(importance)


def recency_score(category: str | None, age_days: float) -> float:
    rate = _RECENCY_DECAY.get(category or "", _DEFAULT_DECAY)
    return 1.0 / (1.0 + max(0.0, age_days) * rate)


def _fact_words(text: str) -> list[str]:
    """The words that carry a fact's meaning, in order, lightly normalised."""
    text = (text or "").lower().replace("’", "'").replace("'s ", " ").replace("'", "")
    words = []
    for w in _re.findall(r"[a-z0-9]+", text):
        if w in _FILLER:
            continue
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        words.append(w)
    return words


def fact_relation(new: str, old: str) -> str | None:
    """How a new fact relates to an existing one, judged only on safe cases:

    "same"    — the new fact says nothing the old one doesn't (equal, or the old is
                the new one with more detail added at the end)
    "refines" — the new fact is the old one with more detail added at the end
    None      — anything else, including any added negation ("no longer", "not"),
                which may be a change of fact and needs the contradiction check.
    """
    a, b = _fact_words(new), _fact_words(old)
    if not a or not b:
        return None
    if a == b or (set(a) == set(b) and len(a) == len(b)):
        return "same"
    shorter, longer = (a, b) if len(a) < len(b) else (b, a)
    # A one-word stem ("dog") is too thin to tell "has a dog" from "dog walker is Sam".
    if len(shorter) < 2 or longer[:len(shorter)] != shorter or set(longer[len(shorter):]) & _NEGATION:
        return None
    return "same" if shorter is a else "refines"


# ── Keyword recall and shared-name links ──────────────────────────────────────

REL_RELATED = "related_to"

# Question words carry no meaning to match on.
_QUERY_STOPWORDS = frozenset({
    "what", "when", "where", "who", "whom", "whose", "how", "why", "which", "do", "does", "did", "my", "me",
    "i", "im", "you", "your", "tell", "about", "know", "remember", "can", "could", "would", "should", "there",
    "any", "some", "again", "it", "its", "this", "that", "please", "luna", "much", "many", "get", "got",
    "like", "want", "need", "should", "will", "just", "still", "now", "today", "yesterday", "tomorrow",
})
_ENTITY_STOPWORDS = frozenset({
    "user", "the", "this", "that", "they", "she", "he", "his", "her", "their", "luna", "it", "and", "but",
    "when", "what", "who", "how", "also", "there", "then", "yes", "not", "every", "each", "some",
    "today", "tonight", "tomorrow", "yesterday", "morning", "evening", "week", "weekend", "month", "year",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "january", "february",
    "march", "april", "may", "june", "july", "august", "september", "october", "november", "december",
})


def _query_terms(query: str) -> list[str]:
    return list(dict.fromkeys(w for w in _fact_words(query) if w not in _QUERY_STOPWORDS and len(w) > 1))


def _is_strong_term(term: str, query: str) -> bool:
    """Numbers and names (capitalised in the question) identify a memory on their own."""
    if any(c.isdigit() for c in term):
        return True
    return bool(_re.search(rf"\b{_re.escape(term[:1].upper() + term[1:])}", query))


def fact_entities(text: str) -> set[str]:
    """Names a fact mentions: capitalised words that aren't sentence glue or dates."""
    return {w.lower() for w in _re.findall(r"\b[A-Z][a-zA-Z]{2,}\b", text or "")
            if w.lower() not in _ENTITY_STOPWORDS}


# ── Clock facts and relative dates ────────────────────────────────────────────

_WEEKDAYS = "monday|tuesday|wednesday|thursday|friday|saturday|sunday"
_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
# "Today is Wednesday", "The current time is 10:34 AM", "User asked for today's date":
# true for a moment, wrong forever after. Luna reads the clock; memory must not.
_CLOCK_FACT_RE = _re.compile(
    rf"^\s*(?:"
    rf"(?:today|tonight|now)\s+is\b"
    rf"|it\s+is\s+(?:now\s+|currently\s+)?(?:{_WEEKDAYS}|{_MONTHS}|\d)"
    rf"|it'?s\s+(?:now\s+|currently\s+)?(?:{_WEEKDAYS}|{_MONTHS}|\d{{1,2}}(?::\d{{2}})?\s*(?:am|pm)\b)"
    rf"|the\s+(?:current\s+|present\s+)?(?:date|time|day|year|month)(?:\s+today)?\s+is\b"
    rf"|(?:the\s+)?current\s+(?:date|time|day)\b"
    rf"|(?:the\s+)?date\s+today\s+is\b"
    rf"|(?:the\s+)?user\s+(?:asked|wanted\s+to\s+know|wants\s+to\s+know)\s+(?:for\s+|about\s+|what\s+)?"
    rf"(?:the\s+|today'?s\s+)?(?:current\s+)?(?:date|time|day)\b"
    rf")",
    _re.IGNORECASE,
)
_RELATIVE_DAY_RE = _re.compile(
    r"\b(?:(for|on|until|by|since|from|before|after)\s+)?(today|tonight|tomorrow|yesterday)('s)?\b",
    _re.IGNORECASE,
)


def is_clock_fact(content: str) -> bool:
    """True for a 'fact' that only states the current date, day or time."""
    return bool(_CLOCK_FACT_RE.match(content or ""))


def anchor_relative_dates(content: str, now: datetime | None = None) -> str:
    """'meeting at 9 am today' -> 'meeting at 9 am on Wednesday, September 23, 2026'.

    A memory is read on later days, when "today" means another day.
    """
    now = now or datetime.now()

    def replace(m: "_re.Match[str]") -> str:
        prep, word, possessive = m.group(1), m.group(2).lower(), m.group(3)
        day = now + timedelta(days={"tomorrow": 1, "yesterday": -1}.get(word, 0))
        label = f"{day:%A}, {day:%B} {day.day}, {day.year}"
        if possessive:
            return f"{prep + ' ' if prep else ''}{label}'s"
        if prep:
            return f"{prep} {label}"
        return f"on the night of {label}" if word == "tonight" else f"on {label}"

    return _RELATIVE_DAY_RE.sub(replace, content or "")


def _memory_score(relevance: float, recency: float, importance: float) -> float:
    """Relevance decides; recency and importance adjust it by up to 30%.

    Real embeddings put most facts in a narrow similarity band, so additive
    bonuses let core facts ("User's name is ...") outrank the fact the question
    is about. As a multiplier they only break near-ties.
    """
    return relevance * (0.7 + 0.3 * (0.6 * recency + 0.4 * importance))


def _as_timestamp(value: datetime | None) -> float | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.timestamp()


class MemoryManager:
    def __init__(self, db: Session):
        self.db = db
        self._client: Optional[chromadb.PersistentClient] = None
        self._collection = None

    def _get_collection(self):
        if self._collection is None:
            self._client = chromadb.PersistentClient(
                path=settings.chroma_path,
                settings=ChromaSettings(anonymized_telemetry=False),
            )
            # Scope the collection name by embedding provider so switching
            # providers (different embedding dimensions) can never collide
            # with an existing collection again — "luna_memories" stays the
            # default/Ollama collection so existing history is untouched.
            provider = settings.embedding_provider.strip().lower()
            name = "luna_memories" if provider != "openai-compatible" else "luna_memories_openai"
            self._collection = self._client.get_or_create_collection(
                name=name,
                metadata={"hnsw:space": "cosine"},
            )
        return self._collection

    async def _embed(self, text: str) -> list[float]:
        return await ollama.embed(text)

    async def store_fact(
        self,
        content: str,
        category: str,
        conversation_id: Optional[int] = None,
        confidence: float = 1.0,
        importance: Optional[float] = None,
        source: str = "inferred",
        expires_at=None,
        is_private: bool = False,
        memory_type: str = "long",
        expires_in_days: Optional[float] = None,
        trust: Optional[str] = None,
    ) -> int:
        """Save a memory, or strengthen the one it repeats. trust (see trust.py) makes a new fact wait, inactive,
        until it is confirmed or backed up; a repeat of a waiting fact can promote it."""
        content = " ".join((content or "").split())
        if is_clock_fact(content):
            logger.info("Not saving a statement of the current date or time as a memory: %r", content)
            return 0
        if source != "explicit" and _trust.is_chatter(content):
            logger.info("Chat, not a fact about the user: %r", content)
            return 0
        content = anchor_relative_dates(content)
        try:
            from server.services.media.music_taste import put_right
            content = put_right(content)
        except Exception as e:                      # noqa: BLE001 — the memory is still worth keeping as it was heard
            logger.warning("Could not compare a favourite with the songs played: %s", e)
        if importance is None:
            importance = _CATEGORY_IMPORTANCE.get(category, _LEGACY_IMPORTANCE)
        importance = min(1.0, max(0.0, float(importance)))
        if memory_type == "moment":
            # An episode, not a fact: what happened ("had pasta for dinner"), kept a couple of days for "what
            # did I eat tonight", and turned into a habit only by the nightly consolidation if it repeats.
            importance = min(importance, MOMENT_IMPORTANCE)
            expires_at = expires_at or datetime.utcnow() + timedelta(days=MOMENT_DAYS)
        if expires_at is None:
            if expires_in_days is not None:
                expires_at = datetime.utcnow() + timedelta(days=expires_in_days)
            elif memory_type == "persistent":
                expires_at = datetime.utcnow() + timedelta(days=3)
            elif memory_type == "short":
                expires_at = datetime.utcnow() + timedelta(days=30)

        self._expire_stale_facts()

        embedding: list[float] = []
        try:
            embedding = await self._embed(content) or []
        except Exception as e:                      # still save the fact; recall falls back to SQL
            logger.warning("Could not embed new fact: %s", e)

        match, relation = self._find_duplicate(content, category, embedding)
        if match is not None and match.trust in _trust.PENDING:
            if trust is None or _trust.backs_up(match, conversation_id, datetime.utcnow(), source == "explicit"):
                if source == "explicit":
                    match.source = "explicit"
                if relation == "refines":
                    match.content = content
                self._promote(match, embedding if relation == "refines" else None)
            else:
                match.updated_at = datetime.utcnow()
                self.db.commit()
            return match.id
        if match is not None:
            self._reinforce(match, importance)
            if relation == "refines":
                # Same fact with more detail: keep one row, holding the fuller wording.
                match.content = content
                self.db.commit()
                self._index_fact(match, embedding)
                try:
                    self.link_related(match)        # the fuller wording may name someone new
                except Exception as e:
                    logger.warning("Could not link fact %d to related facts: %s", match.id, e)
            else:
                self.db.commit()
            return match.id

        waiting = trust in _trust.PENDING
        fact = Fact(
            category=category,
            content=content,
            confidence=confidence,
            importance=importance,
            source=source,
            expires_at=_trust.wait_until(datetime.utcnow()) if waiting else expires_at,
            is_private=is_private,
            source_conversation_id=conversation_id,
            memory_type=memory_type,
            trust=trust,
            is_active=not waiting,
        )
        self.db.add(fact)
        self.db.commit()
        self.db.refresh(fact)
        self._index_fact(fact, embedding)
        if waiting:
            logger.info("Holding %s memory until it's backed up: %r", trust, content)
            return fact.id
        self._fill_slot(fact, conversation_id)
        try:
            self.link_related(fact)
        except Exception as e:                      # links help recall; saving must not depend on them
            logger.warning("Could not link fact %d to related facts: %s", fact.id, e)

        if embedding:
            try:
                asyncio.create_task(
                    self._bg_llm_contradiction_check(fact.id, content, category, conversation_id, embedding)
                )
            except RuntimeError as e:
                logger.debug("Could not schedule contradiction check: %s", e)

        return fact.id

    def _promote(self, fact: Fact, embedding: Optional[list[float]] = None, confirmed: bool = False) -> None:
        """A waiting fact was backed up (said again, or the user said yes): it becomes a memory Luna uses."""
        now = datetime.utcnow()
        fact.trust = _trust.CONFIRMED if confirmed else None
        if confirmed:
            fact.review = None                      # off the "Luna isn't sure" list
        fact.is_active = True
        fact.expires_at = _trust.lasting_expiry(fact.memory_type or "long", now)
        fact.confidence = max(fact.confidence or 0.0, 0.9)
        fact.updated_at = now
        self.db.commit()
        logger.info("Memory %s: %r", "confirmed" if confirmed else "backed up and now in use", fact.content)
        self._fill_slot(fact, fact.source_conversation_id)
        if embedding:
            self._index_fact(fact, embedding)
        try:
            self.link_related(fact)
        except Exception as e:                      # noqa: BLE001 — links help recall; promotion must not depend on them
            logger.warning("Could not link fact %d to related facts: %s", fact.id, e)

    def _fill_slot(self, fact: Fact, conversation_id: Optional[int] = None) -> list[str]:
        """A new value for a one-value profile slot (name, home, work, school) retires the old one, so "lives in
        Boston" and "lives in Denver" can't both be true. Returns the retired facts' text."""
        from server.services.memory_manager.contradiction_store import add as _store_note
        from server.services.memory_manager import profile as _profile
        from server.services.media.music_taste import favourite_in
        key = _profile.slot_for(fact.content, fact.category, fact.memory_type or "long")
        # One favourite song (artist, album) at a time, though the music slot itself holds many facts.
        best = favourite_in(fact.content) if (fact.memory_type or "long") != "moment" else None
        if not best and (not key or not _profile.BY_KEY[key].single):
            return []
        retired = []
        for old in self.db.query(Fact).filter(Fact.is_active == True, Fact.id != fact.id,      # noqa: E712
                                              Fact.superseded_by == None):                    # noqa: E711
            if best:
                was = favourite_in(old.content)
                replaced = bool(was) and was[0] == best[0]
            else:
                replaced = (_profile.slot_for(old.content, old.category, old.memory_type or "long") == key
                            and _profile.replaces(fact.content, old.content, key))
            if replaced:
                old.is_active = False
                old.superseded_by = fact.id
                retired.append(old)
        if not retired:
            return []
        self.db.commit()
        try:
            self._get_collection().delete(ids=[f"fact_{o.id}" for o in retired])
        except Exception as e:                      # noqa: BLE001 — SQL already retired them
            logger.warning("Could not drop replaced facts from the vector store: %s", e)
        for old in retired:
            logger.info("Profile %s updated: %r replaces %r", key, fact.content, old.content)
            try:
                _store_note(f'Memory just updated: you previously knew "{old.content}", now "{fact.content}". '
                            "If it comes up naturally, acknowledge the change briefly; don't force it.",
                            conversation_id=conversation_id)
            except Exception:                       # noqa: BLE001
                pass
        return [o.content for o in retired]

    async def edit_fact(self, fact_id: int, content: Optional[str] = None, private: Optional[bool] = None) -> Optional[Fact]:
        """The user corrects a memory in the Library (their words count as said outright) or makes it private."""
        from server.services.memory_manager.profile import third_person
        fact = self.db.query(Fact).filter_by(id=fact_id).first()
        if not fact:
            return None
        if private is not None:
            fact.is_private = bool(private)
        if content is not None and " ".join(content.split()):
            fact.content = third_person(content)
            fact.source, fact.trust, fact.review = "explicit", None, None
            fact.is_active, fact.confidence = True, 1.0
            fact.updated_at = datetime.utcnow()
            self.db.commit()
            try:
                self._index_fact(fact, await self._embed(fact.content) or [])
            except Exception as e:                  # noqa: BLE001 — recall falls back to words
                logger.warning("Could not re-embed edited fact %d: %s", fact.id, e)
            self._fill_slot(fact)
        self.db.commit()
        return fact

    def forget_conversation(self, conversation_id: int) -> list[str]:
        """Forget everything Luna learned from one conversation: its memories, its summary and its episode. The
        chat itself stays in Recent (delete it there); it is marked learned so it isn't learned from again."""
        from server.models.database import Episode
        facts = self.db.query(Fact).filter(Fact.source_conversation_id == conversation_id,
                                           (Fact.trust == None) | (Fact.trust != "forgotten")).all()   # noqa: E711
        forgotten = [self.forget_fact(f.id) for f in facts]
        conv = self.db.query(Conversation).filter_by(id=conversation_id).first()
        if conv is not None:
            conv.summary = None
            conv.learned_count = self.db.query(Message).filter(Message.conversation_id == conversation_id).count()
        self.db.query(Episode).filter(Episode.conversation_id == conversation_id).delete()
        self.db.commit()
        try:
            self._get_collection().delete(ids=[f"conv_{conversation_id}"])
        except Exception as e:                      # noqa: BLE001
            logger.warning("Could not drop conversation %d's summary vector: %s", conversation_id, e)
        return [c for c in forgotten if c]

    def confirm_fact(self, fact_id: int) -> Optional[str]:
        """The user said yes: a waiting (or any) memory is confirmed and used from now on."""
        fact = self.db.query(Fact).filter_by(id=fact_id).first()
        if not fact:
            return None
        self._promote(fact, confirmed=True)
        return fact.content

    def _reinforce(self, fact: Fact, importance: float) -> None:
        """The user said it again: trust it more, and keep it fresh."""
        fact.confidence = min(1.0, (fact.confidence or 0.0) + 0.1)
        fact.importance = max(effective_importance(fact.category, fact.importance), importance)
        fact.updated_at = datetime.utcnow()
        if (fact.memory_type == "persistent" and fact.confidence >= 0.9
                and fact.created_at
                and (datetime.utcnow() - fact.created_at).days >= 2):
            fact.memory_type = "long"
            fact.expires_at  = None

    def _find_duplicate(self, content: str, category: str, embedding: list[float]) -> tuple[Optional[Fact], Optional[str]]:
        """An active fact in the same category that this one repeats or refines."""
        # A word-for-word repeat, even of a fact whose embedding never got saved.
        words = _fact_words(content)
        for fact in self.db.query(Fact).filter(self._usable_or_waiting(), Fact.category == category):
            if _fact_words(fact.content) == words:
                return fact, "same"
        candidates: list[Fact] = []
        if embedding:
            try:
                col = self._get_collection()
                count = col.count()
                if count:
                    res = col.query(
                        query_embeddings=[embedding],
                        n_results=min(5, count),
                        where={"$and": [{"type": "fact"}, {"category": category}]},
                        include=["metadatas", "distances"],
                    )
                    ids = [int(m["fact_id"]) for m, d in zip(res.get("metadatas", [[]])[0], res.get("distances", [[]])[0])
                           if m and m.get("fact_id") and d <= DUPLICATE_DISTANCE]
                    if ids:
                        by_id = {f.id: f for f in self.db.query(Fact).filter(
                            Fact.id.in_(ids), self._usable_or_waiting(), Fact.category == category)}
                        candidates = [by_id[i] for i in ids if i in by_id]
            except Exception as e:
                logger.warning("Duplicate check against the vector store failed: %s", e)
        for fact in candidates:
            relation = fact_relation(content, fact.content)
            if relation:
                return fact, relation
        return None, None

    @staticmethod
    def _usable_or_waiting():
        """Active facts, and facts still waiting to be confirmed or backed up."""
        from sqlalchemy import and_, or_
        return or_(Fact.is_active == True,                                          # noqa: E712
                   and_(Fact.trust.in_(_trust.PENDING), Fact.expires_at > datetime.utcnow()))

    def _index_fact(self, fact: Fact, embedding: list[float]) -> None:
        if not embedding:
            return
        try:
            self._get_collection().upsert(
                ids=[f"fact_{fact.id}"],
                embeddings=[embedding],
                documents=[fact.content],
                metadatas=[{
                    "type": "fact",
                    "category": fact.category,
                    "fact_id": fact.id,
                    "importance": effective_importance(fact.category, fact.importance),
                    "created_at": datetime.utcnow().timestamp(),
                }],
            )
        except (chromadb.errors.ChromaError, OSError, ValueError) as e:
            logger.warning("Failed to store fact embedding (fact_id=%d): %s", fact.id, e)
        except Exception as e:
            logger.error("Unexpected error storing fact embedding: %s", e, exc_info=True)

    def _expire_stale_facts(self):
        now     = datetime.utcnow()
        expired = (
            self.db.query(Fact)
            .filter(Fact.is_active == True, Fact.expires_at != None, Fact.expires_at <= now)
            .all()
        )
        for f in expired:
            f.is_active = False
        if expired:
            self.db.commit()

    async def _bg_llm_contradiction_check(
        self,
        new_fact_id: int,
        content: str,
        category: str,
        conversation_id,
        embedding: Optional[list[float]] = None,
    ):
        """Compare a new fact with its closest neighbours. If it says the same thing
        in other words, fold it into the existing fact; if it replaces one, retire
        the old one and leave a note so Luna can mention the change."""
        from server.models.database import FactRelationship, SessionLocal
        from server.services.memory_manager.contradiction_store import add as _store_note

        db = SessionLocal()
        try:
            embedding = embedding or await self._embed(content)
            if not embedding:
                return
            col = self._get_collection()
            if col.count() < 2:
                return

            n = min(8, col.count())
            results = col.query(
                query_embeddings=[embedding],
                n_results=n,
                include=["documents", "metadatas", "distances"],
            )
            docs      = results["documents"][0]
            metas     = results["metadatas"][0]
            distances = results["distances"][0]

            candidates = []
            for doc, meta, dist in zip(docs, metas, distances):
                fid = meta.get("fact_id")
                if not fid or int(fid) == new_fact_id or dist > 0.65:
                    continue
                fact_obj = db.query(Fact).filter_by(id=int(fid), is_active=True).first()
                if fact_obj:
                    candidates.append((int(fid), doc, fact_obj))

            if not candidates:
                return

            # No list numbering: models answer with the position instead of the ID.
            pairs  = "\n".join(f"- ID {fid}: {doc}" for fid, doc, _ in candidates)
            prompt = (
                f'New fact: "{content}"\n\n'
                f"Existing facts:\n{pairs}\n\n"
                "Compare the new fact with the existing facts and pick at most one:\n"
                '- "same": an existing fact already says this, maybe in other words, and the new fact '
                "adds no new information.\n"
                '- "contradicts": the new fact replaces an existing one — they cannot both be true now '
                "(moved city, changed job, stopped liking something).\n"
                "Otherwise relation is null. Facts that merely add something new are null.\n\n"
                'Reply ONLY with JSON: {"id": <existing ID or null>, "relation": "same" | "contradicts" | null, '
                '"note": "<one sentence reason or empty>"}'
            )
            raw = await ollama.complete(
                prompt,
                system="You compare memories about a user. Output only valid JSON. No commentary.",
                temperature=0.05,
            )

            m = _re.search(r'\{[^{}]*\}', raw, _re.DOTALL)
            if not m:
                logger.info("Memory check for fact %d gave no JSON; keeping both facts.", new_fact_id)
                return
            result   = _json.loads(m.group())
            relation = result.get("relation")
            other_id = result.get("id")
            if other_id is None and result.get("contradicts_id"):          # older reply shape
                other_id, relation = result.get("contradicts_id"), "contradicts"
            note     = str(result.get("note", "") or "").strip()

            if not other_id or relation not in ("same", "contradicts"):
                return
            other_id = int(other_id)
            if other_id not in {fid for fid, _, _ in candidates}:
                logger.info("Memory check named fact %d, which wasn't offered; ignoring.", other_id)
                return
            old_fact = db.query(Fact).filter_by(id=other_id, is_active=True).first()
            new_fact = db.query(Fact).filter_by(id=new_fact_id, is_active=True).first()
            if not old_fact or not new_fact:
                return

            if relation == "same":
                if old_fact.category != new_fact.category:
                    logger.info("Memory check called facts %d and %d the same across categories; keeping both.",
                                new_fact_id, other_id)
                    return
                # Fold the repeat into the fact Luna already had.
                self._reinforce(old_fact, effective_importance(new_fact.category, new_fact.importance))
                new_fact.is_active = False
                new_fact.superseded_by = other_id
                db.add(FactRelationship(fact_id_a=new_fact_id, fact_id_b=other_id,
                                        relationship="confirms", confidence=0.8, note=note))
                db.commit()
                try:
                    col.delete(ids=[f"fact_{new_fact_id}"])
                except (chromadb.errors.ChromaError, OSError) as e:
                    logger.warning("Failed to delete merged fact from ChromaDB: %s", e)
                return

            if new_fact.memory_type == "moment" and old_fact.memory_type != "moment":
                # A moment is gone in two days; letting it retire a lasting fact would lose both.
                logger.info("Keeping lasting fact %d; moment %d doesn't replace it.", other_id, new_fact_id)
                return

            contradicts_id     = other_id
            old_content        = old_fact.content
            old_fact.is_active = False
            old_fact.superseded_by = new_fact_id
            db.add(FactRelationship(
                fact_id_a=new_fact_id,
                fact_id_b=contradicts_id,
                relationship="contradicts",
                confidence=0.9,
                note=note,
            ))
            db.commit()

            try:
                col.delete(ids=[f"fact_{contradicts_id}"])
            except (chromadb.errors.ChromaError, OSError) as e:
                logger.warning("Failed to delete superseded fact from ChromaDB: %s", e)

            _store_note(
                f'Memory just updated: you previously knew "{old_content}" '
                f'but that has been superseded by "{content}". '
                "If it comes up naturally, acknowledge the change briefly — don't force it.",
                conversation_id=conversation_id,
            )

        except (_json.JSONDecodeError, ValueError, TypeError) as e:
            logger.debug("Contradiction check parse error: %s", e)
        except Exception as e:
            logger.error("Contradiction check failed for fact %d: %s", new_fact_id, e, exc_info=True)
            try:
                db.rollback()
            except Exception:
                pass
        finally:
            db.close()

    async def store_conversation_summary(self, summary: str, conversation_id: int):
        try:
            embedding = await self._embed(summary)
            if embedding:
                col = self._get_collection()
                col.upsert(
                    ids=[f"conv_{conversation_id}"],
                    embeddings=[embedding],
                    documents=[summary],
                    metadatas=[{
                        "type": "conversation",
                        "conversation_id": conversation_id,
                        "created_at": datetime.utcnow().timestamp(),
                    }],
                )
        except (chromadb.errors.ChromaError, OSError, ValueError) as e:
            logger.warning("Failed to store conversation summary embedding (conv %d): %s", conversation_id, e)
        self._store_episode(summary, conversation_id)

    def _store_episode(self, summary: str, conversation_id: int) -> None:
        """Keep the conversation as an episode: its summary, the facts it produced, the names in it.

        Recall already finds the summary through its vector above; the episode row
        is what the memory timeline and the episode API read.
        """
        try:
            from server.services.memory_graph import MemoryGraph

            fact_ids = [f.id for f in self.db.query(Fact).filter(
                Fact.source_conversation_id == conversation_id, Fact.is_active == True)]
            entities = sorted(fact_entities(summary))
            MemoryGraph(self.db).store_episode(conversation_id, summary, fact_ids, entities)
        except Exception as e:
            self.db.rollback()
            logger.warning("Could not store episode for conversation %d: %s", conversation_id, e)

    async def retrieve_relevant(self, query: str, n: int = None, cite: bool = False,
                                strengthen: bool = True) -> dict[str, list[str]]:
        from server.services.diagnostics.telemetry import tracer

        span = tracer.start("memory_retrieve")
        found: dict[str, list[str]] = {}
        try:
            found = await self._retrieve_relevant(query, n, cite, strengthen)
            return found
        finally:
            span.record(hits=len(found.get("short_term", [])) + len(found.get("long_term", [])))
            tracer.end(span)

    async def _retrieve_relevant(self, query: str, n: int = None, cite: bool = False,
                                 strengthen: bool = True) -> dict[str, list[str]]:
        """The n memories most worth showing for this message, by one score.

        Candidates come from three places: meaning (vector search), exact words
        (names, numbers and rare words the embedding blurs), and facts linked to
        those hits through shared names. Expired facts never come back. The best
        n are then split by age into short_term (under 2 days) and long_term.
        """
        n = n or settings.memory_retrieval_count
        now_dt = datetime.utcnow()
        now = datetime.now(timezone.utc).timestamp()
        THIRTY_DAYS = 30 * 86_400

        # fact id -> relevance in [0, 1]; other documents (summaries) by text
        fact_rel: dict[int, float] = {}
        docs_rel: dict[str, tuple[float, float, str]] = {}   # text -> (relevance, created, type)

        vector_ok = False
        try:
            embedding = await self._embed(query)
            col = self._get_collection() if embedding else None
            count = col.count() if col is not None else 0
            if embedding and count:
                vector_ok = True
                results = col.query(
                    query_embeddings=[embedding],
                    n_results=min(n * 4, count, 24),
                    include=["documents", "metadatas", "distances"],
                )
                for doc, dist, meta in zip(results.get("documents", [[]])[0],
                                           results.get("distances", [[]])[0],
                                           results.get("metadatas", [[]])[0]):
                    meta = meta or {}
                    if dist >= 0.8:
                        continue
                    if meta.get("type") == "fact" and meta.get("fact_id"):
                        fid = int(meta["fact_id"])
                        fact_rel[fid] = max(fact_rel.get(fid, 0.0), 1.0 - dist)
                    elif doc:
                        docs_rel[doc] = (1.0 - dist, meta.get("created_at", now - THIRTY_DAYS), meta.get("type") or "")
        except Exception as e:
            # Embedding providers fail independently of chat (rate limits, the GPU
            # node asleep). Keyword recall below still works without them.
            logger.warning("Semantic memory unavailable, using keyword recall: %s", e)

        for fid, rel in self._keyword_hits(query).items():
            fact_rel[fid] = max(fact_rel.get(fid, 0.0), rel)

        # Only active, unexpired facts; the database has the current importance.
        live = {f.id: f for f in self.db.query(Fact).filter(
            Fact.id.in_(list(fact_rel)), Fact.is_active == True,
            (Fact.expires_at == None) | (Fact.expires_at > now_dt))} if fact_rel else {}
        fact_rel = {fid: rel for fid, rel in fact_rel.items() if fid in live}

        # One hop through shared-name links: "how old is my dog" finds the dog's
        # name, and the link finds "Quillon is 4 years old".
        for fid, rel in sorted(fact_rel.items(), key=lambda i: i[1], reverse=True)[:n]:
            for other in self._linked_facts(fid, now_dt):
                if other.id not in fact_rel:
                    live[other.id] = other
                    fact_rel[other.id] = rel * 0.75

        if not fact_rel and not docs_rel:
            return {"short_term": [], "long_term": [] if vector_ok else self._fallback_facts()}

        scored: list[tuple[str, float, float, Optional[int]]] = []
        for fid, rel in fact_rel.items():
            fact = live[fid]
            # Age for "recent vs long-term" is when it was learned; recency for the score is when it last
            # mattered (said again or recalled), so a memory in use doesn't fade.
            learned = _as_timestamp(fact.created_at) or now - THIRTY_DAYS
            seen = _as_timestamp(fact.updated_at or fact.created_at) or now - THIRTY_DAYS
            age_days = max(0.0, (now - learned) / 86_400)
            importance = effective_importance(fact.category, fact.importance)
            score = _memory_score(rel, recency_score(fact.category, max(0.0, (now - seen) / 86_400)), importance)
            scored.append((fact.content, score, age_days, fid))
        for doc, (rel, created, kind) in docs_rel.items():
            age_days = max(0.0, (now - created) / 86_400)
            score = _memory_score(rel, recency_score(kind, age_days), _LEGACY_IMPORTANCE)
            scored.append((doc, score, age_days, None))

        scored.sort(key=lambda x: x[1], reverse=True)
        best, seen_text, used = [], set(), []
        for doc, score, age, fid in scored:
            if doc not in seen_text:
                seen_text.add(doc)
                best.append((doc, age))
                if fid is not None:
                    used.append(live[fid])
            if len(best) >= n:
                break
        if strengthen:                      # a temporary chat (or Luna testing herself) leaves no trace
            self._strengthen_recalled(used, now_dt)
        if cite:                            # where each memory came from: "you told me on 3 Dec"
            from server.services.memory_manager.recall import provenance, when
            by_text = {f.content: f for f in used}
            kinds = {doc: (kind, created) for doc, (_, created, kind) in docs_rel.items()}

            def _cited(doc: str) -> str:
                if doc in by_text:
                    return f"{doc} ({provenance(by_text[doc])})"
                kind, created = kinds.get(doc, ("", None))
                day = when(datetime.fromtimestamp(created, timezone.utc).replace(tzinfo=None)) if created else ""
                if kind == "conversation":
                    return f"{doc} (from a conversation{' on ' + day if day else ''})"
                return doc
            best = [(_cited(d), age) for d, age in best]
        return {"short_term": [d for d, age in best if age < 2],
                "long_term": [d for d, age in best if age >= 2]}

    def _strengthen_recalled(self, facts: list[Fact], now_dt: datetime) -> None:
        """Recall strengthens a memory, as remembering does: what Luna brings back stays fresh (its recency
        restarts, so it doesn't fade or lose confidence in the weekly decay). At most once a day per fact,
        so one recall can't snowball; moments keep their short life (only expiry ends them). A memory that
        turns out wrong is corrected the usual way: the correction supersedes it."""
        bumped = False
        for fact in facts:
            if fact.memory_type == "moment":
                continue
            if fact.updated_at is None or now_dt - fact.updated_at >= RECALL_BUMP_EVERY:
                fact.updated_at = now_dt
                bumped = True
        if bumped:
            try:
                self.db.commit()
            except Exception as e:                 # recall must work even if the bump can't be saved
                self.db.rollback()
                logger.warning("Could not mark recalled memories: %s", e)

    def _keyword_hits(self, query: str) -> dict[int, float]:
        """Active facts sharing the query's telling words: names, numbers, rare words."""
        terms = _query_terms(query)
        if not terms:
            return {}
        facts = [(f.id, set(_fact_words(f.content)))
                 for f in self.db.query(Fact).filter(Fact.is_active == True).all()]
        # How many facts use each term: a word only one or two facts use is as
        # telling as a name, even typed in lowercase ("quillon").
        uses = {t: sum(1 for _, words in facts if t in words) for t in terms}
        hits: dict[int, float] = {}
        for fact_id, words in facts:
            matched = [t for t in terms if t in words]
            if not matched:
                continue
            # A name, number or rare word is decisive; a common word needs company.
            strong = any(_is_strong_term(t, query) or (uses[t] <= 2 and len(t) >= 4) for t in matched)
            share = len(matched) / len(terms)
            if strong or share >= 0.5:
                hits[fact_id] = min(0.9, 0.5 + 0.4 * share + (0.15 if strong else 0.0))
        return hits

    def _linked_facts(self, fact_id: int, now_dt: datetime) -> list[Fact]:
        from server.models.database import FactRelationship

        rows = self.db.query(FactRelationship).filter(
            FactRelationship.relationship == REL_RELATED,
            (FactRelationship.fact_id_a == fact_id) | (FactRelationship.fact_id_b == fact_id)).limit(8).all()
        ids = {r.fact_id_b if r.fact_id_a == fact_id else r.fact_id_a for r in rows}
        if not ids:
            return []
        return self.db.query(Fact).filter(
            Fact.id.in_(ids), Fact.is_active == True,
            (Fact.expires_at == None) | (Fact.expires_at > now_dt)).all()

    def link_related(self, fact: Fact) -> int:
        """Link a fact to the other active facts that mention the same names."""
        from server.models.database import FactRelationship

        names = fact_entities(fact.content)
        if not names:
            return 0
        others = [f for f in self.db.query(Fact).filter(Fact.is_active == True, Fact.id != fact.id)
                  if names & fact_entities(f.content)][:10]
        if not others:
            return 0
        existing = {(r.fact_id_a, r.fact_id_b) for r in self.db.query(FactRelationship).filter(
            FactRelationship.relationship == REL_RELATED,
            (FactRelationship.fact_id_a == fact.id) | (FactRelationship.fact_id_b == fact.id))}
        added = 0
        for other in others:
            if (fact.id, other.id) in existing or (other.id, fact.id) in existing:
                continue
            shared = ", ".join(sorted(names & fact_entities(other.content)))
            self.db.add(FactRelationship(fact_id_a=fact.id, fact_id_b=other.id, relationship=REL_RELATED,
                                         confidence=0.7, note=f"both mention {shared}"[:200]))
            added += 1
        if added:
            self.db.commit()
        return added

    def relink_all(self) -> int:
        """Build shared-name links between all active facts (for facts saved before linking existed)."""
        from server.models.database import FactRelationship

        by_name: dict[str, list[int]] = {}
        for f in self.db.query(Fact).filter(Fact.is_active == True).all():
            for name in fact_entities(f.content):
                by_name.setdefault(name, []).append(f.id)
        existing = {frozenset((r.fact_id_a, r.fact_id_b)) for r in self.db.query(FactRelationship).filter(
            FactRelationship.relationship == REL_RELATED)}
        added = 0
        for name, ids in by_name.items():
            if len(ids) > 25:            # a name in everything ("Python") links nothing useful
                continue
            for i, a in enumerate(ids):
                for b in ids[i + 1:]:
                    pair = frozenset((a, b))
                    if pair in existing:
                        continue
                    existing.add(pair)
                    self.db.add(FactRelationship(fact_id_a=a, fact_id_b=b, relationship=REL_RELATED,
                                                 confidence=0.7, note=f"both mention {name}"))
                    added += 1
        if added:
            self.db.commit()
        return added

    def forget_fact(self, fact_id: int) -> Optional[str]:
        """Forget one memory everywhere: the fact, its vector, and conversation summaries that carry the
        names in it ("Quillon is 4 years old" lived on in a summary after its fact was switched off, and
        Luna still answered "Your dog is called Quillon"). Returns the forgotten text, or None."""
        fact = self.db.query(Fact).filter_by(id=fact_id).first()
        if not fact:
            return None
        fact.is_active = False
        fact.trust = "forgotten"                # not waiting any more, and never shown again (journal, profile)
        self.db.commit()
        names = {n.lower() for n in _re.findall(r"\b[A-Z][a-zA-Z]{2,}\b", fact.content)
                 if n.lower() not in _FORGET_STOPWORDS and n.lower() not in {"user", "users", "luna", "the", "they", "she", "his", "her"}}
        try:
            col = self._get_collection()
            ids = [f"fact_{fact_id}"]
            if names:
                got = col.get(include=["documents", "metadatas"])
                for doc_id, doc, meta in zip(got.get("ids", []), got.get("documents", []), got.get("metadatas", [])):
                    low = (doc or "").lower()
                    if (meta or {}).get("type") != "fact" and any(_re.search(rf"\b{_re.escape(n)}\b", low) for n in names):
                        ids.append(doc_id)
            col.delete(ids=ids)
        except Exception as e:                   # noqa: BLE001 — SQL already forgot; vectors are filtered by is_active
            logger.warning("Could not remove a forgotten memory from the vector store: %s", e)
        return fact.content

    def forget(self, about: str) -> list[str]:
        """Deactivate every memory about a subject and drop its vectors.

        Matches facts by the subject's words, then by the names those facts
        mention ("my dog" finds "User has a dog named Quillon", and "Quillon"
        then finds "Quillon is 4 years old"). Episode summaries that mention
        them are removed from semantic memory too. Returns what was forgotten.
        """
        words = [w for w in _re.findall(r"[a-z0-9']+", (about or "").lower())
                 if len(w) > 2 and w not in _FORGET_STOPWORDS]
        if not words:
            return []
        active = self.db.query(Fact).filter(Fact.is_active == True).all()

        def mentions(text: str, terms: set[str]) -> bool:
            low = text.lower()
            return any(_re.search(rf"\b{_re.escape(t)}\w*\b", low) for t in terms)

        terms = set(words)
        matched = [f for f in active if mentions(f.content, terms)]
        # Names inside the matched facts (not their first word, which is capitalised anyway).
        names = {n.lower() for f in matched for n in _re.findall(r"\b[A-Z][a-z]{2,}\b", f.content.split(" ", 1)[-1])
                 if n.lower() not in _FORGET_STOPWORDS}
        if names:
            terms |= names
            matched = [f for f in active if mentions(f.content, terms)]
        for fact in matched:
            fact.is_active = False
            fact.trust = "forgotten"
        self.db.commit()

        try:
            col = self._get_collection()
            ids = [f"fact_{f.id}" for f in matched]
            got = col.get(include=["documents", "metadatas"])
            for doc_id, doc, meta in zip(got.get("ids", []), got.get("documents", []), got.get("metadatas", [])):
                if doc_id not in ids and (meta or {}).get("type") != "fact" and mentions(doc or "", terms):
                    ids.append(doc_id)
            if ids:
                col.delete(ids=ids)
        except Exception as e:                   # SQL already forgot; vectors are filtered by is_active
            logger.warning("Could not remove forgotten memories from the vector store: %s", e)
        return [f.content for f in matched]

    def _fallback_facts(self) -> list[str]:
        now   = datetime.utcnow()
        facts = (
            self.db.query(Fact)
            .filter(
                Fact.is_active  == True,
                Fact.is_private == False,
                (Fact.expires_at == None) | (Fact.expires_at > now),
            )
            .order_by(Fact.importance.desc(), Fact.updated_at.desc())
            .limit(settings.memory_retrieval_count)
            .all()
        )
        return [f.content for f in facts]

    def get_core_facts(self) -> list[str]:
        now     = datetime.utcnow()
        personal = (
            self.db.query(Fact)
            .filter(
                Fact.category.in_(['personal', 'preference', 'relationship']),
                Fact.memory_type != "moment",
                Fact.is_active  == True,
                Fact.is_private == False,
                (Fact.expires_at == None) | (Fact.expires_at > now),
            )
            .all()
        )
        # Most important first; among equals, the ones confirmed most often.
        personal.sort(key=lambda f: (effective_importance(f.category, f.importance), f.confidence or 0.0),
                      reverse=True)
        return [f.content for f in personal[:10]]

    def _promote_routines(self) -> int:
        cutoff     = datetime.utcnow() - timedelta(days=2)
        candidates = (
            self.db.query(Fact)
            .filter(
                Fact.is_active    == True,
                Fact.memory_type  == "persistent",
                Fact.confidence   >= 0.85,
                Fact.created_at   <= cutoff,
            )
            .all()
        )
        promoted = 0
        for f in candidates:
            f.memory_type = "long"
            f.expires_at  = None
            promoted      += 1
        if promoted:
            self.db.commit()
        return promoted

    def retire_clock_facts(self) -> list[str]:
        """Retire saved 'facts' that only state a date or time (from before they were refused)."""
        junk = [f for f in self.db.query(Fact).filter(Fact.is_active == True) if is_clock_fact(f.content)
                or (_trust.is_chatter(f.content) and not (f.source == "explicit" and f.memory_type == "long"))]
        for fact in junk:
            fact.is_active = False
        if junk:
            self.db.commit()
            try:
                self._get_collection().delete(ids=[f"fact_{f.id}" for f in junk])
            except Exception as e:               # recall already skips inactive facts
                logger.warning("Could not drop retired clock facts from the vector store: %s", e)
        return [f.content for f in junk]

    async def compact_facts(self) -> int:
        self._promote_routines()
        self._expire_stale_facts()
        self.retire_clock_facts()
        try:
            self.relink_all()
        except Exception as e:
            self.db.rollback()
            logger.warning("Could not rebuild shared-name links: %s", e)

        categories = ['personal', 'preference', 'relationship', 'context', 'behavior']
        removed    = 0

        for cat in categories:
            facts = (
                self.db.query(Fact)
                .filter(
                    Fact.category    == cat,
                    Fact.is_active   == True,
                    Fact.memory_type == "long",
                )
                .order_by(Fact.importance.desc(), Fact.updated_at.desc())
                .all()
            )
            if len(facts) < 2:
                continue

            numbered = "\n".join(f"{i+1}. {f.content}" for i, f in enumerate(facts))
            prompt   = (
                f"These are long-term memory facts about a user in category '{cat}'.\n\n"
                f"{numbered}\n\n"
                "Task: merge any duplicates or near-duplicates into a single clean statement. "
                "Keep facts that are genuinely distinct. "
                "Reply ONLY with a JSON array of merged fact strings. "
                'Example: ["User prefers dark mode", "User is a software engineer"]'
            )

            try:
                raw = await ollama.complete(
                    prompt,
                    system="You are a precise memory curator. Output only valid JSON arrays. No commentary.",
                    temperature=0.1,
                )
                m = _re.search(r'\[.*?\]|\[.*\]', raw, _re.DOTALL)
                if not m:
                    continue
                merged: list[str] = _json.loads(m.group())
                if not isinstance(merged, list) or len(merged) >= len(facts):
                    continue

                best_importance = max(f.importance for f in facts)
                best_confidence = max(f.confidence for f in facts)
                col = self._get_collection()
                for f in facts:
                    f.is_active = False
                    try:
                        eid      = f"fact_{f.id}"
                        existing = col.get(ids=[eid])
                        if existing and existing.get("ids"):
                            col.delete(ids=[eid])
                    except Exception:
                        pass
                removed += len(facts) - len(merged)

                for content in merged:
                    content = content.strip()
                    if not content:
                        continue
                    new_fact = Fact(
                        category=cat, content=content,
                        confidence=best_confidence, importance=best_importance,
                        source="compaction", memory_type="long",
                    )
                    self.db.add(new_fact)
                    self.db.flush()
                    try:
                        embedding = await self._embed(content)
                        if embedding:
                            col = self._get_collection()
                            col.add(
                                ids=[f"fact_{new_fact.id}"],
                                embeddings=[embedding],
                                documents=[content],
                                metadatas=[{"type": "fact", "category": cat,
                                            "fact_id": new_fact.id,
                                            "importance": best_importance,
                                            "created_at": datetime.utcnow().timestamp()}],
                            )
                    except Exception:
                        pass

                self.db.commit()
            except Exception:
                self.db.rollback()
                continue

        removed += self.enforce_fact_limit()
        return removed

    # ── Overnight consolidation ──────────────────────────────────────────────

    async def consolidate(self, now: datetime | None = None) -> dict:
        """What sleep does for memory, once a night: replay the recent days and reorganise.

        1. Repeats become habits: a moment that happened on HABIT_MIN_DAYS different days ("had pasta for
           dinner" three times) is promoted to a lasting fact ("User often has pasta for dinner").
        2. The day that just ended is kept as one episode (its moments and finished activities), so "what
           did I do on Saturday" can be recalled after the moments themselves have expired.
        3. Housekeeping (compact_facts): duplicates merged, routines promoted, links rebuilt, expired retired.
        """
        now = now or datetime.utcnow()
        report = {"habits": [], "day": None, "merged": 0}
        try:
            report["habits"] = await self.promote_repeated_moments(now)
        except Exception as e:
            self.db.rollback()
            logger.warning("Consolidation: habit promotion failed: %s", e)
        try:
            report["day"] = await self.store_day_episode(now)
        except Exception as e:
            self.db.rollback()
            logger.warning("Consolidation: day episode failed: %s", e)
        report["merged"] = await self.compact_facts()
        logger.info("Memory consolidated: %d habit(s) %s, day episode %s, %d merged",
                    len(report["habits"]), report["habits"], "kept" if report["day"] else "none", report["merged"])
        return report

    def _moments_since(self, since: datetime) -> list[Fact]:
        return (self.db.query(Fact)
                .filter(Fact.memory_type == "moment", Fact.created_at >= since)
                .order_by(Fact.created_at).all())

    async def promote_repeated_moments(self, now: datetime) -> list[str]:
        from server.services.activity.activity_tracker import _user_day

        moments = self._moments_since(now - timedelta(days=HABIT_LOOKBACK_DAYS))
        by_day: dict[str, list[str]] = {}
        for m in moments:
            by_day.setdefault(_user_day(m.created_at).isoformat(), []).append(m.content)
        if len(by_day) < HABIT_MIN_DAYS:
            return []
        listing = "\n".join(f"{day}: " + " | ".join(items) for day, items in sorted(by_day.items()))
        raw = await ollama.complete(
            prompt=(f"Things the user did, by day:\n{listing}\n\n"
                    f"Which of these happened on at least {HABIT_MIN_DAYS} different days? For each, write the habit "
                    "as one sentence about the user ('User often has pasta for dinner', 'User watches anime most "
                    "evenings') and list the days it happened. Only clear repeats of the same kind of thing.\n"
                    'Reply with JSON only: [{"habit": "...", "category": "behavior" or "preference", '
                    '"days": ["YYYY-MM-DD", ...]}], or [] if nothing repeats.'),
            system="You find habits in a log of what someone did. Output only valid JSON. Never invent days.",
            temperature=0.0,
        )
        m = _re.search(r"\[.*\]", raw or "", _re.DOTALL)
        items = _json.loads(m.group()) if m else []
        promoted = []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            habit = " ".join(str(item.get("habit") or "").split())
            days = {d for d in (item.get("days") or []) if d in by_day}
            words = {w for w in _fact_words(habit) if len(w) >= 4}
            # The model's claim is checked: each day must exist and hold a moment sharing the habit's words.
            backed = {d for d in days if any(words & set(_fact_words(t)) for t in by_day[d])}
            if len(habit) < 10 or len(backed) < HABIT_MIN_DAYS:
                continue
            category = item.get("category") if item.get("category") in ("behavior", "preference") else "behavior"
            await self.store_fact(habit, category, confidence=0.8, importance=0.5, source="consolidation",
                                  memory_type="long")
            promoted.append(habit)
        return promoted

    async def store_day_episode(self, now: datetime) -> str | None:
        """The day that just ended (the user's day) as one recallable episode."""
        from server.services.activity.activity_tracker import SPOTIFY_ACTIVITY_MARKER, Activity, _user_day
        from server.services.location.geo import user_tz

        tz = user_tz()
        today = _user_day(now)
        day = today - timedelta(days=1)
        start = datetime.combine(day, datetime.min.time(), tz).astimezone(timezone.utc).replace(tzinfo=None)
        end = start + timedelta(days=1)
        items = [m.content for m in self._moments_since(start) if m.created_at < end]
        acts = (self.db.query(Activity)
                .filter(Activity.status == "done", Activity.completed_at >= start, Activity.completed_at < end)
                .order_by(Activity.started_at).all())
        songs = 0
        for a in acts:
            if a.description == SPOTIFY_ACTIVITY_MARKER:
                songs += 1
                continue
            t0 = a.started_at.replace(tzinfo=timezone.utc).astimezone(tz)
            t1 = a.completed_at.replace(tzinfo=timezone.utc).astimezone(tz)
            items.append(f"{a.title} ({t0:%H:%M}–{t1:%H:%M})")
        if songs:
            items.append(f"listened to {songs} songs on Spotify")
        if not items:
            return None
        text = f"What the user did on {day:%A} {day.isoformat()}: " + "; ".join(dict.fromkeys(items))
        embedding = await self._embed(text)
        if embedding:
            self._get_collection().upsert(
                ids=[f"day_{day.isoformat()}"], embeddings=[embedding], documents=[text],
                metadatas=[{"type": "day", "day": day.isoformat(), "created_at": end.replace(tzinfo=timezone.utc).timestamp()}],
            )
        return text

    def enforce_fact_limit(self, limit: int | None = None) -> int:
        """Retire the lowest-value active facts above the limit; return how many were retired.

        Value = importance (60%) and recency (40%), the same signals recall ranks by.
        Facts about who the user is and who is in their life never decay, so they
        are never retired here. Retired facts stay in SQL (inactive) and lose their vector.
        """
        limit = settings.memory_max_facts if limit is None else limit
        if not limit or limit <= 0:
            return 0
        active = self.db.query(Fact).filter(Fact.is_active == True).all()     # noqa: E712
        excess = len(active) - limit
        if excess <= 0:
            return 0
        now = datetime.now(timezone.utc).timestamp()

        def value(f: Fact) -> float:
            seen = _as_timestamp(f.updated_at or f.created_at) or now
            age_days = max(0.0, (now - seen) / 86_400)
            return effective_importance(f.category, f.importance) * 0.6 + recency_score(f.category, age_days) * 0.4

        retirable = sorted((f for f in active if f.category not in _NEVER_RETIRED), key=value)[:excess]
        if not retirable:
            return 0
        for f in retirable:
            f.is_active = False
        self.db.commit()
        try:
            self._get_collection().delete(ids=[f"fact_{f.id}" for f in retirable])
        except Exception as e:                   # SQL already retired them; recall filters by is_active
            logger.warning("Could not remove retired facts from the vector store: %s", e)
        logger.info("Memory limit %d: retired %d low-value facts", limit, len(retirable))
        return len(retirable)

    def get_all_facts(self, category: Optional[str] = None) -> list[Fact]:
        q = self.db.query(Fact).filter(Fact.is_active == True)
        if category:
            q = q.filter(Fact.category == category)
        return q.order_by(Fact.updated_at.desc()).all()

    def get_upcoming_agenda(self) -> str:
        from server.models.database import CalendarEvent, Task
        now      = datetime.utcnow()
        tomorrow = now + timedelta(days=1)

        tasks = (
            self.db.query(Task)
            .filter(Task.completed == False, Task.due_date <= tomorrow)
            .order_by(Task.due_date)
            .limit(5)
            .all()
        )
        events = (
            self.db.query(CalendarEvent)
            .filter(CalendarEvent.start_datetime >= now, CalendarEvent.start_datetime <= tomorrow)
            .order_by(CalendarEvent.start_datetime)
            .limit(5)
            .all()
        )

        lines = []
        for e in events:
            lines.append(f"- Event: {e.title} at {e.start_datetime.strftime('%H:%M')}")
        for t in tasks:
            due = t.due_date.strftime("%b %d") if t.due_date else "no date"
            lines.append(f"- Task [{t.priority}]: {t.title} (due {due})")
        return "\n".join(lines) if lines else "Nothing scheduled in the next 24 hours."

    def get_recent_conversation(self, conversation_id: int, limit: int = None) -> list[dict]:
        limit = limit or settings.max_conversation_history
        msgs  = (
            self.db.query(Message)
            .filter(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(limit)
            .all()
        )
        return [{"role": m.role, "content": m.content} for m in reversed(msgs)]

    def get_conversation_context(self, conversation_id: int, limit: int = None) -> str:
        conversation = self.db.query(Conversation).filter(Conversation.id == conversation_id).first()
        messages     = self.get_recent_conversation(conversation_id, limit or settings.max_conversation_history)
        if not messages:
            if conversation and conversation.summary:
                return f"- Earlier summary: {conversation.summary}"
            return "- No recent messages yet."

        lines = []
        if conversation and conversation.summary:
            lines.append(f"- Earlier summary: {conversation.summary}")
        for msg in messages:
            role    = "User" if msg["role"] == "user" else "Luna"
            content = " ".join(msg["content"].split())
            if len(content) > 300:
                content = content[:297].rstrip() + "..."
            lines.append(f"- {role}: {content}")
        return "\n".join(lines)
