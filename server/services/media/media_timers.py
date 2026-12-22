"""Sleep timers for music, with a condition on whether the user is actually asleep.

  "turn it off in an hour if I'm sleeping"           → in 1 h: pause, but only if the camera sees them asleep
  "if I fall asleep, stop the music after an hour"   → 1 h after the camera sees them fall asleep: pause
  "stop the music in 30 minutes" / "sleep timer 45"  → plain timer: pause in 30 / 45 min
  "cancel the sleep timer"                           → cancel

"Asleep" comes from the Visual intelligence body tracker (lying still → sleeping). If the camera isn't
running when a conditional timer is due, Luna can't know, so the music is left alone (and the timer
says why). Timers live in memory and are checked every TICK seconds by a small background task.
"""
from __future__ import annotations

import asyncio
import itertools
import logging
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("luna.media_timers")

TICK = 30
EXPIRE = timedelta(hours=12)          # an "after I fall asleep" timer that never fires is dropped
WATCHING_WITHIN = timedelta(minutes=2)
_ids = itertools.count(1)

_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10, "fifteen": 15,
          "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45, "sixty": 60, "ninety": 90}
_MEDIA = r"(?:it|that|this|the music|music|spotify|the song|the noise|the white noise|the sound|playback|everything)"
_STOP = r"(?:turn|switch|shut|stop|pause|kill)"
_ASLEEP = r"i(?:'m| am)? (?:asleep|sleeping)|i fall asleep|i'm out|i am out|i doze off|i drift off|i sleep"


def parse_duration(text: str) -> timedelta | None:
    """'an hour', 'half an hour', '90 minutes', '1.5 hours', 'an hour and a half', '45 min', '2 hrs'."""
    t = text.lower().strip()
    if re.search(r"\bhalf an hour\b", t):
        return timedelta(minutes=30)
    m = re.search(r"\b(an?|one|\d+(?:\.\d+)?) hours? and a half\b", t)
    if m:
        n = _WORDS.get(m.group(1)) or float(m.group(1))
        return timedelta(minutes=n * 60 + 30)
    m = re.search(r"\b(\d+(?:\.\d+)?|an?|one|two|three|four|five|ten|fifteen|twenty|thirty|forty|forty-five|sixty|ninety)\s*"
                  r"(hours?|hrs?|h|minutes?|mins?|m)\b", t)
    if not m:
        return None
    n = _WORDS.get(m.group(1)) or float(m.group(1))
    return timedelta(hours=n) if m.group(2).startswith("h") else timedelta(minutes=n)


def parse_command(message: str) -> dict | None:
    """A timer request → {"action": "add", "mode", "delay", "require_sleep"} or {"action": "cancel"}; else None."""
    text = " ".join(message.lower().strip().split()).strip(" .!?")
    text = re.sub(r"^(?:hey luna|luna)[, ]+", "", text)
    text = re.sub(r"\b(?:make sure (?:you |to )?|please |can you |could you )", "", text)
    if re.search(r"\b(cancel|stop|clear|remove)\b.*\bsleep timers?\b|\bcancel\b.*\btimers?\b.*\b(music|spotify)\b", text):
        return {"action": "cancel"}

    # "if I fall asleep, turn it off after an hour" / "once I'm asleep stop the music in 30 minutes"
    m = re.search(rf"\b(?:if|when|once|after) (?:{_ASLEEP})\b[, ]*(?:then )?{_STOP} (?:off )?{_MEDIA}?(?: off)? (?:after|in) (.+)$", text)
    if m and parse_duration(m.group(1)):
        return {"action": "add", "mode": "after_sleep", "delay": parse_duration(m.group(1)), "require_sleep": True}

    # "turn it off in an hour if I'm sleeping"  (condition) / "stop the music in 30 minutes" (plain)
    m = re.search(rf"\b{_STOP} (?:off )?{_MEDIA}(?: off)? in (.+?)(?: (?:if|when|in case) ({_ASLEEP}))?$", text)
    if m and parse_duration(m.group(1)):
        return {"action": "add", "mode": "at", "delay": parse_duration(m.group(1)), "require_sleep": bool(m.group(2))}

    m = re.search(r"\bsleep timer(?: (?:for|of))? (.+)$", text)
    if m and parse_duration(m.group(1)):
        return {"action": "add", "mode": "at", "delay": parse_duration(m.group(1)), "require_sleep": False}
    return None


@dataclass
class MediaTimer:
    mode: str                     # "at" | "after_sleep"
    delay: timedelta
    require_sleep: bool
    created: datetime
    id: int = field(default_factory=lambda: next(_ids))
    due: datetime | None = None

    def __post_init__(self) -> None:
        if self.mode == "at":
            self.due = self.created + self.delay

    def describe(self) -> str:
        span = _span(self.delay)
        if self.mode == "after_sleep":
            return f"{span} after you fall asleep, I'll stop the music."
        condition = "if you're asleep, " if self.require_sleep else ""
        return f"In {span}, {condition}I'll stop the music."


def _span(d: timedelta) -> str:
    minutes = round(d.total_seconds() / 60)
    if minutes % 60 == 0:
        h = minutes // 60
        return "an hour" if h == 1 else f"{h} hours"
    if minutes == 30:
        return "half an hour"
    if minutes > 60:
        return f"{minutes // 60} hour{'s' if minutes >= 120 else ''} {minutes % 60} minutes"
    return f"{minutes} minutes"


class Timers:
    def __init__(self) -> None:
        self.timers: list[MediaTimer] = []
        self.log: list[dict] = []           # what happened, newest last (for the Stats page and the next chat)
        self._lock = threading.Lock()

    def add(self, mode: str, delay: timedelta, require_sleep: bool, now: datetime | None = None) -> MediaTimer:
        timer = MediaTimer(mode, delay, require_sleep, now or datetime.now(timezone.utc))
        with self._lock:
            self.timers.append(timer)
        return timer

    def cancel_all(self) -> int:
        with self._lock:
            n = len(self.timers)
            self.timers = []
        return n

    def tick(self, now: datetime, body_state: str, sleep_since: datetime | None, watching: bool) -> list[dict]:
        """Timers that are due now → [{"timer", "action": "pause" | "skip", "reason"}]; finished ones are removed."""
        out, keep = [], []
        asleep = watching and body_state == "sleeping"
        with self._lock:
            for t in self.timers:
                if now - t.created > EXPIRE:
                    out.append({"timer": t, "action": "skip", "reason": "expired"})
                    continue
                if t.mode == "after_sleep":
                    if asleep and sleep_since and now >= sleep_since + t.delay:
                        out.append({"timer": t, "action": "pause", "reason": "asleep"})
                    else:
                        keep.append(t)        # not asleep yet (or not long enough): keep waiting
                    continue
                if now < t.due:
                    keep.append(t)
                elif not t.require_sleep:
                    out.append({"timer": t, "action": "pause", "reason": "timer"})
                elif not watching:
                    out.append({"timer": t, "action": "skip", "reason": "not_watching"})
                elif asleep:
                    out.append({"timer": t, "action": "pause", "reason": "asleep"})
                else:
                    out.append({"timer": t, "action": "skip", "reason": "awake"})
            self.timers = keep
            for item in out:
                self.log.append({"at": now.isoformat(), "action": item["action"], "reason": item["reason"],
                                 "timer": item["timer"].describe()})
            self.log = self.log[-30:]
        return out

    def public(self, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        with self._lock:
            return {
                "active": [{"id": t.id, "says": t.describe(), "mode": t.mode, "require_sleep": t.require_sleep,
                            "due": t.due.isoformat() if t.due else None,
                            "minutes_left": round((t.due - now).total_seconds() / 60) if t.due else None}
                           for t in self.timers],
                "log": list(reversed(self.log)),
            }


timers = Timers()
_task: asyncio.Task | None = None


def _body() -> tuple[str, datetime | None, bool]:
    from server.services.activity.body_state import tracker

    return tracker.sleep_status()


def _pause(reason: str) -> bool:
    from server.services.access.audit_log import record_audit
    from server.plugins.spotify.client import spotify_service

    ok = False
    try:
        ok = bool(spotify_service.pause())
    finally:
        record_audit("spotify.sleep_timer_pause", tool="spotify", args={"reason": reason},
                     result="paused" if ok else "failed", risk="low", status="ok" if ok else "error")
    return ok


async def _run() -> None:
    while timers.timers:
        await asyncio.sleep(TICK)
        try:
            state, since, watching = await asyncio.to_thread(_body)
            for item in timers.tick(datetime.now(timezone.utc), state, since, watching):
                if item["action"] == "pause":
                    await asyncio.to_thread(_pause, item["reason"])
                else:
                    logger.info("Sleep timer skipped (%s): %s", item["reason"], item["timer"].describe())
        except Exception as e:
            logger.warning("Sleep timer check failed: %s", e)


def ensure_running() -> None:
    """Start the checker if it isn't running (it stops by itself when no timers are left)."""
    global _task
    if _task is None or _task.done():
        _task = asyncio.get_running_loop().create_task(_run())
