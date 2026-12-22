"""
Activity tracker — understands what the user is currently doing,
tracks progress, and maintains a live "what's happening now" context.
Luna uses this to ask smart follow-ups and tie tasks to ongoing work.
"""
import json
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from sqlalchemy.orm import Session
from sqlalchemy import Column, Integer, String, Text, DateTime, Boolean, JSON, Float
from server.models.database import Base, SessionLocal
from server.services.llm import ollama

logger = logging.getLogger(__name__)

# How long an activity can run before it's auto-completed (hours).
# Applies when no estimated_duration_minutes is set.
_CATEGORY_MAX_HOURS: dict[str | None, float] = {
    "entertainment": 3,
    "personal":      2,
    "social":        3,
    "health":        2,
    "work":          6,
    "study":         6,
    "creative":      6,
    "meal":          1.5,
    "errands":       3,
    None:            3,   # default
}

# Marker in Activity.description identifying rows created from real Spotify
# playback state (as opposed to a text-guessed "the user said 'play X'").
SPOTIFY_ACTIVITY_MARKER = "spotify_playback"


class Activity(Base):
    __tablename__ = "activities"
    id = Column(Integer, primary_key=True, index=True)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    status = Column(String, default="in_progress")  # in_progress|done|paused|abandoned
    category = Column(String, nullable=True)  # work|study|personal|creative|health|social
    progress_notes = Column(JSON, default=list)  # list of {note, ts} dicts
    started_at = Column(DateTime, default=datetime.utcnow)
    last_updated = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
    estimated_duration_minutes = Column(Integer, nullable=True)
    source_conversation_id = Column(Integer, nullable=True)
    confidence = Column(Float, default=0.8)
    # Last time the PC showed this activity happening (its video in front). Set only for things the PC can
    # see; while recent, the PC decides when it ends, not the timers.
    pc_seen_at = Column(DateTime, nullable=True)


ACTIVITY_EXTRACT_SYSTEM = """You extract the user's current activities from their message.
Return a JSON array with one object per activity, or [] if no activity is mentioned.
Two things at once are two activities: "eating dinner while watching a movie" is a meal AND a movie,
each with its own title and category. Never merge them into one title.

Detect:
- What they are currently doing or working on
- Whether it's ongoing, just started, or just finished
- Category: work|study|personal|creative|health|social|errands|entertainment|meal
- Who is doing it: "user" when the user does it (alone or with others), "other" when it is someone else's
  activity the user only mentions ("my roommate is watching the game" is "other")
- How long it usually takes, in minutes, when you can tell: a movie ~130, an episode ~45, a meal ~40,
  a delivery the user says arrives in 35 minutes = 35, a workout ~60. null if you can't tell.

Output format:
[
  {
    "title": "short activity title",
    "description": "more detail if available",
    "status": "in_progress" | "done" | "paused",
    "category": "work",
    "who": "user",
    "estimated_duration_minutes": null or number
  }
]

Only return the JSON array. No other text."""

# What the PC can show happening, and how an activity the user mentioned is recognised as one of those.
_WATCH_RE = re.compile(r"\b(?:watch\w*|movie|film|show|episode|series|season|netflix|youtube|prime video|hulu|"
                       r"disney|crunchyroll|anime|documentary|stream\w*|twitch|vlc)\b", re.IGNORECASE)
_PLAY_RE = re.compile(r"\b(?:play\w*|gam(?:e|es|ing)|valorant|minecraft|siege|fortnite|apex)\b", re.IGNORECASE)
_CALL_RE = re.compile(r"\b(?:call\w*|meeting|zoom|teams|meet|interview|standup|stand-up)\b", re.IGNORECASE)


@dataclass(frozen=True)
class PcKind:
    marker: str              # description of activities the PC opened itself
    category: str
    title: str               # "{}" = what the PC shows (the video, the game, the app)
    start_after: timedelta   # shown this long, nothing said: it's happening
    grace: timedelta         # gone this long: it ended (when it was last seen)
    paused_grace: timedelta = timedelta(0)


PC_KINDS = {
    "watching": PcKind("pc_media", "entertainment", "Watching {}", timedelta(minutes=5), timedelta(minutes=3),
                       paused_grace=timedelta(minutes=20)),
    "gaming": PcKind("pc_gaming", "entertainment", "Playing {}", timedelta(minutes=2), timedelta(minutes=5)),
    "call": PcKind("pc_call", "social", "On a call ({})", timedelta(seconds=30), timedelta(minutes=1)),
    "working": PcKind("pc_working", "work", "Working in {}", timedelta(minutes=10), timedelta(minutes=15)),
}
PC_ACTIVITY_MARKER = PC_KINDS["watching"].marker
PC_KEEPS_ALIVE = timedelta(minutes=10)     # seen on the PC this recently: the timers don't end it
PC_ACTIVE_IDLE_S = 120                     # input within this many seconds: someone is using the PC
ROOM_AWAY_ENDS = timedelta(minutes=20)     # out of the camera's room this long ends what was going on in it
ROOM_KINDS = {"entertainment", "work", "study", "creative"}
OFF_PC_CATEGORIES = {"meal", "errands"}   # never tied to what the PC shows, whatever their titles say
# Things done out of the house: they end when the user is back home. Back this soon after leaving, they didn't
# happen ("heading to the gym", then straight back to the desk).
_OUT_RE = re.compile(r"\b(?:gym|work\s*out|workout|run(?:ning)?|jog\w*|hike|hiking|errands?|grocer\w*|shopping|"
                     r"store|mall|supermarket|haircut|barber|doctor|dentist|appointment|class|lecture|campus|office|"
                     r"restaurant|dinner\s+out|bar|party|cinema|theater|theatre)\b", re.IGNORECASE)
OUT_PLAN_BEFORE = timedelta(minutes=30)    # said this long before leaving still counts as that trip
OUT_CALLED_OFF = timedelta(minutes=15)     # back within this: the plan was called off

# kind -> (what the PC shows, since when, last seen), before it counts. A switch away shorter than the kind's
# grace (alt-tabbing out of a game between rounds) keeps the clock running.
_pc_pending: dict[str, tuple[str, datetime, datetime]] = {}


def _user_day(dt: datetime) -> date:
    """The user's calendar day of a naive-UTC time (midnight is theirs, not UTC's)."""
    from server.services.location.geo import user_tz

    return dt.replace(tzinfo=timezone.utc).astimezone(user_tz()).date()


def _parse_activities(raw: str) -> list[dict]:
    """The model's answer as a list of activity dicts: a JSON array, one object, null, or text around them."""
    raw = (raw or "").strip()
    if not raw or raw.lower() in ("null", "[]"):
        return []
    for pattern in (r"\[.*\]", r"\{.*\}"):
        match = re.search(pattern, raw, re.DOTALL)
        if not match:
            continue
        try:
            data = json.loads(match.group())
        except ValueError:
            continue
        items = data if isinstance(data, list) else [data]
        return [d for d in items if isinstance(d, dict)]
    return []


def is_out_activity(act: "Activity") -> bool:
    """Done out of the house (the gym, errands, a class): ends when the user is back home."""
    if act.description in (SPOTIFY_ACTIVITY_MARKER, *(k.marker for k in PC_KINDS.values())):
        return False
    return act.category == "errands" or bool(_OUT_RE.search(f"{act.title or ''} {act.description or ''}"))


def is_watch_activity(act: "Activity") -> bool:
    return pc_kind_of(act) == "watching"


def pc_kind_of(act: "Activity") -> str | None:
    """Which PC kind an activity is: its own marker, or what the user's words say it is."""
    for name, kind in PC_KINDS.items():
        if act.description == kind.marker:
            return name
    if act.description == SPOTIFY_ACTIVITY_MARKER:
        return None
    if act.category in OFF_PC_CATEGORIES:
        return None                 # a meal "while watching a movie" ends when you're done eating, not with the movie
    text = f"{act.title or ''} {act.description or ''}"
    if _WATCH_RE.search(text):
        return "watching"
    if _PLAY_RE.search(text):
        return "gaming"
    if _CALL_RE.search(text):
        return "call"
    if act.category in ("work", "study", "creative"):
        return "working"
    return None


def _room_state(now: datetime) -> dict:
    """What the camera and away mode say, for room and sleep boundaries: {"mode", "mode_since", "camera_on",
    "present", "last_left"} (naive UTC times). Empty when they can't be read."""
    out: dict = {}
    try:
        from server.services.away import mode as away_mode
        from server.services.perception import presence

        status = away_mode.status()
        if status.get("mode") and status.get("since"):
            out["mode"] = status["mode"]
            out["mode_since"] = _naive_utc(status["since"])
        back = status.get("last_back") or {}
        if back.get("mode") == "out" and back.get("since") and back.get("at"):
            out["back_from_out"] = (_naive_utc(back["since"]), _naive_utc(back["at"]))
        aware_now = now.replace(tzinfo=timezone.utc)
        out["camera_on"] = bool(away_mode._camera_on(aware_now))
        pres = presence.status(now=aware_now)
        out["present"] = bool(pres.get("present"))
        out["last_left"] = _naive_utc(pres["last_left"]) if pres.get("last_left") else None
    except Exception:          # no camera, no away mode: no room boundaries
        pass
    return out


def _naive_utc(value) -> datetime:
    dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt

PROGRESS_CHECK_SYSTEM = """You are checking if the user's message contains an update about an ongoing activity.
Given the current activity context, does the message indicate:
- Progress was made?
- The activity is done?
- The activity is paused or abandoned?
- No update about the activity?

Return JSON: {"update": "progress"|"done"|"paused"|"abandoned"|"none", "note": "brief note about what changed"}"""


class ActivityTracker:
    def __init__(self, db: Session):
        self.db = db

    def recent_media(self, hours: float = 6, limit: int = 4) -> list[Activity]:
        """Tracks that finished in the last few hours (Spotify sync), newest first."""
        since = datetime.utcnow() - timedelta(hours=hours)
        return (
            self.db.query(Activity)
            .filter(
                Activity.description == SPOTIFY_ACTIVITY_MARKER,
                Activity.status == "done",
                Activity.completed_at >= since,
            )
            .order_by(Activity.completed_at.desc())
            .limit(limit)
            .all()
        )

    def get_current_activities(self) -> list[Activity]:
        now = datetime.utcnow()
        candidates = (
            self.db.query(Activity)
            .filter(Activity.status == "in_progress")
            .order_by(Activity.last_updated.desc())
            .limit(20)
            .all()
        )
        live: list[Activity] = []
        room = _room_state(now) if candidates else {}
        try:
            from server.services.training import dataset_recorder

            reporter_on = dataset_recorder.pc_state() is not None
        except Exception:
            reporter_on = False

        def end(act: Activity, at: datetime, why: str) -> None:
            act.status = "done"
            act.completed_at = min(max(at, act.started_at), now)
            notes = list(act.progress_notes or [])
            notes.append({"note": why, "ts": now.isoformat()})
            act.progress_notes = notes
            self.db.commit()

        for act in candidates:
            elapsed_h = (now - act.started_at).total_seconds() / 3600
            # Going to sleep or leaving home ends what was going on (an errand goes out with you).
            since = room.get("mode_since")
            # A trip that was said just before leaving ("heading to the gym") is what leaving is for: it goes on.
            if (since and since > act.started_at and (room["mode"] == "sleep" or act.category != "errands")
                    and not (room["mode"] == "out" and is_out_activity(act) and since - act.started_at <= OUT_PLAN_BEFORE)):
                end(act, since, f"Ended when {'sleep' if room['mode'] == 'sleep' else 'away'} mode started.")
                continue
            trip = room.get("back_from_out")
            if trip and is_out_activity(act) and trip[1] > act.started_at and trip[0] - OUT_PLAN_BEFORE <= act.started_at:
                if trip[1] - trip[0] < OUT_CALLED_OFF:
                    end(act, trip[1], "Called off: back home a few minutes after leaving.")
                    act.status = "abandoned"
                    self.db.commit()
                else:
                    end(act, trip[1], "Ended when the user got back home.")
                continue
            if act.pc_seen_at:
                # The PC decides while it reports (sync_pc ends it); once the reporter has gone quiet (the PC
                # asleep or off), it ended when the PC last showed it.
                if reporter_on or now - act.pc_seen_at <= PC_KEEPS_ALIVE:
                    live.append(act)
                    continue
                end(act, act.pc_seen_at, "The PC stopped reporting; it ended when last seen there.")
                continue
            # Out of the camera's room for a while: what was going on in the room (a movie on the TV, work at the
            # desk) ended when the user left. Meals and errands go elsewhere, so they aren't ended this way.
            left = room.get("last_left")
            if (room.get("camera_on") and not room.get("present") and left and left > act.started_at
                    and now - left >= ROOM_AWAY_ENDS and act.category in ROOM_KINDS):
                end(act, left, "Ended when the user left the room (camera).")
                continue
            # Activities that started on a previous calendar day (the user's day, not UTC's) are done.
            if _user_day(act.started_at) < _user_day(now):
                act.status = "done"
                act.completed_at = act.last_updated
                self.db.commit()
                continue
            # Expire based on how long ago it started — last_updated can be bumped
            # by background processing, so always use started_at as ground truth.
            if act.estimated_duration_minutes:
                max_h = act.estimated_duration_minutes / 60 * 2
            else:
                max_h = _CATEGORY_MAX_HOURS.get(act.category, 3)
            if elapsed_h > max_h:
                act.status = "done"
                # Best guess of when it really ended: last seen on the PC, else its usual length, else now.
                act.completed_at = act.pc_seen_at or (
                    act.started_at + timedelta(minutes=act.estimated_duration_minutes)
                    if act.estimated_duration_minutes else now)
                self.db.commit()
                continue
            live.append(act)
        return live[:5]

    def get_recent_activities(self, limit: int = 10) -> list[Activity]:
        return (
            self.db.query(Activity)
            .order_by(Activity.last_updated.desc())
            .limit(limit)
            .all()
        )

    async def process_message(self, message: str, conversation_id: int) -> Optional[Activity]:
        """Detect the activities the user describes ("dinner while watching a movie" is two). Returns the first."""
        try:
            raw = await ollama.complete(
                prompt=f"User said: {message}",
                system=ACTIVITY_EXTRACT_SYSTEM,
                temperature=0.1,
            )
        except Exception:
            return None
        found: list[Activity] = []
        for data in _parse_activities(raw)[:3]:
            try:
                act = await self._save_activity(data, message, conversation_id)
            except Exception:
                self.db.rollback()
                logger.warning("Activity not saved: %r", data, exc_info=True)
                continue
            if act is not None:
                found.append(act)
        return found[0] if found else None

    async def _save_activity(self, data: dict, message: str, conversation_id: int) -> Optional[Activity]:
        if not data.get("title"):
            return None
        if str(data.get("who") or "user").lower() != "user":
            # Someone else's activity ("my roommate is watching the game"): not what the user is doing.
            return None
        try:
            minutes = data.get("estimated_duration_minutes")
            data["estimated_duration_minutes"] = int(minutes) if minutes and 0 < float(minutes) <= 24 * 60 else None
        except (TypeError, ValueError):
            data["estimated_duration_minutes"] = None

        # Check if we already have this activity
        existing = self._find_similar_activity(data["title"])
        if existing:
            await self._update_activity_from_data(existing, data, message)
            return existing

        activity = Activity(
            title=str(data.get("title") or "Activity")[:200],
            description=data.get("description"),
            status=data.get("status", "in_progress"),
            category=data.get("category"),
            estimated_duration_minutes=data.get("estimated_duration_minutes"),
            progress_notes=[{"note": message[:200], "ts": datetime.utcnow().isoformat()}],
            source_conversation_id=conversation_id,
        )
        self.db.add(activity)
        self.db.commit()
        self.db.refresh(activity)
        return activity

    async def check_progress(self, message: str, activity: Activity) -> str:
        """Check if a message updates an existing activity."""
        try:
            context = f"Activity: {activity.title}\nUser message: {message}"
            raw = await ollama.complete(
                prompt=context,
                system=PROGRESS_CHECK_SYSTEM,
                temperature=0.1,
            )
            match = re.search(r"\{.*?\}", raw, re.DOTALL)
            if not match:
                return "none"
            data = json.loads(match.group())
            update_type = data.get("update", "none")
            note = data.get("note", "")

            if update_type in ("done", "paused", "abandoned"):
                activity.status = update_type
                if update_type == "done":
                    activity.completed_at = datetime.utcnow()

            if note and update_type != "none":
                # Build a new list object — a plain JSON column won't detect
                # an in-place mutation reassigned to the same list reference.
                notes = list(activity.progress_notes or [])
                notes.append({"note": note, "ts": datetime.utcnow().isoformat()})
                activity.progress_notes = notes

            activity.last_updated = datetime.utcnow()
            self.db.commit()
            return update_type
        except Exception:
            return "none"

    def sync_spotify_activity(self) -> Optional[Activity]:
        """
        Reconcile the tracked 'listening' activity with actual Spotify
        playback state — unlike process_message/check_progress, this doesn't
        guess from chat text, it reads what's really playing right now and
        opens/updates/closes the activity to match.
        """
        from server.plugins.spotify.client import spotify_service

        if not spotify_service.is_connected:
            return None

        current = spotify_service.get_current()
        existing = (
            self.db.query(Activity)
            .filter(
                Activity.status == "in_progress",
                Activity.description == SPOTIFY_ACTIVITY_MARKER,
            )
            .order_by(Activity.last_updated.desc())
            .first()
        )

        if not current or not current.get("is_playing"):
            if existing:
                existing.status = "done"
                existing.completed_at = datetime.utcnow()
                existing.last_updated = datetime.utcnow()
                notes = list(existing.progress_notes or [])
                notes.append({"note": "Playback stopped.", "ts": datetime.utcnow().isoformat()})
                existing.progress_notes = notes
                self.db.commit()
            return None

        title = f"Listening to {current['title']} by {current['artist']}"

        if existing and existing.title == title:
            existing.last_updated = datetime.utcnow()
            self.db.commit()
            return existing

        if existing:
            existing.status = "done"
            existing.completed_at = datetime.utcnow()
            notes = list(existing.progress_notes or [])
            notes.append({"note": "Song changed.", "ts": datetime.utcnow().isoformat()})
            existing.progress_notes = notes

        duration_ms = current.get("duration_ms") or 0
        activity = Activity(
            title=title,
            description=SPOTIFY_ACTIVITY_MARKER,
            status="in_progress",
            category="entertainment",
            estimated_duration_minutes=round(duration_ms / 60000) if duration_ms else None,
            progress_notes=[{
                "note": f"Started playing {current['title']} by {current['artist']}",
                "ts": datetime.utcnow().isoformat(),
            }],
        )
        self.db.add(activity)
        self.db.commit()
        self.db.refresh(activity)
        return activity

    def sync_pc(self, pc: dict | None, now: datetime | None = None, present: bool | None = None) -> list[Activity]:
        """Event boundaries from the PC, the way you notice a movie is over without a clock.

        Called on every PC report (every few seconds), for each kind the PC can show (pc_signals.classify):
        watching (a video playing on any screen, by Windows' media sessions; else the window in front),
        gaming, a call, working. While a kind shows, the matching activity in progress (one the user mentioned,
        or one the PC opened) is marked seen; shown long enough with nothing said, the PC opens one itself.
        Gone for the kind's grace, it ended when last seen. A paused video gets longer (a snack break).
        Without media sessions a vanished video window only counts as an end when the PC is in active use
        elsewhere. `present` (the camera: False = nobody in the room) keeps the PC from opening a "watching"
        for the user when they aren't there. Activities the PC never showed (a movie on the TV) are left alone.
        Returns the activities ended.
        """
        from server.services.system_controls.pc_signals import classify

        if not pc:
            return []                                    # the reporter is off: the PC can't say anything
        now = now or datetime.utcnow()
        sig = classify(pc)
        in_progress = self.db.query(Activity).filter(Activity.status == "in_progress").all()
        ended: list[Activity] = []
        changed = False
        for name, kind in PC_KINDS.items():
            shown = sig.get(name)
            linked = [a for a in in_progress if pc_kind_of(a) == name]
            label = (shown or {}).get("label") or ""
            playing = bool(shown) and shown.get("playing", True)
            if shown and playing:
                for act in linked:
                    act.pc_seen_at = now
                    changed = True
                pending = _pc_pending.get(name)
                if not pending or pending[0] != label or now - pending[2] > kind.grace:
                    pending = (label, now, now)
                _pc_pending[name] = pending = (pending[0], pending[1], now)
                if (not linked and now - pending[1] >= kind.start_after
                        and not (name == "watching" and present is False)):
                    self.db.add(Activity(
                        title=kind.title.format(label)[:200], description=kind.marker, status="in_progress",
                        category=kind.category, started_at=pending[1], last_updated=now, pc_seen_at=now,
                        progress_notes=[{"note": f"Seen on the PC: {label[:150]}", "ts": pending[1].isoformat()}],
                    ))
                    changed = True
                continue
            if name in _pc_pending and now - _pc_pending[name][2] > kind.grace:
                _pc_pending.pop(name, None)
            if shown:                                    # a paused video: still there, not playing
                grace = kind.paused_grace
            elif name == "watching" and not sig["media_known"] and sig["idle"] > PC_ACTIVE_IDLE_S:
                continue                                 # only the window to go by, and nobody at the PC: can't tell
            else:
                grace = kind.grace
            for act in linked:
                if act.pc_seen_at and now - act.pc_seen_at >= grace:
                    act.status = "done"
                    act.completed_at = act.pc_seen_at
                    act.last_updated = now
                    notes = list(act.progress_notes or [])
                    why = "paused too long" if shown else f"no longer on the PC (now {pc.get('app') or 'another app'})"
                    notes.append({"note": f"Ended: {why}.", "ts": now.isoformat()})
                    act.progress_notes = notes
                    ended.append(act)
                    changed = True
        if changed:
            self.db.commit()
        return ended

    def _find_similar_activity(self, title: str) -> Optional[Activity]:
        title_lower = title.lower()
        actives = self.get_current_activities()
        for act in actives:
            if title_lower in act.title.lower() or act.title.lower() in title_lower:
                return act
        return None

    async def _update_activity_from_data(self, activity: Activity, data: dict, message: str):
        if data.get("status") in ("done", "paused", "abandoned"):
            activity.status = data["status"]
            if data["status"] == "done":
                activity.completed_at = datetime.utcnow()
        notes = list(activity.progress_notes or [])
        notes.append({"note": message[:200], "ts": datetime.utcnow().isoformat()})
        activity.progress_notes = notes
        activity.last_updated = datetime.utcnow()
        self.db.commit()

    def format_for_prompt(self) -> str:
        actives = self.get_current_activities()
        if not actives:
            return "No ongoing activities."
        now = datetime.utcnow()
        lines = []
        for act in actives:
            elapsed_min = (now - act.started_at).total_seconds() / 60
            mentioned_min = (now - act.last_updated).total_seconds() / 60
            if elapsed_min < 60:
                time_str = f"started ~{int(elapsed_min)}m ago"
            else:
                time_str = f"started ~{elapsed_min/60:.1f}h ago"
            if mentioned_min < elapsed_min - 1:
                # last_updated is meaningfully more recent than started_at
                if mentioned_min < 60:
                    time_str += f", last mentioned ~{int(mentioned_min)}m ago"
                else:
                    time_str += f", last mentioned ~{mentioned_min/60:.1f}h ago"

            end_str = ""
            if act.estimated_duration_minutes:
                remaining = act.estimated_duration_minutes - elapsed_min
                if remaining > 0:
                    end_str = f", ~{int(remaining)}m left"
                else:
                    end_str = ", should be done by now"

            lines.append(
                f"- [{act.category or 'general'}] {act.title} ({time_str}{end_str})"
            )
            if act.progress_notes:
                last = act.progress_notes[-1]
                lines.append(f"  Last note: {last['note'][:100]}")
        return "\n".join(lines)
