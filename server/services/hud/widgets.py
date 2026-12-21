"""Widgets that ride along with chat/voice replies as <!--luna-widget:{...}--> (drawn by widgets.js).

Instant answers (no model) for:
  - the calendar: "what's on my calendar", "do I have anything today/tomorrow", "how's my week look"
    → Luna's own calendar + reminders, with Google Calendar *read-only* on top
  - reminders: "what are my reminders"
  - meetings: "start a meeting", "stop the meeting", "notes from my last meeting"

Google Calendar is only ever read. Anything Luna adds lives in Luna's own calendar (calendar_events / tasks).
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Optional

logger = logging.getLogger("luna.widgets")


# ── Markers ────────────────────────────────────────────────────────────────────

def _payload(data) -> str:
    return json.dumps(data, ensure_ascii=True, separators=(",", ":"), default=str).replace("--", "-\\u002d")


def marker(kind: str, **data) -> str:
    """A widget for chat/voice: <!--luna-widget:{"type": kind, ...}-->."""
    return f"\n<!--luna-widget:{_payload({'type': kind, 'at': int(time.time()), **data})}-->"


def speak(text: str) -> str:
    """What voice mode says instead of the reply text."""
    return f"\n<!--luna-speak:{_payload(text)}-->" if text else ""


# ── Time helpers ───────────────────────────────────────────────────────────────

def _tz():
    from zoneinfo import ZoneInfo

    from server.config import settings
    from server.services.location import geo
    tz = geo.user_tz()
    if str(tz) == "UTC" and getattr(settings, "weather_timezone", ""):
        try:
            return ZoneInfo(settings.weather_timezone)       # nothing learned yet: the configured home zone
        except Exception:  # noqa: BLE001
            pass
    return tz


def _local_now() -> datetime:
    return datetime.now(_tz())


def _to_local(utc_naive: datetime | None) -> datetime | None:
    if utc_naive is None:
        return None
    return utc_naive.replace(tzinfo=timezone.utc).astimezone(_tz())


def _utc_naive(local: datetime) -> datetime:
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def _clock(dt: datetime) -> str:
    h = dt.hour % 12 or 12
    return f"{h}{dt.strftime(':%M') if dt.minute else ''}{'am' if dt.hour < 12 else 'pm'}"


# ── The agenda: Luna's calendar + reminders + Google (read-only) ───────────────

_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_LEAD = r"^\W*(?:(?:hey|hi|ok|okay)\s+)?(?:luna[,\s]+)?(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?(?:quickly\s+)?"
_AGENDA_RE = re.compile(
    _LEAD + r"(?:"
    r"(?:check|show|open|read|pull\s+up|bring\s+up|go\s+over)\s+(?:me\s+)?(?:my\s+|the\s+)?(?:calendar|schedule|agenda)"
    r"|what(?:'s|s|\s+is)\s+(?:on\s+)?(?:my\s+|the\s+)?(?:calendar|schedule|agenda)"
    r"|what(?:'s|s|\s+is)\s+(?:happening|going\s+on|on|planned|up)"
    r"|what\s+(?:do|have)\s+i\s+(?:got|have)?\s*(?:going\s+on|on|planned|scheduled|lined\s+up|coming\s+up)?"
    r"|do\s+i\s+have\s+(?:anything|something|any\s+(?:meetings?|events?|plans?|appointments?|calls?))(?:\s+(?:on|planned|scheduled|going\s+on|coming\s+up))?"
    r"|have\s+i\s+got\s+(?:anything|any\s+(?:meetings?|plans?))(?:\s+on)?"
    r"|am\s+i\s+(?:busy|free)"
    r"|any\s+(?:meetings?|events?|appointments?|plans?|calls?)"
    r"|how(?:'s|s|\s+is|\s+does)\s+my\s+(?:day|week|schedule|calendar)(?:\s+look(?:ing)?(?:\s+like)?)?"
    r"|what\s+does\s+my\s+(?:day|week|schedule|calendar)\s+look\s+like"
    r"|my\s+(?:calendar|schedule|agenda)"
    r")(?P<tail>.*)$",
    re.I,
)
_TAIL_WORDS = set("""for on in at this the of rest today today's tomorrow tomorrow's tonight week weekend morning afternoon evening
    day next coming up like look looks left still now later""".split()) | set(_DAYS)


def agenda_request(text: str) -> Optional[str]:
    """'today' | 'tomorrow' | 'week' | a weekday name, when the message only asks what's on the calendar."""
    t = " ".join((text or "").lower().replace("’", "'").split())
    if not t or len(t) > 90:
        return None
    m = _AGENDA_RE.match(t)
    if not m:
        return None
    tail = re.sub(r"[?.!,]", " ", m.group("tail")).split()
    if any(w not in _TAIL_WORDS for w in tail):
        return None                       # "am I free at 3", "do I have anything with Sam" → the model
    words = set(re.sub(r"[?.!,]", " ", t).split())
    # "what's on" / "what's up" alone isn't about the calendar
    if not tail and re.match(_LEAD + r"what(?:'s|s|\s+is)\s+(?:happening|going\s+on|on|planned|up)\W*$", t):
        return None
    if "week" in words or "weekend" in words:
        return "week"
    if "tomorrow" in words or "tomorrow's" in words:
        return "tomorrow"
    for d in _DAYS:
        if d in words:
            return d
    return "today"


def _range(which: str, now: datetime) -> tuple[datetime, datetime, str]:
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if which == "tomorrow":
        return start + timedelta(days=1), start + timedelta(days=2), "Tomorrow"
    if which == "week":
        return start, start + timedelta(days=7), "Next 7 days"
    if which in _DAYS:
        ahead = (_DAYS.index(which) - now.weekday()) % 7
        day = start + timedelta(days=ahead)
        return day, day + timedelta(days=1), "Today" if ahead == 0 else day.strftime("%A")
    return start, start + timedelta(days=1), "Today"


_google_cache: dict[tuple, tuple[float, list, str]] = {}


async def google_events(start: datetime, end: datetime, limit: int = 50) -> tuple[list[dict], str]:
    """Google Calendar events in [start, end) — read only. Status: ok | reconnect | off."""
    from server.config import settings

    if not (getattr(settings, "google_workspace_refresh_token", "") or ""):
        return [], "off"
    key = (start.isoformat(), end.isoformat())
    hit = _google_cache.get(key)
    if hit and time.time() - hit[0] < 60:
        return hit[1], hit[2]
    from server.services.workspace_integrations.base import WorkspaceIntegrationError
    from server.services.workspace_integrations.google import google_workspace

    try:
        res = await google_workspace("calendar", "list_events", {
            "time_min": start.isoformat(), "time_max": end.isoformat(), "limit": limit})
    except WorkspaceIntegrationError as exc:
        msg = str(exc).lower()
        status = "reconnect" if ("expired" in msg or "revoked" in msg or "reconnect" in msg or "sign" in msg) else "error"
        logger.info("Google Calendar unavailable: %s", exc)
        _google_cache[key] = (time.time(), [], status)
        return [], status
    except Exception as exc:  # noqa: BLE001 — the agenda still has Luna's own items
        logger.warning("Google Calendar read failed: %s", exc)
        return [], "error"
    items = []
    tz = _tz()
    for ev in (res.data or {}).get("items", []) or []:
        if ev.get("status") == "cancelled":
            continue
        s, e = ev.get("start") or {}, ev.get("end") or {}
        all_day = "date" in s and "dateTime" not in s
        try:
            if all_day:
                st = datetime.fromisoformat(s["date"]).replace(tzinfo=tz)
                en = datetime.fromisoformat(e.get("date") or s["date"]).replace(tzinfo=tz)
            else:
                st = datetime.fromisoformat(s["dateTime"].replace("Z", "+00:00")).astimezone(tz)
                en = datetime.fromisoformat((e.get("dateTime") or s["dateTime"]).replace("Z", "+00:00")).astimezone(tz)
        except (KeyError, ValueError):
            continue
        items.append({
            "kind": "event", "source": "google", "id": ev.get("id"),
            "title": ev.get("summary") or "(no title)", "start": st.isoformat(), "end": en.isoformat(),
            "all_day": all_day, "location": ev.get("location") or "",
            "link": ev.get("hangoutLink") or (ev.get("conferenceData") or {}).get("entryPoints", [{}])[0].get("uri") or "",
            "open": ev.get("htmlLink") or "",
        })
    _google_cache[key] = (time.time(), items, "ok")
    return items, "ok"


def luna_items(db, start: datetime, end: datetime) -> list[dict]:
    """Luna's own events and the reminders (tasks) due in [start, end)."""
    from server.models.database import CalendarEvent, Task

    s_utc, e_utc = _utc_naive(start), _utc_naive(end)
    out = []
    for ev in db.query(CalendarEvent).filter(CalendarEvent.start_datetime >= s_utc, CalendarEvent.start_datetime < e_utc).all():
        st = _to_local(ev.start_datetime)
        en = _to_local(ev.end_datetime) or st + timedelta(hours=1)
        out.append({"kind": "event", "source": "luna", "id": ev.id, "title": ev.title, "start": st.isoformat(),
                    "end": en.isoformat(), "all_day": False, "location": ev.location or ""})
    for t in db.query(Task).filter(Task.due_date >= s_utc, Task.due_date < e_utc).all():
        out.append({"kind": "reminder", "source": "luna", "id": t.id, "title": t.title,
                    "start": _to_local(t.due_date).isoformat(), "done": bool(t.completed), "priority": t.priority})
    return out


async def agenda(db, which: str = "today", highlight: str = "") -> dict:
    now = _local_now()
    start, end, label = _range(which, now)
    g, status = await google_events(start, end)
    items = g + luna_items(db, start, end)
    items.sort(key=lambda i: (i["start"][:10], not i.get("all_day"), i["start"]))
    if highlight:
        for i in items:
            if i["title"].strip().lower() == highlight.strip().lower():
                i["new"] = True
    return {"label": label, "range": which, "start": start.isoformat(), "end": end.isoformat(),
            "now": now.isoformat(), "google": status, "items": items[:40]}


async def month_items(db, year: int, month: int) -> dict:
    """Everything dated in one month, for Home's calendar: Google (read-only), Luna's events, open reminders."""
    start = datetime(year, month, 1, tzinfo=_tz())
    end = datetime(year + month // 12, month % 12 + 1, 1, tzinfo=_tz())
    g, status = await google_events(start, end, limit=250)
    items = g + [i for i in luna_items(db, start, end) if not i.get("done")]
    items.sort(key=lambda i: (i["start"][:10], not i.get("all_day"), i["start"]))
    return {"year": year, "month": month, "google": status, "items": items}


def _when(item: dict, multi_day: bool) -> str:
    st = datetime.fromisoformat(item["start"])
    day = f"{st.strftime('%A')} " if multi_day else ""
    return f"{day}all day" if item.get("all_day") else f"{day}at {_clock(st)}"


def describe_agenda(data: dict) -> str:
    label = data["label"]
    when_word = {"Today": "today", "Tomorrow": "tomorrow", "Next 7 days": "this week"}.get(label, f"on {label}")
    now = datetime.fromisoformat(data["now"])
    items = [i for i in data["items"] if not i.get("done")]
    if data["range"] == "today":                     # what's still ahead (all-day items count)
        items = [i for i in items if i.get("all_day") or datetime.fromisoformat(i.get("end") or i["start"]) >= now]
    multi = data["range"] == "week"
    if not items:
        text = f"Nothing else on your calendar {when_word}." if data["range"] == "today" and data["items"] else \
               f"Nothing on your calendar {when_word}."
    else:
        parts = []
        for i in items[:4]:
            name = f"reminder to {i['title']}" if i["kind"] == "reminder" else i["title"]
            parts.append(f"{name} {_when(i, multi)}")
        more = f", plus {len(items) - 4} more" if len(items) > 4 else ""
        joined = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + (" and " if not more else ", ") + parts[-1]
        lead = "Still ahead today" if data["range"] == "today" and any(
            datetime.fromisoformat(i["start"]) < now for i in data["items"]) else f"You have {len(items)} {'thing' if len(items) == 1 else 'things'} {when_word}"
        text = f"{lead}: {joined}{more}."
    if data["google"] == "reconnect":
        text += " (Google Calendar needs reconnecting, so this is only Luna's calendar.)"
    return text


async def agenda_answer(db, message: str) -> Optional[str]:
    which = agenda_request(message)
    if not which:
        return None
    data = await agenda(db, which)
    return describe_agenda(data) + marker("agenda", **data)


# ── Reminders ──────────────────────────────────────────────────────────────────

_REMINDERS_RE = re.compile(
    _LEAD + r"(?:what\s+(?:are|r)\s+|show\s+(?:me\s+)?|list\s+|read\s+(?:me\s+)?|check\s+|any\s+|do\s+i\s+have\s+any\s+|open\s+)?"
    r"(?:all\s+)?(?:my\s+|the\s+)?(?:reminders?|to-?dos?|to\s+do\s+list|tasks?)"
    r"(?:\s+(?:for\s+)?(?:today|tomorrow|this\s+week|left|pending|open))?\s*[?.!]*$",
    re.I,
)


def reminders(db, highlight: str = "") -> dict:
    from server.models.database import Task

    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = db.query(Task).filter(Task.completed == False).all()  # noqa: E712
    dated = sorted((t for t in rows if t.due_date), key=lambda t: t.due_date)
    undated = sorted((t for t in rows if not t.due_date), key=lambda t: t.created_at or now_utc, reverse=True)
    items = [{"id": t.id, "title": t.title, "due": _to_local(t.due_date).isoformat() if t.due_date else None,
              "overdue": bool(t.due_date and t.due_date < now_utc), "priority": t.priority, "list": t.list_name,
              "new": bool(highlight) and t.title.strip().lower() == highlight.strip().lower()}
             for t in (dated + undated)[:12]]
    return {"items": items, "open": len(rows), "now": _local_now().isoformat()}


def describe_reminders(data: dict) -> str:
    items = data["items"]
    if not items:
        return "You have no open reminders."
    now = datetime.fromisoformat(data["now"])
    parts = []
    for i in items[:3]:
        if i["due"]:
            due = datetime.fromisoformat(i["due"])
            day = "" if due.date() == now.date() else ("tomorrow " if due.date() == (now + timedelta(days=1)).date() else f"{due.strftime('%a')} ")
            parts.append(f"{i['title']} ({'overdue, ' if i['overdue'] else ''}{day}{_clock(due)})")
        else:
            parts.append(i["title"])
    n = data["open"]
    return f"You have {n} open reminder{'s' if n != 1 else ''}: " + "; ".join(parts) + ("; and more on screen." if n > 3 else ".")


def reminders_answer(db, message: str) -> Optional[str]:
    t = " ".join((message or "").replace("’", "'").split())
    if not t or len(t) > 80 or not _REMINDERS_RE.match(t):
        return None
    data = reminders(db)
    return describe_reminders(data) + marker("reminders", **data)


async def saved_widget(db, commands: list[dict]) -> str:
    """After [TASK]/[EVENT] tags were saved: the day they landed on (or the reminder list), new item highlighted."""
    if not commands:
        return ""
    c = commands[-1]
    title = (c.get("title") or "").strip()
    when = c.get("datetime") if c.get("type") == "event" else c.get("due")
    try:
        day = datetime.fromisoformat(str(when).strip()).date() if when else None
    except ValueError:
        day = None
    if day is None:
        return marker("reminders", **reminders(db, highlight=title))
    today = _local_now().date()
    which = "today" if day == today else "tomorrow" if day == today + timedelta(days=1) else \
        _DAYS[day.weekday()] if 0 < (day - today).days < 7 else None
    if which is None:
        return marker("reminders", **reminders(db, highlight=title)) if c.get("type") == "task" else ""
    return marker("agenda", **(await agenda(db, which, highlight=title)))


def save_local_event(args: dict) -> dict:
    """Google Calendar is read-only for Luna: an event the model meant for Google goes to Luna's own calendar."""
    from server.models.database import CalendarEvent, SessionLocal

    def parse(v):
        if not v:
            return None
        dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_tz())
        return _utc_naive(dt)

    start = parse(args.get("start"))
    if start is None:
        raise ValueError("an event needs a start time")
    end = parse(args.get("end")) or start + timedelta(hours=1)
    db = SessionLocal()
    try:
        ev = CalendarEvent(title=str(args.get("title") or args.get("summary") or "Event").strip(),
                           description=args.get("description") or "", start_datetime=start, end_datetime=end,
                           location=args.get("location") or None)
        db.add(ev)
        db.commit()
        db.refresh(ev)
        return {"saved_to": "luna", "id": ev.id, "title": ev.title,
                "start": _to_local(ev.start_datetime).isoformat(), "end": _to_local(ev.end_datetime).isoformat(),
                "note": "Google Calendar is read-only for Luna, so this was added to Luna's own calendar."}
    finally:
        db.close()


# ── Meetings ───────────────────────────────────────────────────────────────────

_MEET_START_RE = re.compile(
    _LEAD + r"(?:(?:start|begin)\s+(?:recording\s+)?(?:a\s+|the\s+|this\s+|my\s+|our\s+)?meeting(?:\s+(?:recording|now|notes))?"
    r"|record\s+(?:a\s+|the\s+|this\s+|my\s+|our\s+)?meeting"
    r"|(?:take|start\s+taking)\s+(?:meeting\s+)?(?:notes|minutes)(?:\s+for\s+(?:this|the)\s+meeting)?"
    r"|(?:i'?m|we'?re)\s+(?:starting|in)\s+a\s+meeting(?:\s*,?\s*record\s+it)?)\s*(?:now|please)?\s*[?.!]*$",
    re.I,
)
_MEET_STOP_RE = re.compile(
    _LEAD + r"(?:(?:stop|end|finish)\s+(?:the\s+|this\s+|my\s+|our\s+)?(?:meeting|recording)(?:\s+recording)?"
    r"|(?:the\s+)?meeting(?:'s|\s+is)\s+(?:over|done|finished))\s*(?:now|please)?\s*[?.!]*$",
    re.I,
)
_MEET_LAST_RE = re.compile(
    _LEAD + r"(?:(?:show|read|give|get|open|pull\s+up)\s+(?:me\s+)?(?:the\s+)?(?:minutes|notes|summary|recap)\s+(?:from|of|for)\s+(?:my\s+|the\s+|our\s+)?(?:last|latest|previous|recent)\s+meeting"
    r"|what\s+(?:happened|did\s+we\s+(?:discuss|decide|talk\s+about))\s+in\s+(?:my\s+|the\s+|our\s+)?(?:last|latest|previous)\s+meeting"
    r"|(?:my\s+|the\s+|our\s+)?(?:last|latest|previous)\s+meeting(?:'s)?(?:\s+(?:minutes|notes|summary|recap))?"
    r"|(?:meeting\s+)?(?:minutes|notes|recap)\s+from\s+(?:my\s+|the\s+|our\s+)?(?:last|latest)\s+meeting)\s*[?.!]*$",
    re.I,
)


def _plain(md: str) -> str:
    text = re.sub(r"[#*_`>]+", "", md or "")
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return " ".join(text.split())


def meeting_answer(message: str) -> Optional[str]:
    from server.apps import meetings

    t = " ".join((message or "").replace("’", "'").split())
    if not t or len(t) > 100:
        return None
    if _MEET_START_RE.match(t):
        recent = meetings.recent(1)
        if recent and recent[0].get("status") == "recording":
            return "A meeting is already being recorded." + marker("meeting", action="show", meeting=recent[0])
        return ("Recording the meeting. Say “stop the meeting” or tap stop when you're done, and I'll write the minutes."
                + marker("meeting", action="start")
                + speak("Recording the meeting. Say stop the meeting when you're done."))
    if _MEET_STOP_RE.match(t):
        recent = meetings.recent(1)
        if not recent or recent[0].get("status") != "recording":
            return None if "recording" in t.lower() else "No meeting is being recorded right now."
        return "Stopping the meeting and writing the minutes." + marker("meeting", action="stop", meeting=recent[0])
    if _MEET_LAST_RE.match(t):
        done = [m for m in meetings.recent(20) if m.get("status") == "done"]
        if not done:
            return "You haven't recorded a meeting yet. Say “start a meeting” to record one."
        m = meetings.get(done[0]["id"])
        minutes = m.get("minutes") or ""
        started = m.get("started_at")
        try:
            when = datetime.fromisoformat(started).astimezone(_tz())
            when_s = f"{when.strftime('%A, %B')} {when.day} at {_clock(when)}"
        except (TypeError, ValueError):
            when_s = "recently"
        mins = round((m.get("duration_s") or 0) / 60)
        lead = f"Your last meeting was {when_s}, {mins} minute{'s' if mins != 1 else ''}."
        gist = _plain(minutes)[:420]
        light = {k: m.get(k) for k in ("id", "title", "status", "duration_s", "folder")}
        light["started_at"] = when.isoformat() if isinstance(when_s, str) and when_s != "recently" else started
        light["minutes"] = minutes[:6000]
        return lead + marker("meeting", action="show", meeting=light) + speak(f"{lead} {gist}")
    return None
