"""The song that was meant, when the microphone wrote something else.

Speech recognition hears "Jujubee by Anirudh Ravichander" as "Juzubi by Aniro Travi Chandra". Luna has a record of
what the user plays, so a request is compared, by sound, with the songs and artists in it before Spotify is asked.
"""
from __future__ import annotations

import logging
import re
import time
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

CACHE_S = 600
MAX_ROWS = 4000
_PLAYED_RE = re.compile(r"^Listening to (?P<title>.+) by (?P<artists>.+)$")
_EXTRA_RE = re.compile(r"\s*[\(\[][^)\]]*[\)\]]|\s+-\s+(?:from|remaster|feat|single|radio|live|\d{4}).*$", re.I)
_SOUNDS = ((r"ph", "f"), (r"[dt]h", "t"), (r"ch|sh", "x"), (r"ee|ey|ie|y", "i"), (r"oo", "u"), (r"z", "j"), (r"w", "v"),
           (r"[cqgk]+", "k"), (r"d", "t"), (r"p", "b"), (r"(.)\1+", r"\1"))


@dataclass(frozen=True)
class Track:
    title: str
    artists: tuple[str, ...]
    plays: int = 1

    @property
    def query(self) -> str:
        return f"{self.title} by {self.artists[0]}" if self.artists else self.title


def sound(text: str) -> str:
    """Spelling reduced to how it sounds, without spaces: "Aniro Travi Chandra" and "Anirudh Ravichander" come close."""
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    plain = re.sub(r"[^a-z0-9]", "", plain)
    for rule, to in _SOUNDS:
        plain = re.sub(rule, to, plain)
    return plain


def alike(a: str, b: str) -> float:
    a, b = sound(a), sound(b)
    return SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def artist_alike(said: str, artist: str) -> float:
    """People say "Anirudh" for "Anirudh Ravichander": a single word is also compared with each of the names."""
    parts = artist.split() if len(said.split()) == 1 else []
    return max([alike(said, artist)] + [alike(said, p) - 0.02 for p in parts if len(p) > 3])


def split_request(query: str) -> tuple[str, str]:
    """("jujubi", "aniro travichandran") from "jujubi by aniro travichandran from the movie jailer"."""
    text = " ".join((query or "").split()).strip(" .?!")
    text = re.sub(r"\s*,?\s*\b(?:from|in|of)\s+the\s+(?:movie|film|album)\b.*$", "", text, flags=re.I)
    text = re.sub(r"^(?:the\s+)?(?:(?:song|track|album)\s+(?:(?:is\s+)?(?:called|named)\s+(?:as\s+)?)?|one\s+(?:called|named)\s+)", "", text, flags=re.I) or text
    parts = re.split(r"\s+by\s+", text, maxsplit=1, flags=re.I)
    return (parts[0].strip(" ,\"'“”"), parts[1].strip(" ,\"'“”")) if len(parts) == 2 else (text.strip(" ,\"'“”"), "")


def _from_artist(query: str, artists: list[str]) -> str:
    """"One name from Manerut" is "One name by Manerut" when that sounds like someone the user plays."""
    m = re.match(r"^(.{2,60})\s+from\s+([^.?!]{3,40})$", query.strip(" .?!"), re.I)
    if m and " by " not in query.lower() and max((artist_alike(m[2], a) for a in artists), default=0) >= 0.6:
        return f"{m[1]} by {m[2]}"
    return query


_cache: tuple[float, list[Track]] = (0.0, [])


def played(db: Session | None = None) -> list[Track]:
    """Everything the user has played, most played first."""
    global _cache
    if _cache[1] and time.monotonic() - _cache[0] < CACHE_S:
        return _cache[1]
    from server.models.database import SessionLocal
    from server.services.activity.activity_tracker import SPOTIFY_ACTIVITY_MARKER, Activity

    own = db is None
    db = db or SessionLocal()
    try:
        rows = (db.query(Activity.title).filter(Activity.description == SPOTIFY_ACTIVITY_MARKER)
                .order_by(Activity.id.desc()).limit(MAX_ROWS).all())
    finally:
        if own:
            db.close()
    counts: dict[tuple, int] = {}
    for (title,) in rows:
        m = _PLAYED_RE.match(title or "")
        if m:
            key = (_EXTRA_RE.sub("", m["title"]).strip() or m["title"], tuple(a.strip() for a in m["artists"].split(",") if a.strip()))
            counts[key] = counts.get(key, 0) + 1
    tracks = [Track(t, a, n) for (t, a), n in sorted(counts.items(), key=lambda x: -x[1])]
    _cache = (time.monotonic(), tracks)
    return tracks


def _same_song(title: str, artist: str, tracks: list[Track], known: bool) -> Track | None:
    """The played song these misheard names stand for. known: the artist was heard right, so it's one of theirs."""
    best, best_score = None, 0.0
    size = len(sound(title))
    for track in tracks:
        of_title = alike(title, track.title)
        of_artist = max((artist_alike(artist, a) for a in track.artists), default=0.0) if artist else 0.0
        score = of_title * 0.65 + of_artist * 0.35 if artist else of_title
        if not artist:
            fits = of_title >= (0.8 if size >= 5 else 0.95)
        elif known:
            fits = of_title >= 0.6 and of_artist >= 0.9
        else:
            # "Misei Murke by Boctomelog": the artist is lost, but a long title they often play says enough. A short
            # one doesn't: "Hello by Adele" is not the other Hello.
            fits = (of_title >= 0.6 and of_artist >= 0.6 and score >= 0.68) or (of_title >= 0.8 and size >= 6) \
                or (of_title >= 0.7 and size >= 8 and track.plays >= 3)
        if fits and score > best_score:         # the list is most played first, so a tie goes to the usual one
            best, best_score = track, score
    return best


def known_song(name: str, tracks: list[Track] | None = None) -> Track | None:
    """The song the user plays that this (perhaps misheard) name means, or None. For saving a name, not for playing."""
    tracks = played() if tracks is None else tracks
    title, artist = split_request(name)
    if not title:
        return None
    known = bool(artist) and any(artist_alike(artist, a) >= 0.95 for t in tracks for a in t.artists)
    return _same_song(title, artist, tracks, known)


def meant(query: str, tracks: list[Track]) -> str:
    """The request with the names put right, or as it was when nothing played before sounds like it."""
    plays: dict[str, int] = {}
    for t in tracks:
        for a in t.artists:
            plays[a] = plays.get(a, 0) + t.plays
    title, artist = split_request(_from_artist(query, list(plays)))
    if not title:
        return query
    known = bool(artist) and any(artist_alike(artist, a) >= 0.95 for a in plays)
    best = _same_song(title, artist, tracks, known)
    if best:
        if sound(best.title) != sound(title) or artist:
            logger.info("Music request %r taken as %r", query, best.query)
        return best.query
    who = artist or title
    # Between two names that sound alike, the one played more.
    close = max(plays, key=lambda a: artist_alike(who, a) + min(plays[a], 60) / 400, default=None)
    # Someone played once or twice isn't who was meant: "Coldplay" is not Kodak Black.
    if close and len(sound(who)) >= 5 and artist_alike(who, close) >= (0.75 if artist else 0.78) and (plays[close] >= 3 or artist_alike(who, close) >= 0.95):
        return f"{title} by {close}" if artist else close
    return query


# ── Learning how the user says a name ─────────────────────────────────────────
# "Juzubi" was heard, Jujubee was played, "yes, that's the one": from then on "Juzubi" is Jujubee.

REPLY_S = 600            # a verdict this long after the song started is still about it
_YES_RE = re.compile(
    r"\b(?:that'?s|this is|it'?s|yes|yeah|yep|yup|finally|exactly)\b[\s,.!]*(?:that'?s|this is|it'?s)?[\s,.!]*(?:the\s+)?"
    r"(?:the one|it\b(?=\W*$)|right(?: one| song)?\b|correct|what i (?:meant|wanted|said|asked for)|the song i)"
    r"|\b(?:good|great|nice|amazing|awesome|perfect|right|correct|best|love(?:ly)?|banger)\s+(?:song|track|one|music|choice|pick|job)\b"
    r"|\b(?:love|like|enjoy)(?:ing)?\s+(?:this|that|the)\s+(?:song|track|one|music)\b"
    r"|\byou (?:got|nailed|found) (?:it|the right)\b|\b(?:good|great|nice) (?:job|work)\b"
    r"|^\W*(?:(?:yes|yeah|yep|yup|perfect|exactly|nice|great|awesome|finally|correct|love it|good)\W*)+(?:thanks?(?: you)?|luna|bro|buddy|man)?\W*$", re.I)
_NO_RE = re.compile(
    r"\b(?:wrong|different|not (?:the|this|that|it|what|from|quite|right)|isn'?t (?:the|this|that|it|what|right)|never mind|"
    r"no\b(?! (?:doubt|problem|way))|didn'?t|but\b|another|instead|stop)", re.I)
_NAMES_RE = re.compile(
    r"\b(?:the\s+)?(?:song|track|it|one|name)(?:\s+(?:is|i\s+(?:mean|meant|want(?:ed)?|said)(?:\s+is)?)|'s)\s+(?:actually\s+|really\s+)?"
    r"(?:called|named)\s+(?:as\s+)?(?P<name>.{2,90})$", re.I)


@dataclass
class _Play:
    asked: str
    title: str
    artist: str
    at: float
    wrong: bool = False


_plays: list[_Play] = []


def remember_play(asked: str, title: str, artist: str) -> None:
    """What was asked for and what started, so the user's next words can say whether it was right."""
    _plays.append(_Play(asked, title, artist, time.monotonic()))
    del _plays[:-8]


def recent_play() -> _Play | None:
    return _plays[-1] if _plays and time.monotonic() - _plays[-1].at < REPLY_S else None


def turned_down() -> set[tuple[str, str]]:
    """Songs the user just said were wrong: not to be offered again straight away."""
    return {(p.title, p.artist) for p in _plays if p.wrong and time.monotonic() - p.at < REPLY_S}


def verdict(message: str) -> bool | None:
    """True: "that's the one". False: "wrong song". None: it says neither."""
    text = " ".join((message or "").replace("’", "'").split())
    if not text or len(text.split()) > 20 or "?" in text:
        return None
    if _NO_RE.search(text):
        return False if re.search(r"\b(?:song|track|one|it|this|that|play(?:ed)?|album|mean[t]?)\b|^\W*no\W*$", text, re.I) else None
    return True if _YES_RE.search(text) else None


def name_given(message: str) -> str | None:
    """"Buddy, the song is actually called Jujubi by Anirudh": the name, to play. Only right after a song."""
    m = _NAMES_RE.search(" ".join((message or "").replace("’", "'").split()).strip(" .?!"))
    return m["name"].strip() if m and recent_play() else None


def learn(message: str, db: Session) -> list[tuple[str, str]]:
    """Act on the user's verdict. Returns the (heard, song) pairs learned from it."""
    last = recent_play()
    said = verdict(message) if last else None
    if said is None:
        return []
    from server.models.database import HeardName

    if said is False:
        last.wrong = True
        heard = sound(split_request(last.asked)[0])
        # It was learned once and turned out wrong: forget it.
        db.query(HeardName).filter(HeardName.sound == heard, HeardName.title == last.title).delete()
        db.commit()
        return []
    learned = []
    for p in reversed(_plays):
        if time.monotonic() - p.at > REPLY_S or (p is not last and not p.wrong):
            break                                  # an earlier song that was fine is another request
        name = split_request(p.asked)[0]
        key = sound(name)
        # The same sound needs no note. For a try before this one, only if it was the same name misheard, not another song.
        if not key or key == sound(last.title) or len(name) > 60 or (p is not last and alike(name, last.title) < 0.45):
            continue
        row = db.query(HeardName).filter(HeardName.sound == key).first()
        if row is None:
            row = HeardName(sound=key, heard=name, times=0)
            db.add(row)
        row.title, row.artist, row.times = last.title, last.artist, (row.times or 0) + 1
        learned.append((name, last.title))
    db.commit()
    if learned:
        logger.info("Learned how these are said: %s", learned)
    return learned


def learned_for(query: str, db: Session | None = None) -> str | None:
    """The song the user confirmed for this name before, else None."""
    from server.models.database import HeardName, SessionLocal

    key = sound(split_request(query)[0])
    if not key:
        return None
    own = db is None
    db = db or SessionLocal()
    try:
        row = db.query(HeardName).filter(HeardName.sound == key).first()
        if row is None and len(key) >= 6:
            row = max(db.query(HeardName).limit(500).all(), key=lambda r: SequenceMatcher(None, key, r.sound).ratio(), default=None)
            if row is not None and SequenceMatcher(None, key, row.sound).ratio() < 0.9:
                row = None
        return f"{row.title} by {row.artist}" if row else None
    finally:
        if own:
            db.close()
