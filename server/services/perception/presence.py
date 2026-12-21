"""Presence log for the Visual intelligence app: when the user was in front of the camera.

The camera page reports "arrive" and "leave" as the person detector sees the
user come and go. The log answers "how long was I here?" and lets Luna notice
things like "you said you were heading out, but you're still here".

Stored as a small JSON file in the data directory; only the most recent
sessions are kept.

Trips inside the home ("I'm going to take a bath", server/services/away/plans.py)
are a "plan" here until the camera sees the user leave, and a "trip" once they're
back: what for, when they said it, left, came back, and how long it took.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from server.config import DATA_DIR

MAX_SESSIONS = 200
MAX_TRIPS = 200
PLAN_EXPIRES = timedelta(minutes=15)    # said they were going, never left view: dropped
_PATH = DATA_DIR / "presence.json"
_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("sessions"), list):
            return data
    except (OSError, ValueError):
        pass
    return {"sessions": []}


def _save(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(path)


def _live_plan(data: dict, now: datetime) -> dict | None:
    plan = data.get("plan")
    if not plan:
        return None
    if not plan.get("left") and now - datetime.fromisoformat(plan["said"]) > PLAN_EXPIRES:
        data["plan"] = None
        return None
    return plan


def get_plan(path: Path = _PATH, now: datetime | None = None) -> dict | None:
    """The trip the user said they're about to take (or are on), if any."""
    with _lock:
        return _live_plan(_load(path), now or _now())


def set_plan(plan: dict | None, path: Path = _PATH) -> None:
    with _lock:
        data = _load(path)
        data["plan"] = plan
        _save(path, data)


def update_plan(path: Path = _PATH, **fields) -> None:
    with _lock:
        data = _load(path)
        if data.get("plan"):
            data["plan"].update(fields)
            _save(path, data)


def update_last_trip(path: Path = _PATH, **fields) -> None:
    with _lock:
        data = _load(path)
        if data.get("trips"):
            data["trips"][-1].update(fields)
            _save(path, data)


def _start_trip(data: dict, plan: dict | None, at: datetime) -> bool:
    if plan and not plan.get("left"):
        plan["left"] = at.isoformat()
        return True
    return False


def _end_trip(data: dict, plan: dict | None, at: datetime) -> bool:
    if not (plan and plan.get("left")):
        return False
    left = datetime.fromisoformat(plan["left"])
    trip = {**plan, "back": at.isoformat(), "seconds": round((at - left).total_seconds())}
    trip.pop("offer_until", None)
    data["trips"] = (data.get("trips") or [])[-(MAX_TRIPS - 1):] + [trip]
    data["plan"] = None
    return True


def trip_left(at: datetime | None = None, path: Path = _PATH) -> bool:
    """Out of view (the body tracker): a planned trip starts now, if it hasn't."""
    at = at or _now()
    with _lock:
        data = _load(path)
        if _start_trip(data, _live_plan(data, at), at):
            _save(path, data)
            return True
    return False


def trip_back(at: datetime | None = None, path: Path = _PATH) -> dict | None:
    """Back in view (the body tracker): the trip ends. Returns the status when one did."""
    at = at or _now()
    with _lock:
        data = _load(path)
        if not _end_trip(data, _live_plan(data, at), at):
            return None
        _save(path, data)
    return status(path=path, now=at)


def record(event: str, at: datetime | None = None, path: Path = _PATH) -> dict:
    """Record 'arrive' or 'leave'. Repeats are ignored (arrive while present, leave while away).
    Leaving with a plan starts the trip; arriving back from one logs it."""
    if event not in ("arrive", "leave"):
        raise ValueError("event must be 'arrive' or 'leave'")
    at = at or _now()
    with _lock:
        data = _load(path)
        sessions = data["sessions"]
        open_session = sessions[-1] if sessions and not sessions[-1].get("end") else None
        plan = _live_plan(data, at)
        if event == "arrive" and open_session is None:
            sessions.append({"start": at.isoformat(), "end": None})
            _end_trip(data, plan, at)
        elif event == "leave" and open_session is not None:
            open_session["end"] = at.isoformat()
            if _start_trip(data, plan, at):
                open_session["away_for"] = plan["activity"]
        data["sessions"] = sessions[-MAX_SESSIONS:]
        _save(path, data)
    return status(path=path, now=at)


def status(path: Path = _PATH, now: datetime | None = None) -> dict:
    """Current presence plus today's sessions, with durations in seconds."""
    now = now or _now()
    with _lock:
        data = _load(path)
    sessions = data["sessions"]
    plan = _live_plan(data, now)
    trips = data.get("trips") or []
    out = []
    for s in sessions:
        start = datetime.fromisoformat(s["start"])
        end = datetime.fromisoformat(s["end"]) if s.get("end") else None
        out.append({"start": s["start"], "end": s.get("end"), "away_for": s.get("away_for"),
                    "seconds": round(((end or now) - start).total_seconds())})
    present = bool(out) and out[-1]["end"] is None
    last_left = next((s["end"] for s in reversed(out) if s["end"]), None)
    away_seconds = None
    if not present and last_left:
        away_seconds = round((now - datetime.fromisoformat(last_left)).total_seconds())
    return {
        "present": present,
        "since": out[-1]["start"] if present else None,
        "here_seconds": out[-1]["seconds"] if present else 0,
        "last_left": last_left,
        "away_seconds": away_seconds,
        "recent": out[-10:],
        "plan": plan,
        "last_trip": trips[-1] if trips else None,
        "trips": trips[-20:],
    }
