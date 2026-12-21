"""Away mode: when you leave the house or go to sleep.

Two modes, each entered by what you say or by what Luna notices, and left the same way:

  out     "I'm leaving", "heading out", "going to work"… or your phone more than OUT_RADIUS from home.
          → screens off, Spotify paused, Luna stops listening (the away flag).
          Back when the camera recognises your face (after FACE_BACK_AFTER), you click the away clock, your phone
          is home, or you say "I'm back":
          → screens on, and a welcome-back brief: how long you were out, unread messages, what changed in the room.
  sleep   "good night", "going to bed"… or the camera sees you fall asleep.
          → screens off, no spoken nudges (vision_awareness checks quiet()), music stopped once you're asleep
            (or after SLEEP_MUSIC_AFTER if the camera can't tell).
          Up when the camera sees you get up, or you say "good morning":
          → a morning brief: how long you slept, the weather, today's tasks and events.

In-home trips (a bath, the bathroom) are away_plans' job, not this: "I'm going to take a bath" never means out.
Sleep is logged by the camera's body tracker only (away_state no longer opens "bedtime" entries).
"""
from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from server.config import DATA_DIR

logger = logging.getLogger(__name__)

STATE_PATH = DATA_DIR / "away_mode.json"
OUT_RADIUS = 300            # metres from home: the phone this far away = you've left
HOME_RADIUS = 150           # metres: the phone this close = you're home
PHONE_FRESH = timedelta(minutes=15)
# A phone reports when it moves (Shortcuts automations), so it says nothing while it sits at a friend's house:
# its last fix away from home is trusted this long for "whoever is at the PC isn't the user".
PHONE_AWAY_TRUST = timedelta(hours=3)
PC_BACK_IDLE = 60           # seconds: keyboard/mouse used this recently while "out" = you're back
PC_BACK_GRACE = timedelta(minutes=2)    # right after "I'm leaving" you're still finishing up at the desk
SLEEP_MUSIC_AFTER = timedelta(minutes=30)
SLEEP_EXPIRES = timedelta(hours=14)
BACK_KEPT = timedelta(minutes=3)        # how long the last return is offered to the welcome-back rule
FACE_BACK_AFTER = timedelta(minutes=10) # out this long before the camera seeing your face counts as back
                                        # (just after "I'm leaving" you're often still in the room)

_lock = threading.Lock()


# ── What you said ────────────────────────────────────────────────────────────

# Leading filler and how you addressed Luna. Speech-to-text often mishears "Luna" ("Lunar", "Buddy, …"), so a
# misheard name, a nickname, or any single word set off by a comma is accepted before the signal.
_NAME = r"(?:luna|lunar|loona|lona|luna's|buddy|bud|bro|dude|man|mate|pal)"
_LEAD = (r"^(?:(?:ok(?:ay)?|alright|so|well|hey|hi|yo|bye|alright\s+then|yes|yeah|yep|yup|sure)[,\s]+)*"
         r"(?:" + _NAME + r"[,\s]+|[a-z]+\s*,\s*)?")
_OUT_RE = re.compile(
    _LEAD + r"(?:i'?m|i\s+am|i'?ll\s+be|we'?re)?\s*(?:(?:heading|going|stepping|popping)\s+out|leaving(?:\s+(?:now|the\s+house|home|for\s+\w+))?"
    r"|off\s+(?:to|for)\s+(?:work|class|school|college|uni|campus|the\s+(?:gym|store|office|shop|mall|airport))"
    r"|(?:going|heading)\s+to\s+(?:work|class|school|college|uni|campus|the\s+(?:gym|store|office|shop|mall|airport|grocery\s+store))"
    r"|out(?:\s+for\s+(?:a\s+(?:bit|while|walk|run)|now))|(?:going|out)\s+for\s+a\s+(?:walk|run|drive)|running\s+errands"
    r"|on\s+my\s+way\s+out)\b", re.I)
_SLEEP_RE = re.compile(
    _LEAD + r"(?:good\s*night|night\s+night|nighty\s+night|(?:i'?m\s+|i\s+am\s+)?(?:going|heading|off)\s+to\s+(?:bed|sleep)"
    r"|(?:i'?m\s+)?(?:gonna|going\s+to)\s+(?:sleep|go\s+to\s+(?:bed|sleep))|time\s+(?:to|for)\s+(?:bed|sleep)"
    r"|(?:i\s+)?(?:have\s+to|need\s+to|gotta|got\s+to)\s+(?:go\s+to\s+)?(?:sleep|bed)"
    r"|calling\s+it\s+a\s+night|hitting\s+the\s+(?:sack|bed|hay))\b", re.I)

# Luna's own late-night "Want me to start winding things down?" (vision_awareness.late_night): a "yes" to it
# while it's open is a good night. In memory only: a restart just means the next "yes" goes to the model.
SLEEP_OFFER_FOR = timedelta(minutes=3)
_YES_RE = re.compile(r"^\W*(?:(?:luna|lunar|buddy)[,\s]+)?(?:yes|yeah|yep|yup|sure|ok(?:ay)?|please|do\s+it|go\s+ahead"
                     r"|sounds\s+good|why\s+not|let'?s\s+do\s+it|wind\s+(?:it|things)\s+down)\b", re.I)
_NO_RE = re.compile(r"^\W*(?:(?:luna|lunar|buddy)[,\s]+)?(?:no|nope|nah|not\s+yet|not\s+now|later|i'?m\s+good|leave\s+it)\b", re.I)
_sleep_offer_until: datetime | None = None


def offer_sleep(now: datetime | None = None) -> None:
    """Luna just asked whether to wind down for the night; a "yes" in the next few minutes starts sleep mode."""
    global _sleep_offer_until
    _sleep_offer_until = (now or _now()) + SLEEP_OFFER_FOR


def _answer_sleep_offer(text: str, now: datetime) -> str | None:
    """'yes' | 'no' | None for a reply to the open wind-down offer (closes it either way)."""
    global _sleep_offer_until
    if not _sleep_offer_until or now > _sleep_offer_until:
        return None
    text = " ".join(str(text or "").split())
    if _NO_RE.match(text):
        _sleep_offer_until = None
        return "no"
    if _YES_RE.match(text):
        _sleep_offer_until = None
        return "yes"
    return None
_TAIL = r"(?:\s+(?:now|again|luna))?(?:[\s,]+luna)?\s*[.!]*$"      # nothing after it: "I'm home alone tonight…" isn't a return
_BACK_RE = re.compile(_LEAD + r"(?:(?:i'?m|i\s+am|we'?re)\s+(?:back(?:\s+home)?|home)|back(?:\s+home)?|home)" + _TAIL, re.I)
_WAKE_RE = re.compile(_LEAD + r"(?:good\s*morning|morning|(?:i'?m|i\s+am)\s+(?:up|awake))" + _TAIL, re.I)
_HEDGE_RE = re.compile(r"\b(?:might|maybe|probably|thinking|should\s+i|when\s+should|tomorrow|tonight\s+i|if\s+i|"
                       r"do\s+i|what|how|why|when|where|in\s+(?:\d+|a\s+(?:bit|few|minute|second|sec|while)|an\s+hour|half))\b|\?", re.I)


def parse(text: str) -> str | None:
    """'out' | 'sleep' | 'back' | 'wake' | None, from what the user said. Strict: a question or a maybe is None.

    Each sentence is checked on its own, so "I'm going to sleep. Hello? Hello?" (voice picks up extra words) still
    counts, while a question or a maybe inside the same sentence still doesn't."""
    text = " ".join(str(text or "").split())
    kind = _parse_one(text)
    if kind:
        return kind
    sentences = [s.strip() for s in re.findall(r"[^.!?]+[.!?]*", text) if s.strip()]
    if len(sentences) > 1:
        for sentence in sentences:
            kind = _parse_one(sentence)
            if kind:
                return kind
    return None


def _parse_one(text: str) -> str | None:
    if not text or len(text) > 90:
        return None
    if _BACK_RE.match(text):
        return "back"
    if _WAKE_RE.match(text):
        return "wake"
    if _HEDGE_RE.search(text):
        return None
    if _SLEEP_RE.match(text):
        return "sleep"
    if _OUT_RE.match(text):
        from server.services.away import plans as away_plans

        return None if away_plans.parse(text) else "out"       # a bath or the bathroom is still home
    return None


# ── State ────────────────────────────────────────────────────────────────────

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _load(path: Path | None = None) -> dict:
    try:
        data = json.loads((path or STATE_PATH).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict, path: Path | None = None) -> None:
    p = path or STATE_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(p)


def status() -> dict:
    with _lock:
        return _load()


def mode() -> str | None:
    return status().get("mode")


def quiet() -> bool:
    """Night mode: no spoken nudges (vision_awareness)."""
    return mode() == "sleep"


def _audit(action: str, reason: str) -> None:
    try:
        from server.services.access.audit_log import record_audit

        record_audit(f"away_mode.{action}", tool="away_mode", args={"reason": reason}, result=action, risk="low", status="ok")
    except Exception:          # noqa: BLE001 — the log is a record, not a reason to fail
        pass


def _flag(on: bool) -> None:
    try:
        from server.services.away.state import set_away

        set_away(on)
    except Exception:          # noqa: BLE001
        pass


# ── Entering and leaving ─────────────────────────────────────────────────────

def enter(new_mode: str, reason: str, now: datetime | None = None) -> dict:
    """Start out/sleep. Returns {"mode", "did": [...]} (did: what was switched off)."""
    from server.services.system_controls import pc_control

    now = now or _now()
    with _lock:
        data = _load()
        if data.get("mode") == new_mode:
            return {"mode": new_mode, "did": [], "already": True}
        did: list[str] = []
        music_paused = False
        if new_mode == "out":
            try:
                from server.plugins.spotify.client import spotify_service

                track = spotify_service.get_current() if spotify_service.is_connected else None
                if track and track.get("is_playing") and spotify_service.pause():
                    music_paused = True
                    did.append("music paused")
            except Exception as e:          # noqa: BLE001
                logger.info("Away mode: couldn't pause Spotify: %s", e)
        elif new_mode == "sleep" and reason == "said":      # asleep on camera: vision_awareness pauses it already
            try:
                from server.services.media import media_timers
                from server.plugins.spotify.client import spotify_service

                track = spotify_service.get_current() if spotify_service.is_connected else None
                if track and track.get("is_playing"):
                    # Stops once you're asleep (the camera), or after SLEEP_MUSIC_AFTER if it can't tell.
                    media_timers.timers.add("at", SLEEP_MUSIC_AFTER, require_sleep=False, now=now)
                    media_timers.ensure_running()
                    did.append(f"music stops in {round(SLEEP_MUSIC_AFTER.total_seconds() / 60)} minutes or when you fall asleep")
            except Exception as e:          # noqa: BLE001
                logger.info("Away mode: couldn't set the music timer: %s", e)
        pc_control.send("clock_show", url=clock_url(new_mode, now))
        did.insert(0, "away clock on")
        data = {"mode": new_mode, "since": now.isoformat(), "reason": reason, "music_paused": music_paused,
                "clock": True, "last_back": data.get("last_back")}
        _save(data)
    _flag(True)
    _audit(f"enter_{new_mode}", reason)
    return {"mode": new_mode, "did": did}


def leave(reason: str, now: datetime | None = None, close_clock: bool = True) -> dict | None:
    """End out/sleep. Returns {"mode", "seconds", "at", "reason"} for the brief, or None if nothing was on."""
    from server.services.system_controls import pc_control

    now = now or _now()
    with _lock:
        data = _load()
        if not data.get("mode"):
            return None
        seconds = (now - datetime.fromisoformat(data["since"])).total_seconds() if data.get("since") else 0
        back = {"mode": data["mode"], "seconds": seconds, "at": now.isoformat(), "reason": reason,
                "since": data.get("since")}
        if data.get("clock") and close_clock:          # a click: the clock shows the brief and closes itself
            pc_control.send("clock_close")
        if data.get("screens_off"):
            pc_control.send("screens_on")
        _save({"mode": None, "last_back": back})
    _flag(False)
    _audit(f"leave_{back['mode']}", reason)
    return back


def clock_url(mode_: str, since: datetime) -> str:
    """The away clock page (interfaces/desktop/src/renderer/away-clock.html) as served by Luna."""
    from urllib.parse import urlencode

    from server.config import settings

    base = settings.public_base_url()
    return f"{base}/away-clock.html?" + urlencode({"mode": mode_, "since": since.isoformat()})


def clicked(now: datetime | None = None) -> dict:
    """A click on the away clock: you're here. Returns what to show on it before it closes."""
    now = now or _now()
    if mode() == "out" and phone_away(now):
        # Someone else at the PC while the user's phone is across town: the clock goes, away mode stays (and isn't
        # re-entered every minute by the phone, which would put the clock back up).
        with _lock:
            data = _load()
            data["clock"] = False
            _save(data)
        _audit("clock_closed_while_out", "clicked")
        return {"ok": True, "say": ""}
    back = leave("clicked", now, close_clock=False)
    if not back:
        return {"ok": True, "say": ""}
    return {"ok": True, "say": welcome_brief(back) if back["mode"] == "out" else morning_brief(back, now)}


def last_back(now: datetime | None = None, mode_: str | None = None) -> dict | None:
    """The return that just happened (for the welcome-back / good-morning rules), if recent."""
    now = now or _now()
    back = status().get("last_back")
    if not back or (mode_ and back.get("mode") != mode_):
        return None
    if now - datetime.fromisoformat(back["at"]) > BACK_KEPT:
        return None
    return back


# ── Briefs ───────────────────────────────────────────────────────────────────

def _dur(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return "less than a minute"
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    h, m = divmod(minutes, 60)
    return f"{h} hour{'s' if h != 1 else ''}" + (f" {m} minute{'s' if m != 1 else ''}" if m else "")


def welcome_brief(back: dict) -> str:
    """'Welcome back. You were out 2 hours 5 minutes. 3 unread on WhatsApp. In the room: the chair moved.'"""
    text = f"Welcome back. You were out for {_dur(back['seconds'])}."
    unread = status().get("unread")
    if unread:
        text += f" {unread}"
    try:
        from server.services.perception import room_answers

        minutes = max(1, round(back["seconds"] / 60))
        changed = room_answers.what_changed(minutes)
        if changed and not changed.startswith("Nothing"):
            text += f" In the room: {changed[0].lower() + changed[1:]}"
    except Exception:          # noqa: BLE001
        pass
    return text


def morning_extras(now: datetime | None = None) -> str:
    """' 61°F and clear in Austin. Today: Submit the form at 3 PM; Dentist at 5 PM.'"""
    from server.config import settings

    now = now or _now()
    parts = []
    try:
        from server.services.dashboard import weather

        wx = weather.get_cached_weather()
        if not wx:
            import asyncio

            wx = asyncio.run(weather.get_weather())       # called from worker threads (to_thread / scheduler)
        if wx:
            parts.append(weather.describe(wx))
    except Exception:          # noqa: BLE001
        pass
    try:
        from zoneinfo import ZoneInfo

        from server.models.database import CalendarEvent, SessionLocal, Task

        zone = ZoneInfo(settings.weather_timezone or "UTC")
        local = now.astimezone(zone)
        day0 = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).replace(tzinfo=None)
        day1 = day0 + timedelta(days=1)
        db = SessionLocal()
        try:
            items = []
            for t in (db.query(Task).filter(Task.completed == False, Task.due_date >= day0, Task.due_date < day1)  # noqa: E712
                      .order_by(Task.due_date).limit(4)):
                items.append((t.due_date, t.title))
            for e in (db.query(CalendarEvent).filter(CalendarEvent.start_datetime >= day0, CalendarEvent.start_datetime < day1)
                      .order_by(CalendarEvent.start_datetime).limit(4)):
                items.append((e.start_datetime, e.title))
        finally:
            db.close()
        items.sort()
        if items:
            say = [f"{title} at {when.replace(tzinfo=timezone.utc).astimezone(zone).strftime('%I:%M %p').lstrip('0')}"
                   for when, title in items[:4]]
            parts.append("Today: " + "; ".join(say) + ".")
        else:
            parts.append("Nothing on your list today.")
    except Exception as e:          # noqa: BLE001
        logger.info("Morning brief: couldn't read tasks/events: %s", e)
    return (" " + " ".join(parts)) if parts else ""


def morning_brief(back: dict, now: datetime | None = None) -> str:
    now = now or _now()
    slept = None
    try:
        from server.services.activity.body_state import tracker

        last = (tracker.summary(now=now) or {}).get("last_sleep") or {}
        if last.get("minutes") and last["minutes"] >= 60:
            slept = last["minutes"]
    except Exception:          # noqa: BLE001
        pass
    from server.config import settings
    from zoneinfo import ZoneInfo

    hour = now.astimezone(ZoneInfo(settings.weather_timezone or "UTC")).hour
    text = "Morning." if 4 <= hour < 12 else "You're up."
    if slept:
        text += f" You slept {_dur(slept * 60)}."
    return text + morning_extras(now)


# ── Signals ──────────────────────────────────────────────────────────────────

def chat(text: str, now: datetime | None = None) -> str | None:
    """A reply when the message is an away-mode signal ("I'm leaving", "good night", "I'm back", "good morning")."""
    now = now or _now()
    kind = parse(text)
    offer = _answer_sleep_offer(text, now) if kind in (None, "sleep") else None
    if offer == "yes":
        kind = "sleep"
    elif offer == "no" and not kind:
        return "Okay, I'll leave things as they are."
    if not kind:
        _talked_in_the_morning(now)
        return None
    current = mode()
    if kind == "out":
        r = enter("out", "said", now)
        return "Got it. " + (", ".join(r["did"]).capitalize() + ". " if r["did"] else "") + "See you later. Click the clock when you're back."
    if kind == "sleep":
        r = enter("sleep", "said", now)
        return "Good night. " + (", ".join(r["did"]).capitalize() + "." if r["did"] else "")
    if kind == "back":
        back = leave("said", now) if current == "out" else None
        return welcome_brief(back) if back else None              # not away: an ordinary "I'm back" for the model
    if kind == "wake":
        back = leave("woke", now) if current == "sleep" else None
        return morning_brief(back, now) if back else None
    return None


def _talked_in_the_morning(now: datetime) -> None:
    """Talking to Luna in the morning, well after "good night", means you're up, whatever the words ("ugh I feel
    awful"). Sleep mode ends quietly (no brief: the model answers what was said)."""
    data = status()
    if data.get("mode") != "sleep" or not data.get("since"):
        return
    if now - datetime.fromisoformat(data["since"]) < WAKE_SEEN_AFTER:
        return
    try:
        from server.services.location.geo import user_tz

        hour = now.astimezone(user_tz()).hour
    except Exception:          # noqa: BLE001
        return
    if 5 <= hour < 15:
        leave("talked", now)


def _owner_known() -> bool:
    try:
        from server.services.perception.faces import facebook

        return bool(facebook.owner_name())
    except Exception:          # noqa: BLE001
        return False


def _out_long_enough(now: datetime) -> bool:
    since = status().get("since")
    return bool(since) and now - datetime.fromisoformat(since) >= FACE_BACK_AFTER


def after_faces(names: list[str], now: datetime | None = None) -> dict | None:
    """Faces the camera recognised (POST /api/vision/faces). Out, gone FACE_BACK_AFTER, and it's you: you're back.
    Anyone else (a roommate, a guest) doesn't end away mode."""
    now = now or _now()
    if mode() != "out" or not _out_long_enough(now):
        return None
    try:
        from server.services.perception.faces import facebook

        owner = facebook.owner_name()
    except Exception:          # noqa: BLE001
        return None
    if owner and owner in [n for n in names if n]:
        return leave("face", now)
    return None


def after_body(events: list[dict], now: datetime | None = None) -> None:
    """Body tracker transitions (POST /api/vision/body): asleep → sleep mode; up from sleep → leave it."""
    for e in events:
        if e.get("kind") != "state":
            continue
        if e.get("to") == "sleeping" and mode() != "sleep":
            enter("sleep", "camera", now)
        elif e.get("from") == "sleeping" and e.get("to") in ("sitting", "standing") and mode() == "sleep":
            leave("woke", now)
        elif e.get("to") in ("sitting", "standing") and mode() == "sleep" and _up_on_camera(e, now or _now()):
            leave("camera_woke", now)
        elif (e.get("from") == "away" and mode() == "out" and not _owner_known() and _out_long_enough(now or _now())
              and not phone_away(now)):
            leave("camera", now)


WAKE_SEEN_AFTER = timedelta(minutes=90)   # in sleep mode at least this long before being seen up counts as waking


def _up_on_camera(event: dict, now: datetime) -> bool:
    """Up and about in a lit room, well after "good night": you woke. The camera often can't see the bed (so
    never saw "sleeping"); this covers that. A dark room (getting up in the night) doesn't count, and neither
    does standing up before 6 AM (a bathroom trip with the light on)."""
    since = status().get("since")
    if not since or now - datetime.fromisoformat(since) < WAKE_SEEN_AFTER:
        return False
    try:
        from server.services.activity.body_state import tracker

        if tracker.snapshot().get("dark"):
            return False
    except Exception:          # noqa: BLE001
        return False
    if event.get("to") == "standing" and now.astimezone().hour < 6:
        return False
    return True


def after_presence(arrived: bool, now: datetime | None = None) -> None:
    """The camera saw you come in (POST /api/vision/presence)."""
    if (arrived and mode() == "out" and not _owner_known() and _out_long_enough(now or _now())
            and not phone_away(now)):
        leave("camera", now)                # no face enrolled: anyone arriving is the best guess


def phone_distance(now: datetime | None = None, fresh: timedelta = PHONE_FRESH) -> float | None:
    """Metres from home of the phone's latest fix, or None when there's no fix that recent (or no home)."""
    from server.services.location import geo

    now = now or _now()
    try:
        fix = geo._load().get("latest")
        home = geo.home()
        if fix and home and now - datetime.fromisoformat(fix["at"]) < fresh:
            return geo.meters((fix["lat"], fix["lon"]), (home["lat"], home["lon"]))
    except Exception:          # noqa: BLE001 — a bad fix is no fix
        pass
    return None


def phone_away(now: datetime | None = None) -> bool:
    """The phone is out of the house right now (a fresh fix past OUT_RADIUS). Whoever is at the PC or walks
    into the room then isn't the user."""
    dist = phone_distance(now, PHONE_AWAY_TRUST)
    return dist is not None and dist > OUT_RADIUS


def tick(now: datetime | None = None) -> str | None:
    """Every minute (scheduler): the phone's distance from home and PC use. Returns what changed, if anything."""
    from server.services.training import dataset_recorder

    now = now or _now()
    data = status()
    current = data.get("mode")
    if current == "sleep" and data.get("since") and now - datetime.fromisoformat(data["since"]) > SLEEP_EXPIRES:
        leave("expired", now)
        return "sleep_expired"
    # The phone
    dist = phone_distance(now)
    if dist is not None:
        if dist > OUT_RADIUS and current is None:
            enter("out", "phone", now)
            return "out"
        if dist < HOME_RADIUS and current == "out" and data.get("reason") == "phone":
            back = leave("phone", now)
            _push_brief(back, now)
            return "back"
    pc = dataset_recorder.pc_state()
    since = datetime.fromisoformat(data["since"]) if data.get("since") else now
    # At the PC well after "good night": you're up (no morning brief at 2 am)
    if data.get("clock"):
        return None                       # the away clock is up: a click on it ends away mode, not a nudged mouse
    if current == "sleep" and pc and int(pc.get("idle_seconds") or 9999) < PC_BACK_IDLE and now - since > timedelta(minutes=10):
        leave("pc", now)
        return "up"
    # Someone using the PC while you're out = you're back (after a grace period for "I'm leaving" at the desk),
    # unless your phone is still across town: then it's someone else at your PC.
    if current == "out" and pc and not phone_away(now) and int(pc.get("idle_seconds") or 9999) < PC_BACK_IDLE and now - since > PC_BACK_GRACE:
        back = leave("pc", now)
        _push_brief(back, now)
        return "back"
    return None


def _camera_on(now: datetime) -> bool:
    try:
        from server.services.activity.body_state import tracker

        last = tracker.snapshot().get("last_sample")
        return bool(last) and now - datetime.fromisoformat(last) < timedelta(seconds=30)
    except Exception:          # noqa: BLE001
        return False


def _push_brief(back: dict | None, now: datetime) -> None:
    """Without the camera page, the welcome-back rule can't speak: show the brief as a notice in Luna instead."""
    if not back or _camera_on(now):
        return
    try:
        from server.services.scheduler.proactive_bus import push

        push(welcome_brief(back) if back["mode"] == "out" else morning_brief(back, now))
    except Exception:          # noqa: BLE001
        pass


async def refresh_unread() -> None:
    """While you're out, note unread messages every so often for the welcome-back brief."""
    if mode() != "out":
        return
    try:
        from server.services.channels import messages_brief

        briefs = await messages_brief.brief(["whatsapp", "gmail", "outlook"])
        parts = []
        for b in briefs:
            if b.ok and b.items:
                total = sum(i.count for i in b.items)
                names = ", ".join(i.sender for i in b.items[:2])
                parts.append(f"{total} unread on {b.source} ({names})")
        with _lock:
            data = _load()
            if data.get("mode") == "out":
                data["unread"] = ("; ".join(parts) + ".") if parts else ""
                _save(data)
    except Exception as e:          # noqa: BLE001
        logger.info("Away mode: couldn't check messages: %s", e)
