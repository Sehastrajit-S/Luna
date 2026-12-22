"""The moment: everything Luna knows right now, as one short text a decision model can read.

Body (posture, since when, seat, moving), lights, the camera's freshness, who's in view, tracked objects and what
was touched, the room's latest changes, the PC (app, window, idle, call), Spotify, away/sleep mode, the time and
the user's usual bedtime, what the user said lately and what Luna last said or offered.

The Laya service on the PC (experiments/laya_router/serve.py) reads it every few seconds together with the latest
camera frame (kept here in memory only, never written), decides, and posts the decision back. Decisions are only
logged here (shadow mode): DATA_DIR/training/moment-shadow-YYYY-MM.jsonl. The nightly retraining labels each
logged moment from what happened next and refits the model.
"""
from __future__ import annotations

import json
import threading
from collections import deque
from datetime import datetime, timedelta, timezone

from server.config import DATA_DIR

_lock = threading.Lock()
_heard: deque = deque(maxlen=4)       # (at, text) the user said to / near Luna
_said: deque = deque(maxlen=4)        # (at, text, kind) what Luna said: replies and unprompted offers
# Speech the mic picked up that wasn't for Luna (it stayed silent): a TV, people talking, a call. Evidence
# that something is playing or someone is there, kept as times only (the words aren't needed for that).
_overheard: deque = deque(maxlen=200)
_frame: dict = {"at": None, "jpeg": b""}
FRAME_FRESH = timedelta(seconds=10)
STALE_BODY = timedelta(seconds=30)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def heard(text: str) -> None:
    if text and text.strip():
        with _lock:
            _heard.append((_now(), text.strip()[:300]))


def overheard(text: str) -> None:
    if text and text.strip():
        with _lock:
            _overheard.append(_now())


def overheard_recently(within: timedelta = timedelta(minutes=10), now: datetime | None = None) -> tuple[int, datetime | None]:
    """(how many times, most recent) speech not meant for Luna was heard within `within`."""
    now = now or _now()
    with _lock:
        recent = [a for a in _overheard if now - a <= within]
    return len(recent), (recent[-1] if recent else None)


def said(text: str, kind: str = "reply") -> None:
    if text and text.strip():
        with _lock:
            _said.append((_now(), text.strip()[:300], kind))


def set_frame(jpeg: bytes) -> None:
    with _lock:
        _frame["at"], _frame["jpeg"] = _now(), jpeg


def latest_frame() -> tuple[datetime, bytes] | None:
    with _lock:
        if _frame["at"] and _now() - _frame["at"] < FRAME_FRESH and _frame["jpeg"]:
            return _frame["at"], _frame["jpeg"]
    return None


def _ago(at: datetime | str | None, now: datetime) -> str:
    if not at:
        return "?"
    if isinstance(at, str):
        at = datetime.fromisoformat(at)
    s = max(0, int((now - at).total_seconds()))
    return f"{s}s" if s < 90 else f"{s // 60}m" if s < 5400 else f"{s // 3600}h{(s % 3600) // 60:02d}m"


def build() -> dict:
    """{"at", "text", "facts"}: the moment as text plus the raw facts it was written from."""
    from server.services.away import mode as away_mode
    from server.services.training import dataset_recorder
    from server.services.perception import presence, scene_memory
    from server.services.activity.body_state import tracker as body_tracker
    from server.services.perception.faces import facebook
    from server.services.perception.object_tracks import tracker as object_tracker

    now = _now()
    local = now.astimezone()
    body = body_tracker.snapshot()
    pres = presence.status()
    last_sample = datetime.fromisoformat(body["last_sample"]) if body.get("last_sample") else None
    fresh = bool(last_sample) and now - last_sample < STALE_BODY
    faces = facebook.in_view if facebook.in_view_at and now - facebook.in_view_at < timedelta(seconds=5) else []
    objects = object_tracker.current() or []
    scene = scene_memory.snapshot(events=4)
    pc = dataset_recorder.pc_state() or {}
    away = away_mode.status()
    moves = [e for e in body.get("history") or [] if e.get("kind") == "state"][-3:]
    touched = [e for e in body.get("history") or [] if e.get("kind") == "touch"][-2:]
    media = None
    try:
        from server.plugins.spotify.client import spotify_service

        if spotify_service.is_connected:
            t = spotify_service.get_current()
            media = {"name": t.get("name"), "artist": t.get("artist"), "playing": t.get("is_playing")} if t else None
    except Exception:          # noqa: BLE001
        media = None
    with _lock:
        heard_ = [(a, t) for a, t in _heard if now - a < timedelta(minutes=10)]
        said_ = [(a, t, k) for a, t, k in _said if now - a < timedelta(minutes=10)]

    lines = [f"Time: {local:%a %I:%M %p}."]
    if fresh:
        lines.append(f"You: {body['state']} for {_ago(body.get('since'), now)}"
                     + (f", on the {body['seat']}" if body.get("seat") else "") + ".")
    else:
        lines.append(f"You: camera can't see you (no body update for {_ago(last_sample, now)}); "
                     f"last seen {body['state']}.")
    lines.append("Lights: " + ("dark." if body.get("dark") else "on."))
    if moves:
        lines.append("Recent moves: " + "; ".join(f"{e.get('from')}→{e.get('to')} {_ago(e.get('at'), now)} ago"
                                                 for e in moves) + ".")
    if touched:
        lines.append("Touched: " + ", ".join(f"{e.get('label')} {_ago(e.get('at'), now)} ago" for e in touched) + ".")
    names = [f.get("name") or "unknown person" for f in faces] if isinstance(faces, list) else []
    if names:
        lines.append("In view: " + ", ".join(names) + ".")
    if objects:
        lines.append("Objects: " + ", ".join(sorted({o.get("label", "") for o in objects if o.get("label")})[:10]) + ".")
    if scene.get("events"):
        lines.append("Room changes: " + "; ".join(f"{e.get('label') or ''} {e.get('kind')} {_ago(e.get('at'), now)} ago".strip()
                                                  for e in scene["events"][:3]) + ".")
    if pc:
        lines.append(f"PC: {pc.get('app') or '?'} \"{(pc.get('title') or '')[:60]}\", idle {pc.get('idle_seconds', '?')}s"
                     + (", on a call" if pc.get("call") else "")
                     + (f", used remotely through {pc['remote']} (not necessarily at the desk)" if pc.get("remote") else "")
                     + ".")
    if media:
        lines.append(f"Music: {media['name']} by {media['artist']} ({'playing' if media['playing'] else 'paused'}).")
    lines.append("Mode: " + (f"{away['mode']} since {_ago(away.get('since'), now)} ago" if away.get("mode") else "normal")
                 + (f"; present since {_ago(pres.get('since'), now)} ago" if pres.get("present") else "; not present") + ".")
    for a, t in heard_:
        lines.append(f"You said {_ago(a, now)} ago: \"{t}\".")
    for a, t, k in said_:
        lines.append(f"Luna {'asked' if k == 'offer' else 'said'} {_ago(a, now)} ago: \"{t[:120]}\".")
    facts = {"body": {k: body.get(k) for k in ("state", "since", "seat", "dark")}, "body_fresh": fresh,
             "faces": names, "objects": [o.get("label") for o in objects][:10], "pc": pc, "media": media,
             "mode": away.get("mode"), "present": pres.get("present")}
    return {"at": now.isoformat(), "text": " ".join(lines), "facts": facts}


def log_decision(moment: dict, vision: dict | None, decision: dict) -> None:
    line = {"at": _now().isoformat(), "moment_at": moment.get("at"), "text": moment.get("text", "")[:3000],
            "facts": moment.get("facts"), "vision": vision, "decision": decision}
    path = DATA_DIR / "training" / f"moment-shadow-{datetime.now():%Y-%m}.jsonl"
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
