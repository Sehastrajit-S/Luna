"""Stepping away inside the home: "I'm going to take a bath", "gonna shower", "brb, bathroom".

Out of the camera's view but still home, so it isn't treated like leaving the house (no "you forgot your
keys"). Luna:
  - knows where you went and roughly how long it usually takes (the note it gets with each question),
  - offers to move the music to the bathroom speaker when something is playing ("yes" moves it, through
    scripts/pc_activity_reporter.py on the PC, which switches Windows' audio output and remembers the old one),
  - says how long you were gone when you're back (bath and shower; quick trips stay quiet) and moves the
    music back,
  - logs the trip (presence.json "trips", shown on the stats page) and as an activity in Luna's day.

The plan and the trip timing live in server/services/perception/presence.py; this module turns what was said into a plan
and handles the music and the activity log.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

from server.services.perception import presence

logger = logging.getLogger(__name__)

OFFER_FOR = timedelta(seconds=60)      # how long a "yes" still answers the music offer
TRIP_JUST_ENDED = timedelta(seconds=20)

# (activity, pattern, usual minutes, how Luna refers to it, announce the return)
ACTIVITIES = (
    ("bath", r"bath(?:e|ing)?\b|bubble bath|soak in the tub", 30, "your bath", True),
    ("shower", r"shower(?:ing)?\b", 15, "your shower", True),
    ("bathroom", r"bathroom|toilet|restroom|washroom|\bloo\b|\bpee\b|\bpoop\b", 5, "the bathroom", False),
    ("teeth", r"brush(?:ing)? (?:my )?teeth", 5, "brushing your teeth", False),
)
_INTENT = re.compile(
    r"\b(?:i'?m|i am|im|i'?ll|i will|gonna|going to|about to|let me|lemme|i need to|i have to|i'?ve got to|"
    r"gotta|off to|heading to|time for|time to|brb|be right back|quick|take|taking|have|having|hop in|"
    r"hopping in|jump in|jumping in|go for|go|go use|use)\b(?P<rest>.{0,40})", re.I)
_SOLO = re.compile(r"^\W*(?:bath|shower|bathroom|toilet)(?: time| break)?\W*$|\b(?:bath|shower) time\b", re.I)
# Talking *about* the bathroom, not going there: "play music in the bathroom", "switch to the bathroom speaker".
_NOT_A_TRIP = re.compile(r"\b(?:speakers?|music|play|song|volume|switch|light|lights|clean(?:ing)?|fix|"
                         r"not|never|don'?t|didn'?t|won'?t|already|was|were|took|had)\b|n't\b|\?", re.I)
YES = re.compile(r"^\W*(?:yes|yeah|yep|yup|sure|ok(?:ay)?|please|do it|go ahead|sounds good|why not)\b", re.I)
NO = re.compile(r"^\W*(?:no|nope|nah|don'?t|leave it|it'?s fine|no thanks)\b", re.I)



def _bathroom_speaker() -> str:
    """Part of the bathroom speaker's Windows output name, e.g. "Bathroom" or a model number. Empty: no offer."""
    from server.config import settings
    return (settings.bathroom_speaker or "").strip()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def parse(text: str) -> dict | None:
    """The trip in what was said, or None. Needs first-person intent ("I'm going to…", "brb…", "bath time")."""
    text = " ".join((text or "").split())
    if not text or _NOT_A_TRIP.search(text):
        return None
    m = _INTENT.search(text)
    span = m.group("rest") if m else (text if _SOLO.search(text) else "")
    if not span:
        return None
    for name, pattern, minutes, noun, announce in ACTIVITIES:
        if re.search(pattern, span, re.I):
            return {"activity": name, "minutes": minutes, "noun": noun, "announce": announce}
    return None


def _music_playing() -> bool:
    try:
        from server.plugins.spotify.client import spotify_service

        now = spotify_service.get_current() if spotify_service.is_connected else None
        return bool(now and now.get("is_playing"))
    except Exception:
        return False


def _start_activity(title: str, minutes: int) -> int | None:
    try:
        from server.models.database import SessionLocal
        from server.services.activity.activity_tracker import Activity

        db = SessionLocal()
        try:
            row = Activity(title=title, category="personal", status="in_progress",
                           estimated_duration_minutes=minutes, description="away_plans")
            db.add(row)
            db.commit()
            db.refresh(row)
            return row.id
        finally:
            db.close()
    except Exception as e:
        logger.warning("Couldn't log the activity: %s", e)
        return None


def _finish_activity(activity_id: int | None, status: str = "done") -> None:
    if not activity_id:
        return
    try:
        from server.models.database import SessionLocal
        from server.services.activity.activity_tracker import Activity

        db = SessionLocal()
        try:
            row = db.get(Activity, activity_id)
            if row and row.status == "in_progress":
                row.status = status
                row.completed_at = datetime.utcnow()
                db.commit()
        finally:
            db.close()
    except Exception as e:
        logger.warning("Couldn't close the activity: %s", e)


_TITLES = {"bath": "Taking a bath", "shower": "Taking a shower", "bathroom": "In the bathroom",
           "teeth": "Brushing teeth"}
_ENJOY = {"bath": "Enjoy your bath.", "shower": "Enjoy your shower.", "bathroom": "Okay.", "teeth": "Okay."}


def note(text: str, at: datetime | None = None, music_playing=None) -> dict | None:
    """Heard a trip: remember it. Returns {"activity", "say"} (what Luna answers) or None."""
    trip = parse(text)
    if not trip:
        return None
    at = at or _now()
    old = presence.get_plan(now=at)
    if old and not old.get("left"):
        _finish_activity(old.get("activity_id"), "abandoned")      # said something new before going
    playing = _music_playing() if music_playing is None else music_playing
    # Only when the user named their bathroom speaker (settings.bathroom_speaker).
    offer = playing and trip["activity"] in ("bath", "shower") and bool(_bathroom_speaker())
    plan = {"activity": trip["activity"], "noun": trip["noun"], "announce": trip["announce"],
            "said": at.isoformat(), "expect_minutes": trip["minutes"], "left": None,
            "offer_until": (at + OFFER_FOR).isoformat() if offer else None, "music": None,
            "activity_id": _start_activity(_TITLES[trip["activity"]], trip["minutes"])}
    presence.set_plan(plan)
    say = _ENJOY[trip["activity"]] + (" Want the music on the bathroom speaker?" if offer else "")
    return {"activity": trip["activity"], "say": say, "offer": offer}


def _queue(action: str, **args) -> dict:
    from server.services.system_controls import pc_control       # one queue for everything the PC reporter does

    return pc_control.send(action, **args)


def answer_offer(text: str, at: datetime | None = None) -> str | None:
    """A "yes" / "no" to the music offer, while it's open. None when there's no open offer or it isn't an answer."""
    at = at or _now()
    plan = presence.get_plan(now=at)
    if not plan or not plan.get("offer_until") or at > datetime.fromisoformat(plan["offer_until"]):
        return None
    if YES.search(text or ""):
        cmd = _queue("audio_to", device=_bathroom_speaker())
        presence.update_plan(offer_until=None, music={"asked": at.isoformat(), "command": cmd["id"], "ok": None})
        return "Moving the music to the bathroom speaker."
    if NO.search(text or ""):
        presence.update_plan(offer_until=None)
        return "Okay, it stays here."
    return None


def fast_answer(message: str) -> str | None:
    """For the chat pipeline: answer the music offer, or note a trip. None: not about this."""
    reply = answer_offer(message)
    if reply:
        return reply
    heard = note(message)
    return heard["say"] if heard else None


def take_pc_commands() -> list[dict]:
    from server.services.system_controls import pc_control

    return pc_control.take()


def pc_done(results: list[dict]) -> None:
    """The PC reporter's results for commands it ran: {"id", "ok", "device"}."""
    plan = presence.get_plan()
    music = (plan or {}).get("music") or {}
    for r in results or []:
        if music and r.get("id") == music.get("command"):
            presence.update_plan(music={**music, "ok": bool(r.get("ok")), "device": r.get("device")})
            if not r.get("ok"):
                logger.warning("Couldn't move the music: %s", r.get("error"))
    trip = presence.status().get("last_trip") or {}
    for r in results or []:
        if trip and r.get("id") == (trip.get("music") or {}).get("restore"):
            presence.update_last_trip(music={**trip["music"], "restored": bool(r.get("ok"))})


def after_body(events: list[dict], at: datetime | None = None) -> None:
    """Hooked after each body sample: going out of view starts a planned trip, coming back ends it (the same as
    the camera page's arrive / leave, which can miss one)."""
    at = at or _now()
    for e in events:
        if e.get("kind") != "state":
            continue
        if e.get("to") == "away":
            presence.trip_left(at)
        elif e.get("from") == "away":
            status = presence.trip_back(at)
            if status:
                after_presence("arrive", status, now=at)


def after_presence(event: str, status: dict, now: datetime | None = None) -> None:
    """Hooked after the camera page reports arrive/leave: a trip that just ended closes its activity and brings
    the music back."""
    if event != "arrive":
        return
    now = now or _now()
    trip = status.get("last_trip")
    if not trip or not trip.get("back") or now - datetime.fromisoformat(trip["back"]) > TRIP_JUST_ENDED:
        return
    if trip.get("closed"):
        return
    _finish_activity(trip.get("activity_id"))
    music = trip.get("music") or {}
    update = {"closed": True}
    if music.get("ok"):
        cmd = _queue("audio_restore")
        update["music"] = {**music, "restore": cmd["id"]}
    presence.update_last_trip(**update)
