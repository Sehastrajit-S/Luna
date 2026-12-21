"""What kind of day the user said it is: sick, or off work.

"I'm sick, staying in bed today" or "taking Friday off" changes what Luna should do all day, not just in the
reply: no pushing the gym or work, no chatty check-ins while they're sick, and no reading a quiet PC on a day off
as anything unusual. Told once in chat, kept here (DATA_DIR/day_status.json) and read by the state engine
(the prompt's "User state" section) and the proactive jobs.

  sick   from when it was said until they say they're better, or SICK_LASTS after the last mention
  off    for one calendar day of the user's: today, tomorrow, or the weekday named ("Friday off")
"""
from __future__ import annotations

import json
import logging
import re
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from server.config import DATA_DIR

logger = logging.getLogger(__name__)

PATH = DATA_DIR / "day_status.json"
SICK_LASTS = timedelta(hours=36)
_lock = threading.Lock()

_I = r"(?:i'?m|i\s+am|i\s+feel|i'?m\s+feeling|feeling|i\s+got|i'?ve\s+got|i\s+have|i\s+think\s+i'?m)"
_SICK_RE = re.compile(
    _I + r"\s+(?:\w+\s+){0,3}?(?:sick|ill|unwell|awful|terrible|horrible|like\s+(?:crap|shit|death)|feverish|"
    r"under\s+the\s+weather|nauseous|the\s+flu|a\s+fever|a\s+cold|covid|a\s+migraine|food\s+poisoning|a\s+stomach\s+bug)\b"
    r"|\bsick\s+day\b|\bstaying\s+in\s+bed\b|\bcalled\s+in\s+sick\b|\bthrowing\s+up\b", re.I)
_BETTER_RE = re.compile(r"\b(?:feeling|feel|i'?m|i\s+am)\s+(?:\w+\s+){0,2}?(?:better|fine\s+now|okay\s+now|ok\s+now|"
                        r"back\s+to\s+normal|recovered)\b|\bno\s+longer\s+sick\b", re.I)
_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_WHEN = r"(today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
_OFF_RE = re.compile(
    r"\b(?:tak(?:e|ing)|took|got|have|having|it'?s|is)\s+(?:the\s+day|" + _WHEN + r")\s+off\b"
    r"|\b(?:day|" + _WHEN + r")\s+off\s+(?:work\s+)?(?:" + _WHEN + r")?"
    r"|\b(?:no\s+work|off\s+work|not\s+working|on\s+pto|pto)\s+(?:" + _WHEN + r"|on\s+" + _WHEN + r")\b", re.I)
_HEDGE_RE = re.compile(r"\b(?:should\s+i|might|maybe|thinking\s+(?:of|about)|wish|if\s+i|can\s+i|could\s+i|do\s+i)\b", re.I)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _user_today(now: datetime) -> date:
    from server.services.location.geo import user_tz

    return now.astimezone(user_tz()).date()


def _load(path: Path = PATH) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(data: dict, path: Path = PATH) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    except OSError as e:
        logger.warning("Day status not saved to %s: %s", path, e)


def _off_day(text: str, today: date) -> date | None:
    m = _OFF_RE.search(text)
    if not m:
        return None
    named = next((g.lower() for g in m.groups() if g), "today")
    if named == "today" or named == "the day":
        return today
    if named == "tomorrow":
        return today + timedelta(days=1)
    ahead = (_DAYS.index(named) - today.weekday()) % 7
    return today + timedelta(days=ahead)


def note(text: str, now: datetime | None = None, path: Path = PATH) -> str | None:
    """Read one user message. Returns what changed ("sick", "better", "off") or None."""
    now = now or _now()
    if not text or _HEDGE_RE.search(text):
        return None
    with _lock:
        data = _load(path)
        change = None
        if _BETTER_RE.search(text) and data.get("sick"):
            data.pop("sick", None)
            change = "better"
        elif _SICK_RE.search(text) and not re.search(r"\b(?:my|his|her|their)\s+\w+\s+(?:is|was|has|got)\b", text, re.I):
            sick = data.get("sick") or {"since": now.isoformat()}
            sick["last"] = now.isoformat()
            data["sick"] = sick
            change = "sick"
        off = _off_day(text, _user_today(now))
        if off:
            data["off"] = sorted(set(data.get("off") or []) | {off.isoformat()})[-14:]
            change = change or "off"
        if change:
            _save(data, path)
    return change


def sick(now: datetime | None = None, path: Path = PATH) -> bool:
    now = now or _now()
    s = _load(path).get("sick")
    return bool(s) and now - datetime.fromisoformat(s["last"]) < SICK_LASTS


def off_today(now: datetime | None = None, path: Path = PATH) -> bool:
    now = now or _now()
    return _user_today(now).isoformat() in (_load(path).get("off") or [])


def hold_nudges(now: datetime | None = None) -> bool:
    """Chatty check-ins wait while the user is sick (reminders they set still go off)."""
    return sick(now)


def prompt_note(now: datetime | None = None, path: Path = PATH) -> str:
    """Lines for the prompt's state section, or ""."""
    now = now or _now()
    lines = []
    if sick(now, path):
        lines.append("The user said they're sick. Be gentle and brief; don't push workouts, chores or work; "
                     "suggest rest, fluids or postponing things only if it fits. Don't keep asking how they feel.")
    if off_today(now, path):
        lines.append("The user is off work today. Don't bring up work, standups or work tasks unless they do; "
                     "a quiet PC today is normal.")
    return "\n".join(lines)
