"""Asking once: Luna checks an important inferred memory with the user before trusting it.

When Luna has inferred an identity, health or people fact (trust "unconfirmed"), she asks about it once, at the
end of a normal reply: "By the way, should I remember that you're allergic to cashews?". A yes on the next turn
confirms it, a no forgets it, anything else leaves it waiting (it may still be backed up by a later mention, or
it expires). She never asks about the same fact twice and asks at most one such question every ASK_GAP.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from server.models.database import Fact
from server.services.memory_manager import trust as _trust

logger = logging.getLogger(__name__)

ASK_GAP = timedelta(hours=2)          # at most one memory question this often
ANSWER_WINDOW = timedelta(hours=6)    # a yes/no later than this is about something else
OFFERS_BEFORE_PAUSE = 3               # Luna didn't fit the question in: stop offering it for a while
_offers: dict[int, list[float]] = {}  # fact id -> times the question was offered to the model

_YES_RE = re.compile(r"^\W*(?:yes|yeah|yep|yup|ya|sure|correct|right|that's right|thats right|true|exactly|"
                     r"please do|do remember|remember it|ok|okay|of course|absolutely|definitely|go ahead)\b",
                     re.IGNORECASE)
_NO_RE = re.compile(r"^\W*(?:no|nope|nah|don't|dont|do not|not really|not true|wrong|that's wrong|thats wrong|"
                    r"that's not|incorrect|forget it|forget that|never)\b", re.IGNORECASE)
_ASKED_RE = re.compile(r"\bremember\b", re.IGNORECASE)


def youify(content: str) -> str:
    """'User is allergic to cashews' → 'you're allergic to cashews', for asking about it."""
    text = (content or "").strip().rstrip(".")
    for pattern, repl in ((r"^(?:the )?user is\b", "you're"), (r"^(?:the )?user has\b", "you have"),
                          (r"^(?:the )?user's\b", "your"), (r"^(?:the )?user\b", "you"),
                          (r"\bthe user's\b", "your"), (r"\bthe user\b", "you"), (r"\buser's\b", "your")):
        text = re.sub(pattern, repl, text, flags=re.IGNORECASE)
    return text


def _waiting(db: Session):
    now = datetime.utcnow()
    return db.query(Fact).filter(Fact.trust == _trust.UNCONFIRMED, Fact.expires_at > now)


def resolve_answer(db: Session, memory, prev_reply: Optional[str], user_message: str) -> Optional[str]:
    """The user answered Luna's memory question: confirm or forget the fact. Returns a note for the prompt so
    Luna acknowledges it, or None when this message isn't an answer."""
    if not prev_reply or not _ASKED_RE.search(prev_reply):
        return None
    asked = (_waiting(db).filter(Fact.asked_at != None, Fact.asked_at >= datetime.utcnow() - ANSWER_WINDOW)  # noqa: E711
             .order_by(Fact.asked_at.desc()).first())
    if not asked:
        return None
    message = (user_message or "").strip()
    if _NO_RE.search(message):
        memory.forget_fact(asked.id)
        logger.info("User said no: forgot %r", asked.content)
        return (f"The user said no to remembering that {youify(asked.content)}, so it is forgotten. "
                "Acknowledge in a few words (e.g. \"Got it, I won't remember that.\") and go on with whatever else "
                "they said.")
    if _YES_RE.search(message):
        memory.confirm_fact(asked.id)
        return (f"The user confirmed: {youify(asked.content)}. It's now saved. Acknowledge in a few words "
                "(e.g. \"Got it, I'll remember that.\") and go on with whatever else they said.")
    return None


def question_block(db: Session) -> tuple[str, Optional[int]]:
    """A prompt section asking Luna to check one inferred memory with the user, and its fact id; ("", None)
    when there's nothing to ask or a question was asked recently."""
    now = datetime.utcnow()
    last = db.query(Fact.asked_at).filter(Fact.asked_at != None).order_by(Fact.asked_at.desc()).first()  # noqa: E711
    if last and last[0] and now - last[0] < ASK_GAP:
        return "", None
    stamp = time.time()
    for fact in _waiting(db).filter(Fact.asked_at == None).order_by(Fact.importance.desc(), Fact.id.desc()):  # noqa: E711
        recent = [t for t in _offers.get(fact.id, []) if stamp - t < ASK_GAP.total_seconds()]
        _offers[fact.id] = recent
        if len(recent) >= OFFERS_BEFORE_PAUSE:
            continue
        recent.append(stamp)
        return ("## One thing to check with the user\n"
                f"You picked up from an earlier conversation that {youify(fact.content)}, but they never said it "
                "outright, so you don't treat it as true yet. After answering their message fully, end your reply "
                f"with one short, natural question asking whether to remember it, e.g. \"By the way, should I "
                f"remember that {youify(fact.content)}?\" Skip it if the moment is wrong (they're upset, in a hurry, "
                "or this is an urgent task); don't mention it otherwise."), fact.id
    return "", None


def note_asked(db: Session, fact_id: Optional[int], reply: str) -> bool:
    """Record that Luna asked (only if the reply really did), so she never asks about it again."""
    if not fact_id or not _ASKED_RE.search(reply or ""):
        return False
    fact = db.query(Fact).filter_by(id=fact_id).first()
    if not fact:
        return False
    fact.asked_at = datetime.utcnow()
    db.commit()
    _offers.pop(fact_id, None)
    logger.info("Asked the user to confirm: %r", fact.content)
    return True
