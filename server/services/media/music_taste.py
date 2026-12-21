"""What "my favourite song", "that song" and "something I like" mean when the user asks for music.

Spotify only matches words, so "play my favorite song" used to play a track that is literally called that.
resolve() turns those into the real song first, from what Luna remembers and what was just talked about.
"""
from __future__ import annotations

import logging
import random
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_KINDS = {"song": "song", "songs": "song", "track": "song", "tracks": "song", "music": "song", "tune": "song",
          "one": "song", "artist": "artist", "singer": "artist", "band": "artist", "album": "album",
          "playlist": "playlist"}
_KIND_WORDS = "|".join(_KINDS)
_FAVOURITE = r"(?:(?:all[- ]time|absolute|most)\s+)?(?:fav(?:e|s|ou?rites?)?|best loved)"

# The whole request, so a song really called "My Favorite Things" or "My Favourite Song by Kairo X" still plays.
_ASKS_FAVOURITE = re.compile(
    rf"^(?:(?:one|some|any)\s+of\s+)?(?:my|our)\s+{_FAVOURITE}(?:\s+({_KIND_WORDS}))?(?:\s+(?:again|ever|of all time))?$"
    rf"|^(?:the\s+)?({_KIND_WORDS})\s+(?:that\s+)?i\s+(?:really\s+)?(?:love|like)(?:\s+(?:the\s+)?(?:most|best))$", re.I)
_ASKS_LIKED = re.compile(
    rf"^(?:something|anything|some|(?:a|any|some)?\s*(?:{_KIND_WORDS}))\s+(?:that\s+|which\s+)?"
    r"(?:i|i'd|i would|i'll)\s+(?:really\s+)?(?:like|love|enjoy)$"
    rf"|^(?:something|anything|some|an?|any)\s+(?:really\s+)?(?:good|nice|great|cool|gppd)(?:\s+(?:{_KIND_WORDS}))?(?:\s+i\s+mean[t]?)?$", re.I)
_POINTS_BACK = re.compile(
    r"^(?:it|that|this|that one|this one|the same(?: one| song| track)?|(?:that|this|the)\s+(?:song|track|one)"
    r"(?:\s+(?:that\s+)?(?:i|you|we)\s+(?:just\s+)?(?:said|told you|mentioned|meant|named|asked for|talked about))?)"
    r"(?:\s+again)?$", re.I)

_IS_FAVOURITE = (
    re.compile(rf"^(?:the )?user'?s\s+{_FAVOURITE}\s+({_KIND_WORDS})\s+(?:is|=)\s+(?P<value>.+)$", re.I),
    re.compile(rf"\bthat\s+(?P<value>.+?)\s+is\s+(?:their|his|her|the user'?s)\s+{_FAVOURITE}\s+({_KIND_WORDS})\b", re.I),
)
_LIKES_SONG = re.compile(r"^(?:the )?user\s+(?:really\s+)?(?:likes|loves|enjoys)\s+the\s+(?:song|track)\s+(?P<value>.+)$",
                         re.I)
_NAMED_SONG = re.compile(r"[\"“]([^\"“”\n]{2,80})[\"”](?:\s+by\s+([^\n.!?,—]{2,60}))?")
_PLAY_TAG = re.compile(r"\[SPOTIFY:([^\]]+)\]")
_USER_PLAY = re.compile(r"\b(?:play|queue)\s+(?:me\s+)?(?:the\s+song\s+)?(.{2,90}?\s+by\s+[^.?!\n]{2,60})", re.I)


@dataclass(frozen=True)
class Pick:
    query: Optional[str]        # what to search for; None when it can't be worked out
    why: str = ""               # "favourite" | "liked" | "context"
    kind: str = "song"


def _clean(value: str) -> str:
    value = re.sub(r"\s+on\s+\d{4}-\d\d-\d\d\b.*$", "", value.strip().rstrip(".!"))
    value = re.sub(r"(?<=\w),(?=\w)", "", value)                      # "Murru,ku": a slip of the pen, not a list
    return " ".join(re.sub(r"[\"“”]|(?<!\w)'|'(?!\w)", "", value).split())


def favourite_in(content: str) -> Optional[tuple[str, str]]:
    """("song", "Meesa Murruku by Hip Hop Tamizha") from a memory that names a favourite, else None."""
    for rule in _IS_FAVOURITE:
        m = rule.search(" ".join((content or "").replace("’", "'").split()))
        if m:
            value = _clean(m["value"])
            if value and not value.lower().startswith("not "):
                return _KINDS[next(g for g in m.groups() if g and g.lower() in _KINDS).lower()], value
    return None


def called_favourite(quote: str, conversation: str) -> bool:
    """The user really said favourite: in the sentence itself, or answering Luna's question about it. Asking for a song
    three times isn't saying so: that once replaced the real favourite."""
    says = re.compile(r"\bfav(?:e|s|ou?rite)?s?\b|\bbest\b|\bmost\b", re.I)
    text = " ".join((conversation or "").split())
    at = text.lower().find(" ".join((quote or "").lower().split()))
    if at < 0 or not quote:
        return bool(says.search(quote or ""))
    start = max([0] + [i + len(mark) for mark in (". ", "? ", "! ", "User:", "Assistant:", "Luna:") if (i := text.rfind(mark, 0, at)) >= 0])
    end = min((i for i in (text.find(mark, at + len(quote)) for mark in (". ", "? ", "! ")) if i >= 0), default=len(text))
    asked = re.search(r"[^.?!]*\?\s*(?:User:)?\s*$", text[:start])
    return bool(says.search(text[start:end]) or (asked and says.search(asked.group(0))))


_MEANT_THE_WORDS = re.compile(rf"\bnot\s+literally\b|\bi\s+mean[t]?\s+my\s+{_FAVOURITE}(?:\s+(?:{_KIND_WORDS}))?(?!\s+(?:is|called|was))", re.I)
_POINTS = re.compile(rf"\b(?:this|that|it)(?:(?:'s|\s+is|\s+was)|\s+(?:one|song|track)(?:'s|\s+is))\s+(?:(?:really|actually|still|probably|definitely|just|also|now)\s+)*"
                     rf"(?:my|the\s+best)\b|\bmy\s+{_FAVOURITE}\s+(?:(?:{_KIND_WORDS})\s+)?is\s+(?:this|that)\b", re.I)


def named_by_user(name: str, sentence: str, user_text: str) -> bool:
    """The user named this favourite. "Barry, I meant my favorite song, not literally", said about a song by Kairo X
    that Luna had wrongly put on, once became "favorite song: Barry by Kairo X"."""
    from server.services.media.music_names import alike, known_song, split_request

    sentence = (sentence or "").replace("’", "'")
    if _MEANT_THE_WORDS.search(sentence):
        return False
    title, artist = split_request(name)

    def said(what: str, where: str) -> bool:
        words = re.findall(r"\w+", where.lower())
        wanted = [w for w in re.findall(r"\w+", what.lower()) if len(w) > 2] or re.findall(r"\w+", what.lower())
        hits = sum(any(w == x or alike(w, x) >= 0.6 for x in words) for w in wanted)
        return bool(wanted) and hits >= len(wanted) / 2

    if not said(title, sentence):
        # "That's my favourite", with the song in Luna's words. Not "play my favourite song" or "I don't like this",
        # said to a song she had put on by mistake: that made Baarish both the favourite and a song they dislike.
        return bool(_POINTS.search(sentence))
    return not artist or said(artist, user_text) or known_song(name) is not None


def put_right(content: str) -> str:
    """A favourite song saved under its real name when speech recognition misspelled one the user plays:
    "Misei Murke by Boctomelog" is Meesaya Murukku by Hiphop Tamizha."""
    from server.services.media.music_names import known_song

    found = favourite_in(content)
    if not found or found[0] != "song":
        return content
    song = known_song(found[1])
    if song is None or song.query == found[1]:
        return content
    logger.info("Favourite song %r saved as %r, which the user plays", found[1], song.query)
    return f"User's favorite song is {song.query}"


_NOT_FAVOURITE = re.compile(rf"\b(?:not|isn'?t|never(?:\s+been)?)\s+(?:really\s+|actually\s+)?my\s+{_FAVOURITE}\b", re.I)


async def not_favourite(message: str, db: Session) -> Optional[str]:
    """"That's not my favorite song" right after it was played as one: put the favourite before it back."""
    from server.models.database import Fact
    from server.services.memory_manager import MemoryManager
    from server.services.media.music_names import alike, recent_play

    last = recent_play()
    if not last or not _NOT_FAVOURITE.search((message or "").replace("’", "'")):
        return None
    wrong = next(((f, found[1]) for f in _facts(db, waiting=True) if (found := favourite_in(f.content)) and found[0] == "song"), None)
    if not wrong or alike(wrong[1].split(" by ")[0], last.title) < 0.6:
        return None
    fact, name = wrong
    before = next((f for f in db.query(Fact).filter(Fact.superseded_by == fact.id).order_by(Fact.updated_at.desc())
                   if (found := favourite_in(f.content)) and alike(found[1].split(" by ")[0], last.title) < 0.6), None)
    memory = MemoryManager(db)
    await memory.edit_fact(fact.id, content=f"User likes the song {name}")
    if before is None:
        return "Sorry, I had that wrong. Which song is your favorite?"
    before.superseded_by = None
    await memory.edit_fact(before.id, content=before.content)
    title, _, artist = favourite_in(before.content)[1].partition(" by ")
    return f'Sorry, I had that wrong. Your favorite is "{title}"{f" by {artist}" if artist else ""}. Want me to play it?'


def _facts(db: Session, waiting: bool) -> list:
    from server.models.database import Fact
    from server.services.memory_manager.trust import PENDING

    now = datetime.utcnow()
    usable = Fact.is_active.is_(True)
    if waiting:                     # a favourite Luna half-heard is still a better guess than a literal search
        usable = usable | Fact.trust.in_(PENDING)
    return (db.query(Fact)
            .filter(usable, Fact.superseded_by.is_(None), Fact.is_private.is_(False),
                    (Fact.expires_at.is_(None)) | (Fact.expires_at > now))
            .order_by(Fact.updated_at.desc(), Fact.id.desc()).all())


def favourite(db: Session, kind: str = "song") -> Optional[str]:
    """The newest favourite of this kind the user named."""
    for fact in _facts(db, waiting=True):
        found = favourite_in(fact.content)
        if found and found[0] == kind:
            return found[1]
    return None


def _liked(db: Session) -> list[str]:
    songs = []
    for fact in _facts(db, waiting=True):
        m = _LIKES_SONG.match(" ".join((fact.content or "").split()))
        value = _clean(m["value"]) if m else ""
        if value and value.lower() not in {s.lower() for s in songs}:
            songs.append(value)
    best = favourite(db)
    return songs + [best] if best and best.lower() not in {s.lower() for s in songs} else songs


def _last_named(history: list[dict] | None) -> Optional[str]:
    """The song most recently named in the conversation, newest message first."""
    for turn in reversed([m for m in (history or []) if m.get("content")][-8:]):
        text = turn["content"].replace("’", "'")
        tag = _PLAY_TAG.findall(text)
        if tag:
            return tag[-1].strip()
        if turn.get("role") == "assistant":
            named = _NAMED_SONG.findall(text)
            if named:
                title, artist = named[-1]
                return f"{title.strip()} by {artist.strip()}" if artist else title.strip()
        else:
            asked = _USER_PLAY.search(text)
            if asked:
                return asked.group(1).strip()
    return None


def resolve(query: str | None, db: Session | None = None, history: list[dict] | None = None) -> Optional[Pick]:
    """What a music request means when it isn't a name. None: it is a name, search for it as it is."""
    text = " ".join((query or "").replace("’", "'").split()).strip(" .?!")
    if not text:
        return None
    if _POINTS_BACK.match(text):
        return Pick(_last_named(history), "context")
    asked = _ASKS_FAVOURITE.match(text)
    if not asked and not _ASKS_LIKED.match(text):
        return None

    from server.models.database import SessionLocal
    own = db is None
    db = db or SessionLocal()
    try:
        if asked:
            kind = _KINDS.get((asked.group(1) or asked.group(2) or "song").lower(), "song")
            return Pick(favourite(db, kind), "favourite", kind)
        songs = _liked(db)
        if len(songs) < 8:                  # what they play most says as much as what they said they like
            from server.services.media.music_names import played
            songs += [t.query for t in played(db)[:12]]
        return Pick(random.choice(songs) if songs else None, "liked")
    finally:
        if own:
            db.close()


def unknown_reply(pick: Pick) -> str:
    if pick.why == "context":
        return "Which song do you mean?"
    if pick.why == "liked":
        return "I don't know your taste yet. Tell me a song or artist you like and I'll remember it."
    return f"I don't know your favorite {pick.kind} yet. Which one is it? I'll remember it."
