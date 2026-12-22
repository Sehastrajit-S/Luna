"""Which devices Luna can see right now ("what devices can you see?"), answered from live readings, no LLM.

  network   the PC reporter's list of your Tailscale devices (Luna's server runs in Docker and can't read it itself)
  screens   the PC's connected screens, from the same reporter
  Spotify   where music can play
  camera    whether frames are coming in

Something that can't be read is said to be unreadable, never left to look like "no devices".
"""
from __future__ import annotations

import logging
import re

from server.services.away.mode import _LEAD

logger = logging.getLogger(__name__)

_YOU = r"(?:you|u|ya)"
_ASK_RE = re.compile(
    _LEAD + r"(?:(?:can|may|could)\s+i\s+ask\s+(?:" + _YOU + r"\s+)?|(?:(?:can|could)\s+" + _YOU + r"\s+)?(?:please\s+)?(?:tell|show)\s+me\s+)?"
    r"(?:(?:what|which)(?:\s+are)?(?:\s+(?:all|the|my|other|of\s+my)){0,3}\s+devices\s+"
    r"(?:(?:can|do|could)\s+" + _YOU + r"\s+(?:see|have(?:\s+access\s+to)?|know(?:\s+about)?|find|control|detect)"
    r"|(?:that\s+)?" + _YOU + r"\s+can\s+(?:see|control|find|detect)|(?:are|r)\s+" + _YOU + r"\s+(?:seeing|connected\s+to)"
    r"|are\s+(?:connected|online|on|available|there)|do\s+i\s+have)"
    r"|(?:(?:list|show)\s+)?(?:all\s+)?(?:my|the|those|these)\s+devices)"
    r"(?:\s+(?:right\s+now|now|rn|at\s+the\s+moment|currently|online|connected|on\s+(?:my|the)\s+network|at\s+home|around|luna)){0,2}"
    r"\s*[?.!]*$", re.I)
_OS = {"windows": "Windows", "linux": "Linux", "macos": "Mac", "ios": "Apple", "android": "Android"}


def asked(text: str) -> bool:
    text = " ".join(str(text or "").split())
    return len(text) <= 120 and bool(_ASK_RE.match(text))


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _label(d: dict) -> str:
    kind = "this PC" if d.get("self") else _OS.get(d.get("os", "").lower(), "")
    return d["name"] + (f" ({kind})" if kind else "")


def _kind(name: str, os: str = "") -> str:
    """Which icon a device gets (widgets.js)."""
    low = name.lower()
    for kind, words in (("tablet", ("ipad", "tab")), ("phone", ("iphone", "phone", "pixel", "galaxy", "cph")), ("tv", ("tv", "fire", "chromecast", "roku")),
                        ("speaker", ("speaker", "echo", "sonos", "homepod")), ("server", ("server", "nas", "pi"))):
        if any(w in low for w in words):
            return kind
    return {"android": "phone", "ios": "phone", "linux": "server"}.get(os.lower(), "pc")


def _network() -> tuple[str, dict]:
    from server.services.training import dataset_recorder

    pc = dataset_recorder.pc_state()
    if not pc:
        note = "Your PC isn't reporting to me, so I can't see what's on your network."
        return note, {"title": "Network", "items": [], "note": note}
    devices = pc.get("devices")
    if devices is None:
        note = "Your PC is on and reporting, but I can't read your Tailscale network from it."
        return note, {"title": "Network", "items": [], "note": note}
    on, off = ([d for d in devices if bool(d["online"]) is up] for up in (True, False))
    text = f"I can see {len(on)} device{'s' if len(on) != 1 else ''} online on your network: {_and([_label(d) for d in on])}." if on \
        else "Nothing on your network is online."
    items = [{"name": d["name"], "detail": "This PC" if d.get("self") else _OS.get(d.get("os", "").lower(), ""),
              "kind": _kind(d["name"], d.get("os", "")), "on": bool(d["online"])} for d in on + off]
    return text + (f" Offline: {_and([d['name'] for d in off])}." if off else ""), {"title": "Network", "items": items, "online": len(on)}


def _screens() -> tuple[str, dict | None]:
    from server.services.training import dataset_recorder
    from server.services.system_controls import pc_control

    names = [str(s.get("name") or "a screen") for s in pc_control.screens or []] if dataset_recorder.pc_state() else []
    if not names:
        return "", None
    return f"Your PC's screen{'s' if len(names) != 1 else ''}: {_and(names)}.", {
        "title": "Screens", "items": [{"name": n, "detail": "Connected to your PC", "kind": "screen", "on": True} for n in names]}


def _spotify() -> tuple[str, dict | None]:
    from server.plugins.spotify.client import spotify_service

    if not spotify_service.is_connected:
        return "", None
    try:
        names = [d["name"] for d in spotify_service._client().devices().get("devices", []) if d.get("name")]
    except Exception as e:          # noqa: BLE001 — Spotify down or rate limited: say so, the rest still answers
        logger.info("Spotify devices not read: %s", type(e).__name__)
        note = "I couldn't check Spotify's devices just now."
        return note, {"title": "Spotify", "items": [], "note": note}
    if not names:
        note = "Spotify has no device ready to play."
        return note, {"title": "Spotify", "items": [], "note": note}
    return f"Spotify can play on {_and(names)}.", {
        "title": "Spotify", "items": [{"name": n, "detail": "Can play music", "kind": _kind(n), "on": True} for n in names]}


def _camera() -> tuple[str, dict]:
    from server.services.away import mode as away_mode

    on = away_mode._camera_on(away_mode._now())
    return f"The camera is {'on' if on else 'off'}.", {
        "title": "Camera", "items": [{"name": "Camera", "detail": "Sending pictures" if on else "Off", "kind": "camera", "on": bool(on)}]}


def read() -> tuple[str, list[dict]]:
    """Everything in words, and the same readings as groups for the widget."""
    parts = [_network(), _screens(), _spotify(), _camera()]
    return " ".join(text for text, _ in parts if text), [group for _, group in parts if group]


def answer() -> str:
    """The chat reply: the words (for anything that can't draw), the widget, and the short version voice says."""
    from server.services.hud import widgets

    text, groups = read()
    online = groups[0].get("online")
    spoken = groups[0].get("note") or (f"{online} device{'s are' if online != 1 else ' is'} online. They're on screen." if online else "Nothing on your network is online.")
    return text + widgets.marker("devices", groups=groups) + widgets.speak(spoken)
