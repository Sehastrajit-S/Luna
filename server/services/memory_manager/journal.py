"""Luna's journal of your days: one entry a day and a roll-up a week, kept on the Library's Journal shelf.

Each night the day that ended is written up from what Luna already has, without any model call (so it never
wakes the PC's model): what you talked about, what you did, what you cooked, the music, your calendar and
tasks, and what Luna learned about you. Entries are Library documents, so they are searched like everything
else, and "what did I do last Saturday" reads that day's entry (journal_block), or composes it on the spot for
today and days before the journal existed.

Entries are written once; yesterday's is rewritten the next night too, so late data (a summary written when a
conversation went quiet after midnight) is included. Days with nothing in them get no entry.
"""
from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import date as Date, datetime, time, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

SHELF = "journal"
BACKFILL_DAYS = 7
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december"]
_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _tz():
    from server.services.location.geo import user_tz
    return user_tz()


def _bounds(day: Date, tz) -> tuple[datetime, datetime]:
    """The user's day as naive-UTC [start, end), the way times are stored."""
    start = datetime.combine(day, time.min, tz).astimezone(timezone.utc).replace(tzinfo=None)
    return start, start + timedelta(days=1)


def _clock(dt: datetime, tz) -> str:
    return dt.replace(tzinfo=timezone.utc).astimezone(tz).strftime("%H:%M")


def day_title(day: Date) -> str:
    return f"{day:%A}, {day.day} {day:%B %Y}"


def _clip(text: str, n: int = 200) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


def _discussed(summary: str) -> str:
    """The "Discussed" part of a conversation summary (or all of it), as one line."""
    text = summary or ""
    m = re.search(r"\*\*Discussed:?\*\*:?(.*?)(?:\*\*\w[^*]*\*\*|$)", text, re.S | re.I)
    part = m.group(1) if m else text
    part = re.sub(r"\*\*[^*]+\*\*:?", "", part)
    items = [re.sub(r"^\s*[-•*]\s*", "", ln).strip() for ln in part.splitlines()]
    return "; ".join(i.rstrip(".") for i in items if i)


def _conversations(db: Session, start: datetime, end: datetime, tz) -> list[str]:
    from sqlalchemy import func

    from server.models.database import Conversation, Message
    rows = (db.query(Message.conversation_id, func.min(Message.created_at))
            .join(Conversation, Conversation.id == Message.conversation_id)
            .filter(Message.created_at >= start, Message.created_at < end, Conversation.temporary.is_(False))
            .group_by(Message.conversation_id).order_by(func.min(Message.created_at)).all())
    lines = []
    for conv_id, first in rows:
        conv = db.get(Conversation, conv_id)
        about = _discussed(conv.summary) if conv and conv.summary else ""
        if not about:
            said = [_said(m.content) for m in db.query(Message).filter(
                Message.conversation_id == conv_id, Message.role == "user",
                Message.created_at >= start, Message.created_at < end).order_by(Message.id).limit(3)]
            said = [s for s in said if len(s.split()) >= 2] or [s for s in said if s]
            about = "You said: " + " / ".join(f"\"{_clip(s, 90)}\"" for s in said) if said else ""
        if about:
            lines.append(f"{_clock(first, tz)} · {_clip(about, 260)}")
    return lines


def _activities(db: Session, start: datetime, end: datetime, tz) -> tuple[list[str], list[str]]:
    """What you did (with times) and the music you played."""
    from server.services.activity.activity_tracker import SPOTIFY_ACTIVITY_MARKER, Activity
    rows = (db.query(Activity).filter(Activity.started_at < end,
                                      (Activity.completed_at == None) | (Activity.completed_at >= start),   # noqa: E711
                                      Activity.started_at >= start - timedelta(days=1))
            .order_by(Activity.started_at).all())
    did, songs = [], []
    for a in rows:
        if a.description == SPOTIFY_ACTIVITY_MARKER:
            if start <= a.started_at < end:
                songs.append(re.sub(r"^(?:Listening to|Playing)\s+", "", a.title or "").strip())
            continue
        if a.status == "abandoned" or not (a.title or "").strip():
            continue
        t0 = max(a.started_at, start)
        t1 = a.completed_at if a.completed_at and a.completed_at < end else None
        span = f"{_clock(t0, tz)}–{_clock(t1, tz)}" if t1 else _clock(t0, tz)
        did.append(f"{span} · {a.title.strip()}")
    return list(dict.fromkeys(did)), songs


def _cooked(start: datetime, end: datetime) -> list[str]:
    try:
        from server.services.hud import recipes
        saved = recipes._load()
    except Exception:                                   # noqa: BLE001 — no recipes is fine
        return []
    s, e = start.replace(tzinfo=timezone.utc).timestamp(), end.replace(tzinfo=timezone.utc).timestamp()
    out = []
    for r in saved:
        when = float(r.get("updated") or r.get("created") or 0)
        if s <= when < e:
            out.append(f"{r.get('title') or r.get('request') or 'A recipe'}"
                       f"{' (cooked it)' if r.get('cooked') or r.get('status') == 'done' else ' (looked it up)'}")
    return out


def _calendar_and_tasks(db: Session, start: datetime, end: datetime, tz) -> tuple[list[str], list[str]]:
    from server.models.database import CalendarEvent, Task
    events = [f"{_clock(ev.start_datetime, tz)} · {ev.title}" for ev in db.query(CalendarEvent).filter(
        CalendarEvent.start_datetime >= start, CalendarEvent.start_datetime < end).order_by(CalendarEvent.start_datetime)]
    tasks = [f"Finished: {t.title}" for t in db.query(Task).filter(Task.completed_at >= start, Task.completed_at < end)]
    tasks += [f"Added: {t.title}" for t in db.query(Task).filter(Task.created_at >= start, Task.created_at < end)
              if not (t.completed_at and start <= t.completed_at < end)]
    return events, tasks


# "User asked Luna to play music" is a request (already under Talked about), not something learned about you.
_REQUEST_FACT = re.compile(r"^(?:the )?user (?:asked|requested|told|wanted) luna\b", re.IGNORECASE)


def _learned(db: Session, start: datetime, end: datetime) -> list[str]:
    """Memories from that day: lasting facts still in use, and the day's moments once they expired on their own.
    Never a forgotten one: a moment switched off before its expiry was forgotten, not expired."""
    from server.models.database import Fact
    now = datetime.utcnow()
    rows = (db.query(Fact).filter(Fact.created_at >= start, Fact.created_at < end, Fact.superseded_by == None,  # noqa: E711
                                  Fact.is_private.is_(False), Fact.category != "context",
                                  (Fact.trust == None) | (Fact.trust != "forgotten"))                           # noqa: E711
            .order_by(Fact.created_at).all())
    keep = [f for f in rows if f.is_active or (f.memory_type == "moment" and f.expires_at and f.expires_at <= now)]
    return list(dict.fromkeys(f.content for f in keep if not _REQUEST_FACT.match(f.content)))


_INJECTED = re.compile(r"^\s*[\[(]")          # "[Live camera mode …]", "(Objects detected …)": added by Luna, not said


def _said(text: str) -> str:
    """What the user actually typed or said, without the context Luna's apps attach to a message."""
    lines = [ln for ln in (text or "").splitlines() if ln.strip() and not _INJECTED.match(ln)]
    return " ".join(lines).strip()


def compose_day(db: Session, day: Date) -> Optional[dict]:
    """A day's entry: {"title", "sections": [(label, text)]}, or None when nothing happened."""
    tz = _tz()
    start, end = _bounds(day, tz)
    talked = _conversations(db, start, end, tz)
    did, songs = _activities(db, start, end, tz)
    cooked = _cooked(start, end)
    events, tasks = _calendar_and_tasks(db, start, end, tz)
    learned = _learned(db, start, end)
    music = ""
    if songs:
        top = [f"{t} ×{n}" if n > 1 else t for t, n in Counter(songs).most_common(8)]
        music = f"{len(songs)} song{'s' if len(songs) != 1 else ''}: " + "; ".join(top)
    sections = [(label, "\n".join(f"- {x}" for x in items) if isinstance(items, list) else items)
                for label, items in (("Talked about", talked), ("Did", did), ("Cooked", cooked), ("Music", music),
                                     ("Calendar", events), ("Tasks", tasks), ("Learned about you", learned))
                if items]
    if not sections:
        return None
    return {"title": day_title(day), "day": day.isoformat(), "sections": sections}


def compose_week(db: Session, monday: Date) -> Optional[dict]:
    """The week Monday–Sunday: each day in a line or two, and what Luna learned about you that week."""
    days, learned, counts = [], [], Counter()
    for i in range(7):
        day = monday + timedelta(days=i)
        entry = compose_day(db, day)
        if not entry:
            continue
        parts = dict(entry["sections"])
        firsts = [ln[2:].split(" · ", 1)[-1] for ln in (parts.get("Talked about") or "").splitlines()[:2]]
        firsts += [ln[2:].split(" · ", 1)[-1] for ln in (parts.get("Did") or "").splitlines()[:2]]
        days.append(f"- {day:%A} {day.day}: " + _clip("; ".join(firsts) or "a quiet day", 300))
        counts["conversations"] += len((parts.get("Talked about") or "").splitlines())
        counts["tasks finished"] += (parts.get("Tasks") or "").count("Finished:")
        counts["events"] += len((parts.get("Calendar") or "").splitlines())
        counts["recipes"] += len((parts.get("Cooked") or "").splitlines())
        learned += [ln[2:] for ln in (parts.get("Learned about you") or "").splitlines()]
    if not days:
        return None
    sunday = monday + timedelta(days=6)
    span = f"{monday.day}–{sunday.day} {sunday:%B %Y}" if monday.month == sunday.month else \
        f"{monday.day} {monday:%B} – {sunday.day} {sunday:%B %Y}"
    one = {"conversations": "conversation", "tasks finished": "task finished", "events": "event", "recipes": "recipe"}
    totals = ", ".join(f"{n} {one[k] if n == 1 else k}" for k, n in counts.items() if n)
    sections = [("Days", "\n".join(days))]
    if totals:
        sections.append(("In numbers", totals))
    if learned:
        sections.append(("Learned about you", "\n".join(f"- {x}" for x in dict.fromkeys(learned))))
    return {"title": f"Week of {span}", "week": monday.isoformat(), "sections": sections}


def _save(entry: dict, external_id: str) -> Optional[dict]:
    from server.services.knowledge import ingest, store
    try:
        doc = store.add_document(shelf_id=SHELF, title=entry["title"], sections=entry["sections"], source_type="text",
                                 source="Luna's journal", mime="text/plain", kind="journal", external_id=external_id)
    except ValueError:
        return None
    if not doc.get("duplicate"):
        ingest._kick()
    return doc


def write_journal(db: Session, today: Optional[Date] = None) -> dict:
    """Write the entries that are due: yesterday's (again), missing days of the last week, last week's roll-up."""
    from server.services.knowledge import store
    today = today or datetime.now(_tz()).date()
    have = store.external_ids("journal:")
    written = {"days": [], "week": None}
    for back in range(1, BACKFILL_DAYS + 1):
        day = today - timedelta(days=back)
        key = f"journal:{day.isoformat()}"
        if back > 1 and key in have:
            continue                                     # written already; older days don't change
        entry = compose_day(db, day)
        if entry and _save(entry, key) is not None:
            written["days"].append(day.isoformat())
    monday = today - timedelta(days=today.weekday() + 7)  # last week's Monday
    key = f"journal:week:{monday.isoformat()}"
    if key not in have or today.weekday() == 0:
        week = compose_week(db, monday)
        if week and _save(week, key) is not None:
            written["week"] = monday.isoformat()
    if written["days"] or written["week"]:
        logger.info("Journal written: days %s, week %s", written["days"], written["week"])
    return written


# ── Reading the journal back: "what did I do last Saturday" ───────────────────

_DAY_REF = re.compile(
    r"\b(?:(?P<today>today|tonight|this morning)|(?P<yday>yesterday|last night)|(?P<dby>day before yesterday)|"
    r"(?P<ago>\d+|two|three|four|five|six) days ago|(?P<lastweek>last week)|(?P<thisweek>this week)|"
    r"(?P<last>last |on |this past )?(?P<wd>monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"(?P<d1>\d{1,2})(?:st|nd|rd|th)? (?:of )?(?P<m1>jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*|"
    r"(?P<m2>jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]* (?P<d2>\d{1,2})(?:st|nd|rd|th)?)\b",
    re.IGNORECASE)
_WORDNUM = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
# Only questions about the past get the journal: "what did I do", "when did we", "what happened", "how was".
_ASKS_PAST = re.compile(r"\b(?:did|was|were|happened|had|went|ate|cooked|talked|said|told|played|listened|"
                        r"spent|what about|recap|journal|diary)\b", re.IGNORECASE)


def referenced(message: str, today: Date) -> tuple[list[Date], list[Date]]:
    """Days and week-Mondays a message asks about ("last Saturday", "yesterday", "3 Dec", "last week")."""
    days, weeks = [], []
    for m in _DAY_REF.finditer(message or ""):
        g = m.groupdict()
        if g["today"]:
            days.append(today)
        elif g["dby"]:
            days.append(today - timedelta(days=2))
        elif g["yday"]:
            days.append(today - timedelta(days=1))
        elif g["ago"]:
            n = _WORDNUM.get(g["ago"].lower()) or int(g["ago"])
            days.append(today - timedelta(days=n))
        elif g["lastweek"]:
            weeks.append(today - timedelta(days=today.weekday() + 7))
        elif g["thisweek"]:
            days += [today - timedelta(days=i) for i in range(today.weekday() + 1)]
        elif g["wd"]:
            back = (today.weekday() - _WEEKDAYS.index(g["wd"].lower())) % 7
            if back == 0 and g["last"] and g["last"].strip().lower() == "last":
                back = 7
            days.append(today - timedelta(days=back))
        else:
            month = (g["m1"] or g["m2"]).lower()[:3]
            month = next(i for i, name in enumerate(_MONTHS, 1) if name.startswith(month))
            try:
                day = Date(today.year, month, int(g["d1"] or g["d2"]))
            except ValueError:
                continue
            days.append(day if day <= today else day.replace(year=day.year - 1))
    return list(dict.fromkeys(days))[:7], list(dict.fromkeys(weeks))[:2]


def entry_text(entry: dict) -> str:
    return f"{entry['title']}\n" + "\n".join(f"{label}:\n{text}" for label, text in entry["sections"])


def _stored(external_id: str) -> Optional[str]:
    from server.services.knowledge import store
    row = store.db().execute("SELECT id, title, body FROM documents WHERE external_id = ?", (external_id,)).fetchone()
    return f"{row['title']}\n{row['body']}" if row else None


def journal_block(db: Session, message: str, today: Optional[Date] = None, budget: int = 3200) -> str:
    """The journal entries a question about a past day or week asks for, for the system prompt; "" otherwise."""
    if not _ASKS_PAST.search(message or ""):
        return ""
    today = today or datetime.now(_tz()).date()
    days, weeks = referenced(message, today)
    if not days and not weeks:
        return ""
    texts = []
    for monday in weeks:
        week = _stored(f"journal:week:{monday.isoformat()}") or (
            entry_text(w) if (w := compose_week(db, monday)) else None)
        texts.append(week or f"Week of {monday:%d %B}: nothing recorded.")
    for day in days:
        text = None if day >= today - timedelta(days=1) else _stored(f"journal:{day.isoformat()}")
        if text is None:
            entry = compose_day(db, day)
            text = entry_text(entry) if entry else f"{day_title(day)}: nothing recorded."
        texts.append(text)
    body, used = [], 0
    for t in texts:
        t = t[: max(0, budget - used)]
        if not t:
            break
        body.append(t)
        used += len(t)
    return ("## Your journal\nWhat Luna recorded on the days the user is asking about (times are theirs). Answer from "
            "it, and say when something isn't recorded rather than guessing.\n\n" + "\n\n".join(body))
