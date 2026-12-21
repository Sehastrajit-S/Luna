"""Answers about the room, straight from the camera's memory.

Two uses:
  - Tools for the chat model (room_where_is, room_changes, room_near, room_inventory): small, exact answers it asks for when a
    question needs the room memory, instead of the whole memory being pasted into every prompt.
  - Instant answers (fast_answer) for the most common questions ("where are my keys?", "what changed?",
    "how long have I been here?"), with no model at all: no GPU time and nothing invented.

Times are relative ("20 minutes ago") so they never depend on the server's time zone.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from server.services.perception import presence, scene_memory
from server.services.perception.object_names import canonical

_FILLER = re.compile(r"^(?:my|the|a|an|our|your|that|this|those|these)\s+")
MAX_ITEMS = 3


def _snap(events: int) -> dict:
    return scene_memory.snapshot(path=scene_memory._PATH, events=events)


def _ago(minutes: float) -> str:
    if minutes < 1:
        return "just now"
    if minutes < 60:
        n = round(minutes)
        return f"{n} minute{'s' if n != 1 else ''} ago"
    hours = minutes / 60
    if hours < 24:
        n = round(hours)
        return f"{n} hour{'s' if n != 1 else ''} ago"
    n = round(hours / 24)
    return f"{n} day{'s' if n != 1 else ''} ago"


def _span(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return "under a minute"
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    h, m = divmod(minutes, 60)
    return f"{h} hour{'s' if h != 1 else ''}" + (f" {m} minute{'s' if m != 1 else ''}" if m else "")


def _minutes_since(iso: str, now: datetime) -> float:
    return (now - datetime.fromisoformat(iso)).total_seconds() / 60


def _thing(text: str) -> str:
    return canonical(_FILLER.sub("", str(text or "").strip().lower()))


def find(thing: str) -> list[dict]:
    """Remembered things matching `thing` (by name, a name it was called before, or a word of its name)."""
    name = _thing(thing)
    if not name:
        return []
    objects = _snap(events=0)["objects"]
    exact = [o for o in objects if o["label"] == name or name in o.get("names", [])]
    if exact:
        return exact
    words = set(name.split())
    return [o for o in objects if words & set(o["label"].split()) and not (words & {"box", "bag"} and len(words) == 1)]


def _place(o: dict) -> str:
    if o.get("view") == scene_memory.VIEW_OUT:
        return f"last seen {_ago(o['minutes_ago'])}, outside the camera's view now"
    if o.get("view") == scene_memory.VIEW_UNPLACED:
        return f"last seen {_ago(o['minutes_ago'])}; the camera has been moved since"
    text = f"{o['where']}, {_ago(o['minutes_ago'])}"
    if o.get("status") == "missing":
        text += " (it wasn't there when I last checked)"
    return text


def where_is(thing: str) -> str:
    found = find(thing)
    name = _thing(thing) or str(thing).strip()
    if not found:
        return f"I haven't seen a {name} on the camera."
    parts = [f"the {o['label']}: {_place(o)}" for o in found[:MAX_ITEMS]]
    text = "; ".join(parts)
    return text[0].upper() + text[1:] + "."


def _event_text(e: dict, now: datetime) -> str | None:
    when = _ago(_minutes_since(e["at"], now))
    kind = e.get("kind")
    if kind == "moved":
        if e.get("from") and e.get("from") == e.get("to"):
            return None                       # same place in words: the detector's box jittered, nothing moved
        return f"the {e['label']} moved from {e.get('from', 'its spot')} to {e.get('to', 'somewhere else')} ({when})"
    if kind == "missing":
        return f"the {e['label']} is no longer at {e.get('where', 'its spot')} ({when})"
    if kind == "relabeled":
        return f"what I took for a {e.get('from_label')} is a {e['label']} ({when})"
    if kind == "camera_moved":
        return f"the camera was {'moved' if e.get('how') == 'panned' else 'pointed somewhere new'} ({when})"
    verbs = {"touch": "touched", "pick_up": "picked up", "sit": "sat on", "stand_up": "got up from"}
    if kind in verbs:
        return f"you {verbs[kind]} the {e['label']} ({when})"
    return None


def what_changed(minutes: int = 120, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    minutes = max(1, min(int(minutes or 120), 7 * 24 * 60))
    events = [e for e in _snap(events=200)["events"] if _minutes_since(e["at"], now) <= minutes]
    # Camera moves are about the camera, not the room: one line at most, not one per nudge.
    camera = [e for e in events if e.get("kind") == "camera_moved"]
    lines = list(dict.fromkeys(t for t in (_event_text(e, now) for e in events if e.get("kind") != "camera_moved") if t))[:6]
    if not lines:
        if camera:
            return (f"Nothing in the room changed in the last {_span(minutes * 60)}; only the camera was moved"
                    + (f" ({len(camera)} times)." if len(camera) > 1 else "."))
        return f"Nothing has changed in the last {_span(minutes * 60)}."
    text = "; ".join(lines)
    if camera:
        text += "; the camera was also moved, so some of that may just be a new angle"
    return text[0].upper() + text[1:] + "."


def whats_near(thing: str) -> str:
    found = [o for o in find(thing) if not o.get("view")]
    if not found:
        return f"I don't know where the {_thing(thing) or thing} is in the current view."
    target = found[0]
    others = [o for o in _snap(events=0)["objects"] if o["id"] != target["id"] and not o.get("view")]
    near = sorted(others, key=lambda o: scene_memory._dist(o["box"], target["box"]))
    near = [o for o in near if scene_memory._dist(o["box"], target["box"]) < 0.3][:5]
    if not near:
        return f"Nothing else I remember is near the {target['label']}."
    return f"Near the {target['label']}: " + ", ".join(o["label"] for o in near) + "."


def _plural(label: str, n: int) -> str:
    if n == 1:
        return label
    head, _, last = label.rpartition(" ")
    if last in ("shelf", "scarf", "half", "leaf", "loaf", "knife", "wolf"):
        last = last[:-2] + "ves" if last.endswith("fe") else last[:-1] + "ves"
    elif last.endswith(("s", "x", "ch", "sh")):
        last += "es" if not last.endswith("s") or last.endswith("ss") else ""
    elif last.endswith("y") and last[-2:-1] not in "aeiou":
        last = last[:-1] + "ies"
    else:
        last += "s"
    return f"{n} {(head + ' ' if head else '') + last}"


NOW_MINUTES = 3        # seen this recently = in view right now
USUAL_SEEN = 50        # seen this many times = part of the room
MIN_SEEN = 2           # seen once = maybe a misread; twice or more = it was really here at some point


def inventory(now: datetime | None = None, limit: int = 14) -> str:
    """Everything the camera remembers in the room: what's in view now, what's usually here, and what came
    and went (with when it was last seen). Seen rarely doesn't mean wrong: things get brought in and taken out."""
    now = now or datetime.now(timezone.utc)
    objects = [o for o in _snap(events=0)["objects"] if o.get("seen", 0) >= MIN_SEEN and not o.get("hidden")]
    if not objects:
        return "I don't remember anything in the room yet: the camera hasn't seen enough."
    groups: dict[str, list[dict]] = {}
    for o in objects:
        groups.setdefault(o["label"], []).append(o)

    now_, usual, earlier = [], [], []
    for label, items in groups.items():
        recent = min(o["minutes_ago"] for o in items)
        # Counts only for what's in view together: the same bed seen from two camera angles is stored twice.
        in_view = [o for o in items if o["minutes_ago"] <= NOW_MINUTES]
        name = label
        if in_view:
            now_.append((recent, _plural(label, len(in_view))))
        elif max(o.get("seen", 0) for o in items) >= USUAL_SEEN:
            usual.append((-max(o.get("seen", 0) for o in items), name))
        else:
            earlier.append((recent, f"{name} ({_ago(recent)})"))

    parts = []
    if now_:
        parts.append("In view now: " + ", ".join(n for _, n in sorted(now_)[:limit]) + ".")
    if usual:
        parts.append(("Usually here: " if now_ else "Usually here (the camera can't see them right now): ")
                     + ", ".join(n for _, n in sorted(usual)[:limit]) + ".")
    if earlier:
        shown = sorted(earlier)[:limit]
        more = len(earlier) - len(shown)
        parts.append("Seen earlier: " + ", ".join(n for _, n in shown) + (f", and {more} more." if more > 0 else "."))
    return " ".join(parts)


def time_here(now: datetime | None = None) -> str | None:
    s = presence.status(path=presence._PATH, now=now)
    if s["present"]:
        return f"You've been here {_span(s['here_seconds'])}."
    if s["last_left"]:
        last = next((r for r in reversed(s["recent"]) if r["end"]), None)
        stayed = f"You were here {_span(last['seconds'])}; " if last else ""
        return f"{stayed}you left {_ago(s['away_seconds'] / 60)}."
    return None


# ── Instant answers ──────────────────────────────────────────────────────────

_LEAD = r"^(?:(?:hey|ok|okay)\s+)?(?:luna[,\s]+)?(?:do\s+you\s+know\s+|can\s+you\s+tell\s+me\s+)?"
_WHERE_RE = re.compile(
    _LEAD + r"(?:where(?:'s|\s+is|\s+are|\s+did\s+i\s+(?:put|leave|last\s+see|keep))|have\s+you\s+seen|did\s+you\s+see)"
    r"\s+(?P<thing>(?:my|the|our)\s+[a-z][a-z \-']{0,40}?)(?:\s+(?:go|went|now|at|again|today))?\s*\??$", re.I)
_CHANGED_RE = re.compile(
    _LEAD + r"(?:what(?:'s|\s+has|\s+have)?\s+(?:changed|moved)|(?:has\s+)?anything\s+(?:changed|moved)|did\s+anything\s+(?:change|move))"
    r"(?:\s+(?:in\s+(?:the|my|here)\s*(?:room)?|here|since\s+i\s+left|while\s+i\s+was\s+(?:out|away|gone)))?\s*\??$", re.I)
_LIST_RE = re.compile(
    _LEAD + r"(?:(?:please\s+)?(?:list|name|tell\s+me)\s+(?:me\s+)?(?:everything|all\s+(?:the\s+)?(?:things|stuff|items|objects))"
    r"|what(?:'s|\s+is|\s+all\s+is|\s+(?:things|stuff|items|objects)\s+(?:are|is))|what\s+do\s+i\s+have|what\s+(?:all\s+)?(?:is|are)\s+there)"
    r"\s+(?:that\s+(?:is|are)\s+|there\s+)?(?:in\s+(?:my|the|this)\s+room|in\s+here)(?:\s+(?:right\s+)?now)?\s*\??$", re.I)
_POSTURE_RE = re.compile(
    _LEAD + r"how\s+long\s+(?:have\s+i\s+been|was\s+i|am\s+i)\s+(?:been\s+)?(?P<what>sitting|standing|lying(?:\s+down)?|in\s+bed|"
    r"laying(?:\s+down)?|on\s+(?:the|my)\s+(?:chair|bed))(?:\s+(?:here|down|there|at\s+(?:my|the)\s+desk|on\s+(?:the|my)\s+\w+))?\s*\??$",
    re.I)
_POSTURE_STATE = {"sitting": "sitting", "on the chair": "sitting", "on my chair": "sitting", "standing": "standing",
                  "lying": "lying", "laying": "lying", "in bed": "in_bed", "on the bed": "in_bed", "on my bed": "in_bed"}
_POSTURE_WORDS = {"sitting": "sitting", "standing": "standing", "lying": "lying down", "in_bed": "in bed",
                  "sleeping": "asleep", "present": "in the room", "away": "out of the room"}


def posture_time(what: str, now: datetime | None = None) -> str | None:
    """How long the camera has seen you in a posture ("how long have I been sitting here?")."""
    from server.services.activity.body_state import tracker

    now = now or datetime.now(timezone.utc)
    snap = tracker.snapshot()
    last = snap.get("last_sample")
    if not last or (now - datetime.fromisoformat(last)).total_seconds() > 120:
        return "The camera isn't on, so I can't tell."
    key = re.sub(r"\s+down$", "", " ".join(what.lower().split()))
    wanted = _POSTURE_STATE.get(key, key)
    state = snap.get("state") or "away"
    since = snap.get("since")
    span = _span((now - datetime.fromisoformat(since)).total_seconds()) if since else None
    if state == wanted or (wanted == "in_bed" and state == "sleeping"):
        return (f"About {span}." if not span.startswith("under") else "Under a minute.") if span else "A little while."
    return f"You're not {_POSTURE_WORDS.get(wanted, wanted)} right now — you've been {_POSTURE_WORDS.get(state, state)}" + (f" for {span}." if span else ".")


_HERE_RE = re.compile(
    _LEAD + r"how\s+long\s+(?:have\s+i\s+been|was\s+i|am\s+i|did\s+i\s+stay)\s+(?:here|in\s+(?:the|my)\s+room|at\s+(?:my|the)\s+desk)\s*\??$",
    re.I)


def fast_answer(message: str) -> str | None:
    """An instant answer for a common room question, or None (then the chat model handles it, with the tools).
    Only answers when the memory actually knows: an unknown thing goes to the model, which can say so in context."""
    text = " ".join(str(message or "").split()).strip()
    if not text or len(text) > 120:
        return None
    m = _WHERE_RE.match(text)
    if m:
        return where_is(m.group("thing")) if find(m.group("thing")) else None
    if _CHANGED_RE.match(text):
        if not _snap(events=1)["events"]:
            return None
        return what_changed(120)
    m = _POSTURE_RE.match(text)
    if m:
        return posture_time(m.group("what"))
    if _HERE_RE.match(text):
        return time_here()
    if _LIST_RE.match(text):
        return inventory()
    return None
