"""Unprompted awareness for the Visual intelligence app: when Luna should speak up on its own.

The camera page asks every few seconds. Everything the camera knows is put
into a Snapshot (presence, posture and sleep, faces in view, tracked objects,
room events, what's playing, the time) and a set of rules decides whether
something is worth saying, like a good assistant would:

  back_from         back from a bath or shower they mentioned (away_plans): how long it took
  welcome_back      back after a while, plus anything that moved meanwhile
  still_here        said they were heading out, still in view minutes later
  forgot_item       heading out while keys / wallet / phone / glasses / bag are still in view
  sit_long          sitting for an hour
  late_night        up and active after 1 AM (once a night)
  good_morning      woke up: how long they slept
  stranger          someone unrecognized is in the room while the owner isn't
  guest             an unrecognized face while the owner is there: offer to remember them (once per face)
  visitor           a named person (not the owner) shows up
  fall              went from standing to lying fast, not onto a bed or sofa
  sleep_media       fell asleep with music on: pause it (white noise / sleep sounds are left alone)

Each rule has a cooldown so it never nags, and Luna stays quiet while the
user sleeps (except for a possible fall). Rules are pure functions of the
snapshot, so they're tested without a camera.
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

WELCOME_AFTER = timedelta(minutes=10)
STILL_HERE_AFTER = timedelta(minutes=3)
FORGOT_WINDOW = timedelta(minutes=2)
STRANGER_AFTER = timedelta(seconds=15)
VISITOR_GAP = timedelta(minutes=30)
FALL_WINDOW = timedelta(seconds=6)
OWNER_RECENT = timedelta(minutes=5)

ESSENTIALS = re.compile(r"\b(keys?|keychain|wallet|purse|phone|smartphone|glasses|sunglasses|bag|backpack|"
                        r"earbuds|airpods|badge|id card|umbrella|charger|laptop)\b", re.I)
SLEEP_SOUNDS = re.compile(r"\b(white|brown|pink) noise\b|\bsleep|\brain\b|\bambient|\blullab|\bocean waves|\bfan sound", re.I)
SOFT_LANDING = re.compile(r"\b(bed|sofa|couch|mattress|futon|recliner)\b", re.I)

COOLDOWN = {
    "welcome_back": timedelta(minutes=10), "still_here": timedelta(minutes=15), "forgot_item": timedelta(minutes=10),
    "sit_long": timedelta(minutes=45), "late_night": timedelta(hours=8), "good_morning": timedelta(hours=6),
    "stranger": timedelta(minutes=10), "guest": timedelta(days=30), "visitor": VISITOR_GAP,
    "fall": timedelta(minutes=2), "sleep_media": timedelta(hours=1), "back_from": timedelta(minutes=5),
}


@dataclass
class Snapshot:
    now: datetime                                   # local time (aware)
    owner: str = ""                                 # the user's name, as they named their own face
    present: bool = False
    present_since: datetime | None = None
    away_seconds_before: float | None = None        # length of the absence that just ended
    body_state: str = "away"
    body_history: list[dict] = field(default_factory=list)      # [{kind, at, …}] from body_state
    faces: list[dict] = field(default_factory=list)              # [{person_id, name, label}] in view now
    objects: list[dict] = field(default_factory=list)            # confirmed tracks [{label, occluded, …}]
    room_events: list[dict] = field(default_factory=list)        # scene memory events [{kind, at, label, …}]
    leaving_said_at: datetime | None = None
    media: dict | None = None                                    # spotify current
    where: dict = field(default_factory=dict)                    # label → place in words
    plan: dict | None = None                                     # a trip they said they're taking (presence)
    last_trip: dict | None = None                                # the latest finished trip
    quiet: bool = False                                          # away mode "sleep": said good night
    away_brief: str = ""                                         # back from "out": the welcome-back brief (away_mode)
    morning_extra: str = ""                                      # weather and today's list for the good-morning line


@dataclass
class Nudge:
    kind: str
    say: str = ""
    action: str = ""            # e.g. "pause_media"; carried out by the server
    key: str = ""               # cooldown key (defaults to kind)


def _dur(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return "less than a minute"
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    hours, rest = divmod(minutes, 60)
    return f"{hours} hour{'s' if hours != 1 else ''}" + (f" {rest} minute{'s' if rest != 1 else ''}" if rest else "")


def _t(iso: str) -> datetime:
    dt = datetime.fromisoformat(iso)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _recent(events: list[dict], kind: str, now: datetime, window: timedelta) -> list[dict]:
    return [e for e in events if e.get("kind") == kind and now - _t(e["at"]) <= window]


def _owner_in_view(s: Snapshot) -> bool:
    return bool(s.owner) and any((f.get("name") or "").lower() == s.owner.lower() for f in s.faces)


# ── Rules ─────────────────────────────────────────────────────────────────────

def _just_back(s: Snapshot) -> dict | None:
    t = s.last_trip
    if not (s.present and t and t.get("back")) or s.now - _t(t["back"]) > timedelta(minutes=1):
        return None
    return t


def back_from(s: Snapshot, _: dict) -> list[Nudge]:
    t = _just_back(s)
    if not t or not t.get("announce"):
        return []
    text = f"Back from {t.get('noun') or 'your ' + t.get('activity', 'break')}. {_dur(t.get('seconds') or 0).capitalize()}."
    if (t.get("music") or {}).get("restore"):
        text += " Music's back on the PC."
    return [Nudge("back_from", text, key=f"back_from:{t['back']}")]


def _heading_out(s: Snapshot) -> bool:
    """Said they're heading out, and not since then that it's just a bath / shower inside."""
    if not s.leaving_said_at:
        return False
    said = s.plan.get("said") if s.plan else None
    return not (said and _t(said) >= s.leaving_said_at)


def welcome_back(s: Snapshot, _: dict) -> list[Nudge]:
    if s.away_brief and s.present:
        return [Nudge("welcome_back", s.away_brief)]          # left the house (away mode): the full brief
    if not (s.present and s.present_since and s.away_seconds_before) or s.now - s.present_since > timedelta(minutes=1):
        return []
    if _just_back(s):
        return []          # back_from covers it (or stays quiet for a quick trip)
    if s.away_seconds_before < WELCOME_AFTER.total_seconds():
        return []
    text = f"Welcome back. You were out for {_dur(s.away_seconds_before)}."
    left_at = s.present_since - timedelta(seconds=s.away_seconds_before)
    moved = [e for e in s.room_events if e.get("kind") == "moved" and left_at <= _t(e["at"]) <= s.present_since]
    if moved:
        things = ", ".join(sorted({e["label"] for e in moved})[:3])
        text += f" While you were out, the {things} moved."
    return [Nudge("welcome_back", text)]


def still_here(s: Snapshot, _: dict) -> list[Nudge]:
    if not (s.present and _heading_out(s)) or s.now - s.leaving_said_at < STILL_HERE_AFTER:
        return []
    minutes = round((s.now - s.leaving_said_at).total_seconds() / 60)
    return [Nudge("still_here", f"You said you were heading out {minutes} minutes ago. Looking for something?")]


def forgot_item(s: Snapshot, _: dict) -> list[Nudge]:
    if not _heading_out(s) or s.now - s.leaving_said_at > FORGOT_WINDOW:
        return []
    left = [o["label"] for o in s.objects if ESSENTIALS.search(o.get("label", ""))]
    if not left:
        return []
    item = left[0]
    place = s.where.get(item)
    return [Nudge("forgot_item", f"Your {item} {'are' if item.endswith('s') else 'is'} still here"
                  + (f", {place}." if place else "."))]


def sit_long(s: Snapshot, _: dict) -> list[Nudge]:
    hit = _recent(s.body_history, "sit_long", s.now, timedelta(minutes=2))
    if not hit or s.body_state != "sitting":
        return []
    return [Nudge("sit_long", f"You've been sitting for {_dur(hit[-1]['minutes'] * 60)}. Good moment to stretch.")]


def late_night(s: Snapshot, _: dict) -> list[Nudge]:
    if not (1 <= s.now.hour < 5) or not s.present or s.body_state not in ("sitting", "standing", "present"):
        return []
    return [Nudge("late_night", f"It's {s.now.strftime('%I:%M').lstrip('0')}. Want me to start winding things down?",
                  key=f"late_night:{s.now.date()}")]


def good_morning(s: Snapshot, _: dict) -> list[Nudge]:
    woke = [e for e in _recent(s.body_history, "state", s.now, timedelta(minutes=2)) if e.get("from") == "sleeping"]
    if not woke or (woke[-1].get("slept_minutes") or 0) < 60:
        return []
    greeting = "Morning." if 4 <= s.now.hour < 12 else "You're up."
    return [Nudge("good_morning", f"{greeting} You slept {_dur(woke[-1]['slept_minutes'] * 60)}.{s.morning_extra}")]


def strangers(s: Snapshot, state: dict) -> list[Nudge]:
    """Unrecognized faces: a security heads-up when the owner isn't around, a quiet offer when they are."""
    since = state.setdefault("unknown_since", {})
    unnamed = {f["person_id"]: f for f in s.faces if not f.get("name")}
    for pid in list(since):
        if pid not in unnamed:
            del since[pid]
    for pid in unnamed:
        since.setdefault(pid, s.now)
    if _owner_in_view(s):
        state["owner_seen"] = s.now
    lasting = [pid for pid, t0 in since.items() if s.now - t0 >= STRANGER_AFTER]
    if not lasting or not s.owner:
        return []      # no owner name: every face is "unknown", so don't cry wolf
    if _owner_in_view(s):
        return [Nudge("guest", "Want me to remember your guest? Tap their face and give me a name.",
                      key=f"guest:{lasting[0]}")]
    owner_seen = state.get("owner_seen")
    if owner_seen and s.now - owner_seen < OWNER_RECENT:
        return []      # likely the owner at an angle face matching hasn't learned yet
    return [Nudge("stranger", "There's someone here I don't recognize.")]


def visitors(s: Snapshot, state: dict) -> list[Nudge]:
    seen = state.setdefault("named_last_seen", {})
    out = []
    for f in s.faces:
        name = f.get("name")
        if not name or (s.owner and name.lower() == s.owner.lower()):
            continue
        last = seen.get(name)
        if last is None or s.now - last > VISITOR_GAP:
            out.append(Nudge("visitor", f"{name} is here.", key=f"visitor:{name.lower()}"))
        seen[name] = s.now
    return out


def fall(s: Snapshot, _: dict) -> list[Nudge]:
    for e in _recent(s.body_history, "state", s.now, FALL_WINDOW):
        if e.get("from") == "standing" and e.get("to") == "lying" and not SOFT_LANDING.search(e.get("seat") or ""):
            soft = any(SOFT_LANDING.search(o.get("label", "")) for o in s.objects if not o.get("occluded"))
            if not soft:
                return [Nudge("fall", "Are you okay? Say something if you need help.")]
    return []


def sleep_media(s: Snapshot, _: dict) -> list[Nudge]:
    m = s.media
    if s.body_state != "sleeping" or not m or not m.get("is_playing"):
        return []
    if SLEEP_SOUNDS.search(f"{m.get('title', '')} {m.get('artist', '')} {m.get('album', '')}"):
        return []
    return [Nudge("sleep_media", action="pause_media")]


RULES = (fall, good_morning, back_from, welcome_back, forgot_item, still_here, visitors, strangers, sit_long, late_night, sleep_media)


class Awareness:
    def __init__(self) -> None:
        self.last: dict[str, datetime] = {}
        self.state: dict = {}
        self._lock = threading.Lock()

    def evaluate(self, s: Snapshot) -> list[Nudge]:
        """Nudges worth acting on now. At most one spoken nudge per call; actions always go through."""
        with self._lock:
            out: list[Nudge] = []
            spoken = False
            for rule in RULES:
                for nudge in rule(s, self.state):
                    key = nudge.key or nudge.kind
                    last = self.last.get(key)
                    if last and s.now - last < COOLDOWN.get(nudge.kind, timedelta(minutes=10)):
                        continue
                    if nudge.say:
                        if spoken or ((s.body_state == "sleeping" or s.quiet) and nudge.kind not in ("fall", "good_morning")):
                            continue
                        spoken = True
                    self.last[key] = s.now
                    out.append(nudge)
            return out


awareness = Awareness()
