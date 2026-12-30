"""What the user's PC is doing right now, as reported by scripts/pc_activity_reporter.py. Kept in memory only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

PC_FRESH = timedelta(seconds=30)
_pc: dict | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def report_pc(state: dict) -> None:
    """Latest foreground app / window title / idle time from the PC (Luna's server can't see the PC's windows)."""
    global _pc
    _pc = {"app": str(state.get("app", ""))[:80], "title": str(state.get("title", ""))[:300],
           "idle_seconds": int(state.get("idle_seconds") or 0), "call": bool(state.get("call")),
           "call_reason": str(state.get("call_reason", ""))[:200],
           "mic_apps": [str(a)[:60] for a in (state.get("mic_apps") or [])][:10],
           "remote": str(state.get("remote") or "")[:60], "at": _now().isoformat()}
    media = state.get("media")
    if isinstance(media, list):
        _pc["media"] = [{"app": str(m.get("app") or "")[:120], "status": str(m.get("status") or "")[:20],
                         "title": str(m.get("title") or "")[:200], "artist": str(m.get("artist") or "")[:120]}
                        for m in media[:10] if isinstance(m, dict)]
    devices = state.get("devices")
    if isinstance(devices, list):
        _pc["devices"] = [{"name": str(d.get("name") or "")[:80], "os": str(d.get("os") or "")[:20],
                           "online": bool(d.get("online")), "self": bool(d.get("self"))}
                          for d in devices[:50] if isinstance(d, dict) and d.get("name")]


def pc_state() -> dict | None:
    """The PC report, if it's recent (otherwise the reporter isn't running)."""
    if _pc and _now() - datetime.fromisoformat(_pc["at"]) < PC_FRESH:
        return dict(_pc)
    return None
