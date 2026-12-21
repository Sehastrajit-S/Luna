"""Your day, in time slots: what you were doing in each half hour, from everything Luna tracks.

Sources, strongest first (each minute of the day gets the first one that has something to say):
  trips        bath / shower / bathroom (presence.json, server/services/away/plans.py)
  sleep        asleep, in bed (body_timeline.json, camera)
  calls        on a call (the PC reporter)
  posture      lying down (camera)
  PC           the app in front while you're at the PC and not idle (the PC reporter; history kept here)
  posture      sitting, up and about, in the room, away (camera)
Music (Spotify, from the activity log) and anything else Luna logged as an activity are listed per slot on top.

Times are stored in UTC; the day and its slots are cut in the user's timezone (the page sends its own).
"""
from __future__ import annotations

import json
import logging
import re
import threading
from collections import Counter
from datetime import date as Date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from server.config import DATA_DIR

logger = logging.getLogger(__name__)

PC_PATH = DATA_DIR / "pc_history.json"
PC_DAYS = 14
PC_IDLE = 300                 # seconds without input: not "using" the PC
PC_GAP = timedelta(seconds=30)   # reports further apart than this: the reporter stopped in between
PC_SAVE_EVERY = timedelta(seconds=60)
SLOT = timedelta(minutes=30)
MIN_SHOWN = 2                 # minutes: shorter things in a slot are left out
CELL = 10                     # seconds per cell of the day's grid (a few-second flicker stays a few seconds)
PER_MIN = 60 // CELL

_lock = threading.Lock()
_pc_open: dict | None = None
_pc_saved: datetime | None = None

TRIP_LABEL = {"bath": "Bath", "shower": "Shower", "bathroom": "Bathroom", "teeth": "Brushing teeth"}
BODY_LABEL = {"sleeping": "Asleep", "in_bed": "In bed", "lying": "Lying down", "sitting": "Sitting",
              "standing": "Up and about", "present": "In the room", "away": "Out of the room"}


def _utc(iso: str | datetime) -> datetime:
    dt = iso if isinstance(iso, datetime) else datetime.fromisoformat(iso)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ── PC app history ───────────────────────────────────────────────────────────

def _pc_load(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _pc_write(segments: list[dict], path: Path) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(segments), encoding="utf-8")
    tmp.replace(path)


def _pc_flush(path: Path, now: datetime) -> None:
    global _pc_saved
    if not _pc_open:
        return
    segments = _pc_load(path)
    cutoff = (now - timedelta(days=PC_DAYS)).isoformat()
    segments = [s for s in segments if s["end"] >= cutoff]
    if segments and segments[-1]["start"] == _pc_open["start"]:
        segments[-1] = dict(_pc_open)
    else:
        segments.append(dict(_pc_open))
    _pc_saved = now                      # a failed save is retried at the usual pace, not on every report
    try:
        _pc_write(segments, path)
    except OSError as e:
        # The day log is a nice-to-have: a full or damaged disk must not fail the PC report that feeds the
        # activity boundaries. The open segment stays in memory and is written once saving works again.
        logger.warning("PC history not saved to %s: %s", path, e)


def pc_seen(state: dict, at: datetime | None = None, path: Path = PC_PATH) -> None:
    """One report from the PC: extend the current segment (same app, call and idle) or start a new one."""
    global _pc_open
    at = at or datetime.now(timezone.utc)
    what = {"app": str(state.get("app") or "")[:80], "call": bool(state.get("call")),
            "idle": int(state.get("idle_seconds") or 0) >= PC_IDLE, "other": bool(state.get("other"))}
    with _lock:
        cur = _pc_open
        same = cur and all(cur.get(k, False) == what[k] for k in what) and at - _utc(cur["end"]) <= PC_GAP
        if same:
            cur["end"] = at.isoformat()
            if not _pc_saved or at - _pc_saved >= PC_SAVE_EVERY:
                _pc_flush(path, at)
            return
        if cur:
            if at - _utc(cur["end"]) <= PC_GAP:
                cur["end"] = at.isoformat()      # the old one lasted until this report
            _pc_flush(path, at)
        _pc_open = {**what, "start": at.isoformat(), "end": at.isoformat()}
        _pc_flush(path, at)


def pc_segments(path: Path = PC_PATH) -> list[dict]:
    with _lock:
        segments = _pc_load(path)
        if _pc_open and not (segments and segments[-1]["start"] == _pc_open["start"]):
            segments.append(dict(_pc_open))
        elif _pc_open:
            segments[-1] = dict(_pc_open)
    return segments


# ── The day ──────────────────────────────────────────────────────────────────

def _cells(start: datetime, end: datetime, day0: datetime, n: int):
    """Indices of the day's cells whose middle falls inside [start, end)."""
    a = max(0, round((start - day0).total_seconds() / CELL))
    b = min(n, round((end - day0).total_seconds() / CELL))
    return range(a, b)


def _paint(grid: list, start, end, label: str, day0: datetime, n: int, rank: int) -> None:
    for i in _cells(_utc(start), _utc(end), day0, n):
        if grid[i] is None or grid[i][1] > rank:
            grid[i] = (label, rank)


def build(day: Date, tz: str, now: datetime, body: list[dict], trips: list[dict], pc: list[dict],
          activities: list[dict], slot: timedelta = SLOT) -> dict:
    """The day's slots. Inputs are plain data so this is tested without the stores:
      body:       [{state, start, end}] (camera states)
      trips:      [{activity, left, back}] (back may be None: still away)
      pc:         [{app, call, idle, start, end}]
      activities: [{title, start, end, music: bool}] (Luna's activity log)
    """
    zone = ZoneInfo(tz)
    day0 = datetime.combine(day, time(0), zone).astimezone(timezone.utc)
    day_end = min(day0 + timedelta(days=1), now)
    n = max(0, int((day_end - day0).total_seconds() // CELL))
    grid: list = [None] * n

    for t in trips:
        if t.get("left"):
            _paint(grid, t["left"], t.get("back") or now, TRIP_LABEL.get(t.get("activity"), "Away"), day0, n, 0)
    # Typing or clicking at the PC means you're at the desk, whatever the camera guessed (it can't see the
    # desk and the bed at once, and "vanished near the bed" is only a guess).
    for p in pc:
        if p.get("app") and not p.get("idle"):
            _paint(grid, p["start"], p["end"], "On a call" if p.get("call") else f"On the PC: {p['app']}", day0, n, 1)
    for b in body:
        if b["state"] in ("sleeping", "in_bed"):
            _paint(grid, b["start"], b["end"], BODY_LABEL[b["state"]], day0, n, 1)
    for p in pc:
        if p.get("call"):
            _paint(grid, p["start"], p["end"], "On a call", day0, n, 2)
    for b in body:
        if b["state"] == "lying":
            _paint(grid, b["start"], b["end"], BODY_LABEL["lying"], day0, n, 3)
    for p in pc:
        if p.get("app") and not p.get("idle") and not p.get("call"):
            _paint(grid, p["start"], p["end"], f"On the PC: {p['app']}", day0, n, 4)
    for b in body:
        if b["state"] in ("sitting", "standing", "present", "away"):
            _paint(grid, b["start"], b["end"], BODY_LABEL[b["state"]], day0, n, 5)

    slots = []
    step = int(slot.total_seconds() // CELL)
    for a in range(0, n, step):
        cells = [c[0] for c in grid[a:a + step] if c]
        counts = Counter(cells)
        doing = [{"what": what, "minutes": round(k / PER_MIN)} for what, k in counts.most_common()
                 if k >= MIN_SHOWN * PER_MIN]
        s0, s1 = day0 + timedelta(seconds=a * CELL), min(day0 + timedelta(seconds=(a + step) * CELL), day_end)
        music, other = [], []
        for act in activities:
            start = _utc(act["start"])
            if act.get("music"):
                if start < s1 and _utc(act.get("end") or now) > s0:
                    music.append(act["title"])
            elif s0 <= start < s1:          # other activities: where they started (their end is often a guess)
                other.append(act["title"])
        slots.append({"start": s0.isoformat(), "end": s1.isoformat(), "doing": doing,
                      "tracked_minutes": round(len(cells) / PER_MIN),
                      "music": list(dict.fromkeys(music))[:3], "activities": list(dict.fromkeys(other))[:3]})

    # Runs of slots doing the same one thing (or nothing tracked) read better as one row.
    merged: list[dict] = []
    for s in slots:
        prev = merged[-1] if merged else None
        one = [d["what"] for d in s["doing"]][:1] if len(s["doing"]) <= 1 else None
        prev_one = [d["what"] for d in prev["doing"]][:1] if prev and len(prev["doing"]) <= 1 else None
        if prev and one is not None and one == prev_one and not (s["music"] or s["activities"] or
                                                                prev["music"] or prev["activities"]):
            prev["end"] = s["end"]
            for d, e in zip(prev["doing"], s["doing"]):
                d["minutes"] += e["minutes"]
            prev["tracked_minutes"] += s["tracked_minutes"]
            continue
        merged.append(s)

    totals = Counter(c[0] for c in grid if c)
    return {"date": day.isoformat(), "tz": tz, "slots": merged,
            "totals": [{"what": w, "minutes": round(k / PER_MIN)} for w, k in totals.most_common() if k >= PER_MIN],
            "tracked_minutes": round(sum(totals.values()) / PER_MIN)}


def _activities(day0: datetime, day1: datetime) -> list[dict]:
    try:
        from server.models.database import SessionLocal
        from server.services.activity.activity_tracker import SPOTIFY_ACTIVITY_MARKER, Activity

        db = SessionLocal()
        try:
            lo, hi = day0.replace(tzinfo=None), day1.replace(tzinfo=None)
            rows = (db.query(Activity).filter(Activity.started_at < hi)
                    .filter((Activity.completed_at == None) | (Activity.completed_at > lo))  # noqa: E711
                    .order_by(Activity.started_at).limit(500).all())
            out = []
            for r in rows:
                music = r.description == SPOTIFY_ACTIVITY_MARKER
                title = r.title.removeprefix("Listening to ") if music else r.title
                end = r.completed_at or (r.last_updated if r.status != "in_progress" else None)
                out.append({"title": title, "start": _utc(r.started_at),
                            "end": _utc(end) if end else None, "music": music})
            return out
        finally:
            db.close()
    except Exception:
        return []


def today(tz: str = "UTC", day: Date | None = None, now: datetime | None = None) -> dict:
    """The day (default: today in `tz`) from the live stores."""
    from server.services.perception import presence
    from server.services.activity.body_state import tracker as body_tracker

    now = now or datetime.now(timezone.utc)
    zone = ZoneInfo(tz)
    day = day or now.astimezone(zone).date()
    day0 = datetime.combine(day, time(0), zone).astimezone(timezone.utc)
    day1 = day0 + timedelta(days=1)

    body = [b for b in body_tracker._load() if b["end"] >= day0.isoformat()]
    snap = body_tracker.snapshot()
    if snap.get("since") and snap.get("last_sample"):
        body.append({"state": snap["state"], "start": snap["since"], "end": snap["last_sample"]})
    p = presence.status(now=now)
    trips = [{"activity": t.get("activity"), "left": t.get("left"), "back": t.get("back")} for t in p.get("trips") or []]
    if p.get("plan") and p["plan"].get("left"):
        trips.append({"activity": p["plan"]["activity"], "left": p["plan"]["left"], "back": None})
    pc = [s for s in pc_segments() if s["end"] >= day0.isoformat() and not s.get("other")]   # not someone else's
    return build(day, tz, now, body, trips, pc, _activities(day0, min(day1, now)))


# ── "What did I do today?" ───────────────────────────────────────────────────
# Answered from the day's real record. Asked to the chat model, it invented a dentist appointment.

_DAY_RE = re.compile(
    r"^(?:(?:hey|ok|okay)\s+)?(?:luna[,\s]+)?(?:so\s+)?(?:what\s+(?:did|have)\s+i\s+(?:do|done|been\s+doing|been\s+up\s+to)|"
    r"how\s+(?:did|has)\s+(?:i\s+spend|my\s+day\s+(?:go|gone|been))|how\s+was\s+my\s+day|summari[sz]e\s+my\s+day|my\s+day\s+so\s+far)"
    r"(?:\s+(?:all\s+)?(?:today|so\s+far(?:\s+today)?|this\s+(?:morning|afternoon|evening)))?\s*\??$", re.I)


def _hm(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    return f"{h}h {m}m" if h and m else f"{h}h" if h else f"{m}m"


def describe(day: dict) -> str:
    """One short spoken summary of build()/today()."""
    totals = day.get("totals") or []
    if not totals:
        return "I haven't tracked anything today yet — the camera and the PC reporter haven't seen you."
    pc_minutes, apps, other = 0, Counter(), []
    for t in totals:
        if t["what"].startswith("On the PC: "):
            pc_minutes += t["minutes"]
            apps[t["what"][len("On the PC: "):].removesuffix(".exe")] += t["minutes"]
        else:
            other.append((t["minutes"], t["what"]))
    if pc_minutes:
        top = ", ".join(a for a, _ in apps.most_common(2))
        other.append((pc_minutes, f"On the PC ({top})" if top else "On the PC"))
    other.sort(reverse=True)
    parts = [f"{what[0].lower() + what[1:]} {_hm(m)}" for m, what in other[:5] if m >= 5]
    if not parts:
        return "Not much tracked yet today."
    joined = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    text = "So far today: " + joined + "."
    acts = []
    for slot in day.get("slots") or []:
        acts.extend(slot.get("activities") or [])
    acts = [a for a in dict.fromkeys(acts) if a][:3]
    if acts:
        text += " Also: " + "; ".join(acts) + "."
    return text


def fast_answer(message: str, tz: str | None = None) -> str | None:
    text = " ".join(str(message or "").split())
    if not text or len(text) > 80 or not _DAY_RE.match(text):
        return None
    from server.config import settings

    return describe(today(tz or settings.weather_timezone or "UTC"))
