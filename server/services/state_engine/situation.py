"""Right now, from all of Luna's senses at once: one picture instead of each signal on its own.

The brain doesn't decide "watching a movie" from the eyes alone: it puts sight, sound and where you are
together. This does the same for the chat prompt:

  where    away mode (asleep / out), the camera (in the room, posture), the PC (input seconds ago), the phone
  PC       pc_signals: watching (a video playing on any screen), gaming, a call, working, or idle
  playing  video and music sessions on the PC, Spotify
  sound    speech the mic heard that wasn't for Luna (a TV, people, a call)

Each line says where it comes from, so the model can weigh a fresh camera against a stale guess. Nothing
here is stored; activities keep their own boundaries (activity_tracker.sync_pc and the room rules).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


def _ago(at: datetime | None, now: datetime) -> str:
    if not at:
        return "?"
    s = max(0, int((now - at).total_seconds()))
    return f"{s}s" if s < 90 else f"{s // 60} min" if s < 5400 else f"{s / 3600:.1f} h"


def build(now: datetime | None = None) -> dict:
    """{"lines": [...], "where": str, "pc": dict}. Every part is optional: a sense that's off is left out."""
    now = now or datetime.now(timezone.utc)
    lines: list[str] = []
    where = "unknown"

    try:
        from server.services.away import mode as away_mode

        status = away_mode.status()
        if status.get("mode"):
            since = datetime.fromisoformat(status["since"]) if status.get("since") else None
            where = "asleep" if status["mode"] == "sleep" else "out"
            lines.append(f"Mode: {'sleep' if where == 'asleep' else 'out of the house'} since {_ago(since, now)} ago "
                         "(away mode).")
    except Exception:
        pass

    try:
        from server.services.perception import presence
        from server.services.activity.body_state import tracker as body_tracker

        body = body_tracker.snapshot()
        last = datetime.fromisoformat(body["last_sample"]) if body.get("last_sample") else None
        if last and now - last < timedelta(seconds=30):
            pres = presence.status(now=now)
            if pres.get("present"):
                if where == "unknown":
                    where = "in the room"
                lines.append(f"Camera: in the room, {body.get('state') or 'there'}"
                             + (f" on the {body['seat']}" if body.get("seat") else "")
                             + f" (for {_ago(datetime.fromisoformat(body['since']), now) if body.get('since') else '?'}).")
            else:
                left = datetime.fromisoformat(pres["last_left"]) if pres.get("last_left") else None
                lines.append(f"Camera: not in the room" + (f" (left {_ago(left, now)} ago)." if left else "."))
        else:
            lines.append("Camera: off or not seeing the room.")
    except Exception:
        pass

    pc_info: dict = {}
    try:
        from server.services.training import dataset_recorder
        from server.services.system_controls.pc_signals import MUSIC_APPS, classify

        pc = dataset_recorder.pc_state()
        if pc:
            sig = classify(pc)
            pc_info = sig
            idle = sig["idle"]
            if where == "unknown" and idle < 120:
                where = "at the PC"
            doing = []
            if sig["watching"]:
                w = sig["watching"]
                doing.append(f"video {'playing' if w['playing'] else 'paused'}: {w['label']}"
                             + (f" ({w['source']})" if w.get("source") and w["source"] != "window" else ""))
            if sig["gaming"]:
                doing.append(f"playing {sig['gaming']['label']}")
            if sig["call"]:
                doing.append(f"on a call ({sig['call']['label']})")
            if sig["working"]:
                doing.append(f"working in {sig['working']['label']}")
            music = [m for m in pc.get("media") or [] if m.get("status") == "playing"
                     and MUSIC_APPS.search(m.get("app") or "")]
            for m in music[:1]:
                if m.get("title"):
                    doing.append(f"also playing: {m['title']}" + (f" by {m['artist']}" if m.get("artist") else ""))
            lines.append(f"PC: {', '.join(doing) or 'nothing notable'}; last input {_ago(now - timedelta(seconds=idle), now)} "
                         f"ago (front: {pc.get('app') or '?'}).")
        else:
            lines.append("PC: not reporting (off, asleep, or the reporter isn't running).")
    except Exception:
        pass

    try:
        from server.plugins.spotify.client import spotify_service

        if spotify_service.is_connected:
            t = spotify_service.get_current()
            if t and t.get("is_playing"):
                lines.append(f"Spotify: playing {t.get('name')} by {t.get('artist')}.")
    except Exception:
        pass

    try:
        from server.services.state_engine import moment

        count, last = moment.overheard_recently(now=now)
        if count:
            lines.append(f"Sound: speech not meant for Luna heard {count} time{'s' if count > 1 else ''} in the "
                         f"last 10 min, latest {_ago(last, now)} ago (a TV, people talking, or a call).")
    except Exception:
        pass

    try:
        from server.services.location import geo

        here = geo.current()
        if here and where in ("unknown", "out") and here.get("source") == "phone":
            home = geo.home()
            if home and geo.meters((here["lat"], here["lon"]), (float(home["lat"]), float(home["lon"]))) > 300:
                lines.append("Phone: away from home.")
                if where == "unknown":
                    where = "out"
    except Exception:
        pass

    return {"lines": lines, "where": where, "pc": pc_info}


def as_prompt_text(now: datetime | None = None) -> str:
    s = build(now)
    if not s["lines"]:
        return "No live signals right now."
    return "\n".join(f"- {line}" for line in s["lines"]) + (
        "\n(These are live readings. Trust them over guesses; if they conflict with what the user says, ask.)")
