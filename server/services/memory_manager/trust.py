"""How far Luna trusts a memory, decided when it is saved.

Most of what Luna saves is inferred from conversation, and an inference can be wrong: a one-word message
became "User's name is Candace", test chats became a cashew allergy. So:

  * Said outright ("I'm allergic to cashews", "my sister is Maya", "I love jazz"): saved and used at once.
  * Inferred identity, health or people facts start "unconfirmed": Luna doesn't use them until the user says
    yes when asked once, or the same thing comes up again in another conversation.
  * Inferred interests start as "candidate": a question about instant ramen is not a love of ramen. They
    become preferences only when they come up again on a different day.

Waiting facts are stored inactive, so nothing that builds a prompt can see them, and expire after
WAIT_DAYS if nothing backs them up.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Optional

UNCONFIRMED = "unconfirmed"
CANDIDATE = "candidate"
CONFIRMED = "confirmed"
PENDING = (UNCONFIRMED, CANDIDATE)
WAIT_DAYS = 30

_IDENTITY_RE = re.compile(
    r"\b(?:name is|named|called|years? old|birthday|born|lives? in|living in|moved to|is from|comes? from|grew up|"
    r"nationality|citizen|works? (?:at|as|for|in)|job|employ|studies|studying|student|degree|major|graduat|"
    r"religio|gender|pronouns|married|engaged|divorced|single)\b", re.IGNORECASE)
_HEALTH_RE = re.compile(
    r"\b(?:allerg\w*|intoleran\w*|diagnos\w*|medication|medicine|prescri\w*|disorder|disease|illness|condition|"
    r"asthma|diabet\w*|pregnan\w*|surgery|injur\w*|therap\w*|depress\w*|anxiety|adhd|autis\w*|"
    r"blood pressure|vegan|vegetarian|halal|kosher|gluten|lactose)\b", re.IGNORECASE)
_PEOPLE_RE = re.compile(
    r"\b(?:mom|mum|mother|dad|father|sister|brother|sibling|wife|husband|partner|girlfriend|boyfriend|friend|"
    r"roommate|flatmate|son|daughter|kids?|children|boss|manager|colleague|coworker|dog|cat|pet|puppy|kitten)s?\b",
    re.IGNORECASE)
_INTEREST_RE = re.compile(
    r"\b(?:likes?|loves?|enjoys?|prefers?|interested in|interest in|is into|fan of|favou?rite|hates?|dislikes?|"
    r"wants? to (?:learn|try)|curious about)\b", re.IGNORECASE)

# A first-person statement, not a question: "I'm allergic to…", "my dog is…", "I love…", "call me…".
_STATED_RE = re.compile(
    r"^\W*(?:(?:yeah|yes|well|actually|also|and|but|oh|so|now|btw|by the way|just so you know|fyi|no)[\s,]+)*"
    r"(?:i|i'm|im|i've|ive|i'd|i'll|my|me|call me|remember|(?:never|don'?t|do not) (?:ever )?forget|note that|for the record)\b"
    # Putting Luna right is saying it outright: "Wrong, it's December 5th" left the birthday waiting to be confirmed.
    r"|^\W*(?:wrong|no|nope|nah|incorrect|not (?:quite|really|right))\b[\s,]+(?:it'?s|it is|that'?s)\b", re.IGNORECASE)
# What went on between the user and Luna, or a mood with nothing in it: chat, not something to know about a person.
_CHAT_RE = re.compile(
    r"^(?:the )?user (?:(?:has |had )?(?:greeted|thanked|requested|mentioned|corrected|confirmed|clarified|acknowledged)\b"
    r"|(?:had|has|is having) a (?:(?:conversation|chat|question) (?:about|with|on)|song)\b|(?:was |is )?ask(?:ed|ing)\b|is referring\b"
    r"|(?:introduced|is introducing|told|instructed|talked|spoke|is talking|is testing|tested)\b.*\bluna\b"
    r"|felt (?:neutral|nothing|fine)\b)"
    r"|\b(?:by|from|with) luna\b|\b(?:voice agent|assistant)\b.*\bluna\b", re.IGNORECASE)


def is_chatter(content: str) -> bool:
    """"User greeted Luna with 'Hello'", "User asked to play …": true of the chat, not worth keeping about the user."""
    return bool(_CHAT_RE.search(" ".join((content or "").split())))
_SENTENCE_END = re.compile(r"[.!?\n]")


def sentence_of(quote: str, user_text: str) -> str:
    """The whole sentence of the user's that the quote came from ("allergic to cashews" → "Btw I'm allergic to
    cashews"), since the extractor often quotes only part of it."""
    quote = " ".join((quote or "").split())
    text = " ".join((user_text or "").replace("\n", " . ").split())
    at = text.lower().find(quote.lower()) if quote else -1
    if at < 0:
        return quote
    starts = [m.end() for m in _SENTENCE_END.finditer(text, 0, at)]
    end = _SENTENCE_END.search(text, at + len(quote))
    return text[starts[-1] if starts else 0:end.start() if end else len(text)].strip()


def is_stated(sentence: str) -> bool:
    """The user's own words state it about themselves ("I'm…", "my…", "call me…"), rather than Luna inferring it
    from a request or question ("how do I make ramen")."""
    return bool(_STATED_RE.search((sentence or "").strip()))


def is_sensitive(content: str, category: str) -> bool:
    """Identity, health or the people (and pets) in the user's life: costly to get wrong."""
    return (category in ("relationship", "health") or bool(_HEALTH_RE.search(content))
            or (category == "personal" and bool(_IDENTITY_RE.search(content)))
            or bool(_PEOPLE_RE.search(content)) and category in ("personal", "relationship"))


def initial_trust(content: str, category: str, memory_type: str, stated: bool) -> Optional[str]:
    """None to use it now, or the state it waits in. Only lasting inferences wait: moments, short-lived context
    and anything said outright are used as they are."""
    if stated or memory_type not in ("long", "persistent"):
        return None
    from server.services.media.music_taste import favourite_in
    if favourite_in(content):
        return None             # a named favourite is never guessed from a play request, and costs little if wrong
    if is_sensitive(content, category):
        return UNCONFIRMED
    if category == "preference" or _INTEREST_RE.search(content):
        return CANDIDATE
    return None


def backs_up(fact, conversation_id: Optional[int], now: datetime, stated: bool) -> bool:
    """Does mentioning a waiting fact again promote it? Said outright always does; an unconfirmed fact needs another
    conversation, an interest another day (a chat that keeps mentioning ramen is still one interest)."""
    if stated:
        return True
    if fact.trust == UNCONFIRMED:
        return conversation_id is not None and conversation_id != fact.source_conversation_id
    if fact.trust == CANDIDATE:
        return bool(fact.created_at) and fact.created_at.date() != now.date()
    return False


def wait_until(now: datetime) -> datetime:
    return now + timedelta(days=WAIT_DAYS)


def lasting_expiry(memory_type: str, now: datetime) -> Optional[datetime]:
    """The expiry a promoted fact gets: the one it would have had if it had been trusted from the start."""
    if memory_type == "persistent":
        return now + timedelta(days=3)
    if memory_type == "short":
        return now + timedelta(days=30)
    return None
