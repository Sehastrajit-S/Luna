"""Luna's hands on the PC: commands for scripts/pc_activity_reporter.py, which runs on the PC and asks for them with
every report (every ~3 s; it answers right away). Luna's server runs in Docker on another machine, so this is how
it moves windows, opens pages on a screen, turns the screens off and on, and switches the sound output.

Screens, by voice ("put Chrome on the left monitor", "live news on the TV", "Spotify full screen",
"snap this to the right", "dashboard on the side screen", "turn off the screens"): parse() turns what was said into
a command, run() sends it and waits for the PC's result, so the answer says what really happened.

Screens off when you've left the room (and back on when you return): auto_screens(), checked on every PC report.
"""
from __future__ import annotations

import itertools
import json
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone

from server.config import DATA_DIR

logger = logging.getLogger(__name__)

PREFS_PATH = DATA_DIR / "pc_prefs.json"
AWAY_OFF_AFTER = timedelta(minutes=2)       # out of the room this long (and the PC idle) → screens off
IDLE_FOR_OFF = 60                           # seconds without keyboard / mouse
CAMERA_FRESH = timedelta(seconds=30)        # the camera page is running: otherwise "away" isn't known
WAIT_FOR_PC = 12.0                          # seconds a spoken command waits for the PC's result

_lock = threading.Lock()
_queue: list[dict] = []
_results: dict[int, dict] = {}
_events: dict[int, threading.Event] = {}
_ids = itertools.count(1)
screens: list[dict] = []                    # the PC's connected screens, from its reports
_auto = {"off_by_us": False, "off_at": None}


# ── The queue ────────────────────────────────────────────────────────────────

def send(action: str, **args) -> dict:
    cmd = {"id": next(_ids), "action": action, **args}
    with _lock:
        _queue.append(cmd)
        _events[cmd["id"]] = threading.Event()
    return cmd


def take() -> list[dict]:
    with _lock:
        out = list(_queue)
        _queue.clear()
    return out


def done(results: list[dict]) -> None:
    for r in results or []:
        with _lock:
            _results[r.get("id")] = r
            ev = _events.pop(r.get("id"), None)
        if ev:
            ev.set()


def wait(cmd_id: int, timeout: float = WAIT_FOR_PC) -> dict | None:
    """The PC's result for a command, or None if it didn't answer in time (the reporter isn't running)."""
    with _lock:
        ev = _events.get(cmd_id)
        if cmd_id in _results:
            return _results.pop(cmd_id)
    if ev and ev.wait(timeout):
        with _lock:
            return _results.pop(cmd_id, None)
    with _lock:                                    # never ran: don't let it fire later, out of the blue
        _queue[:] = [c for c in _queue if c["id"] != cmd_id]
        _events.pop(cmd_id, None)
    return None


def report(state: dict) -> None:
    global screens
    if state.get("screens"):
        screens = list(state["screens"])


# ── Preferences ──────────────────────────────────────────────────────────────

def prefs() -> dict:
    try:
        return {"auto_screens": True, **json.loads(PREFS_PATH.read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        return {"auto_screens": True}


def set_pref(**values) -> dict:
    p = {**prefs(), **values}
    PREFS_PATH.write_text(json.dumps(p), encoding="utf-8")
    return p


# ── What was said → a command ────────────────────────────────────────────────

_SCREEN = (r"(?:left|right|middle|center|centre|main|primary|second|other|side|secondary|extra|tv|television|"
           r"odyssey|samsung|lg|dell|first|third|1|2|3)")
_SCREEN_REF = re.compile(rf"\b(?:on|to|onto|over to|across to|of)\s+(?:the\s+|my\s+)?(?P<ref>{_SCREEN}(?:\s+tv)?)"
                         rf"(?:\s+(?P<kind>screen|monitor|display|one|half|side))?\b", re.I)
_LAYOUT = [
    ("full", re.compile(r"\b(?:full[\s-]?screen|fullscreen|maximi[sz]e[d]?|whole screen|full)\b", re.I)),
    ("top-left", re.compile(r"\btop[\s-]left\b", re.I)), ("top-right", re.compile(r"\btop[\s-]right\b", re.I)),
    ("bottom-left", re.compile(r"\bbottom[\s-]left\b", re.I)), ("bottom-right", re.compile(r"\bbottom[\s-]right\b", re.I)),
    ("left", re.compile(r"\bleft (?:half|side)\b|\bsnap\b.*\bleft\b|\bhalf\b.*\bleft\b", re.I)),
    ("right", re.compile(r"\bright (?:half|side)\b|\bsnap\b.*\bright\b|\bhalf\b.*\bright\b", re.I)),
    ("top", re.compile(r"\btop half\b", re.I)), ("bottom", re.compile(r"\bbottom half\b", re.I)),
    ("center", re.compile(r"\b(?:in the )?(?:center|centre|middle) of (?:the )?screen\b", re.I)),
]
_VERB = re.compile(r"^(?:please\s+|can you\s+|could you\s+|luna,?\s+)*(?:put|move|throw|send|open|show|bring|snap|"
                   r"display|play|pull up|cast|stick|make|maximi[sz]e|set up)\s+(?P<what>.+)$", re.I)
_THE_SCREENS = r"(?:all\s+)?(?:of\s+)?(?:the\s+|my\s+)?(?:screens?|monitors?|displays?)"
_OFF = re.compile(rf"\b(?:turn|switch|shut|put)\s+off\s+{_THE_SCREENS}\b|\b(?:turn|switch|shut|put)\s+{_THE_SCREENS}\s+off\b"
                  rf"|^(?:the\s+)?(?:screens?|monitors?|displays?)\s+off\b|\bsleep\s+{_THE_SCREENS}\b", re.I)
_ON = re.compile(rf"\b(?:turn|switch)\s+on\s+{_THE_SCREENS}\b|\b(?:turn|switch)\s+{_THE_SCREENS}\s+(?:back\s+)?on\b"
                 rf"|\bwake\s+(?:up\s+)?{_THE_SCREENS}\b|^(?:the\s+)?(?:screens?|monitors?|displays?)\s+on\b", re.I)
_AUTO_OFF_NO = re.compile(r"\b(?:don'?t|stop|never|no more)\b.*\b(?:turn|switch)(?:ing)?\b.*\b(?:screens?|monitors?)\b.*\boff\b"
                          r"|\bkeep (?:the )?(?:screens?|monitors?) on\b", re.I)
_AUTO_OFF_YES = re.compile(r"\b(?:turn|switch)\b.*\b(?:screens?|monitors?)\b.*\boff\b.*\bwhen I (?:leave|go|'?m away|am away)\b", re.I)

# Things that aren't windows: pages Luna opens in a window of their own (Deskspace shows the widget full size).
PAGES = [
    (re.compile(r"\b(?:live news|news live|the news channel|live tv)\b", re.I), "live", "live news"),
    (re.compile(r"\b(?:news|headlines)\b", re.I), "news", "the news"),
    (re.compile(r"\b(?:my day|the day|timeline)\b", re.I), "day", "your day"),
    (re.compile(r"\b(?:dashboard|deskspace|desk space)\b", re.I), "news,music,day", "the dashboard"),
    (re.compile(r"\b(?:now playing|what'?s playing|music player)\b", re.I), "music", "the music"),
]
SITES = {"youtube": "https://www.youtube.com", "gmail": "https://mail.google.com", "google": "https://www.google.com",
         "calendar": "https://calendar.google.com", "netflix": "https://www.netflix.com", "github": "https://github.com",
         "chatgpt": "https://chatgpt.com", "maps": "https://maps.google.com"}
APPS = ("chrome", "spotify", "vs code", "vscode", "code", "terminal", "discord", "whatsapp", "steam", "explorer",
        "powerpoint", "word", "excel", "outlook", "teams", "zoom", "claude", "notepad", "obs", "browser", "edge",
        "firefox", "editor", "files", "bitwarden", "luna")


def parse(text: str) -> dict | None:
    """A screen command in what was said, or None. Needs a screen, a layout, or the screens themselves."""
    text = " ".join((text or "").split()).rstrip(".!?")
    if not text:
        return None
    if _AUTO_OFF_NO.search(text):
        return {"action": "auto_screens", "on": False}
    if _AUTO_OFF_YES.search(text):
        return {"action": "auto_screens", "on": True}
    if _OFF.search(text) and not re.search(r"\bwhen\b", text, re.I):
        return {"action": "screens_off"}
    if _ON.search(text):
        return {"action": "screens_on"}
    m = _VERB.match(text)
    if not m:
        return None
    what = m.group("what")
    layout = next((name for name, rx in _LAYOUT if rx.search(text)), None)
    # The screen: "on the right monitor" beats "on the left half"; "to the left" alone is a half when snapping.
    refs = [r for r in _SCREEN_REF.finditer(what) if (r.group("kind") or "").lower() not in ("half", "side")]
    named = [r for r in refs if r.group("kind") or r.group("ref").lower() not in ("left", "right")]
    ref_m = named[0] if named else (refs[0] if refs and layout not in ("left", "right") else None)
    if not ref_m and not layout:
        return None
    ref = ref_m.group("ref").lower().strip() if ref_m else None
    cut = min([r.start() for r in _SCREEN_REF.finditer(what)] or [len(what)])
    what = what[:cut]
    target = re.sub(r"\b(?:full[\s-]?screen|fullscreen|maximi[sz]e[d]?|on|to|the left|the right|left|right|half|side|"
                    r"top|bottom|snap|in the|center|centre|middle|of|screen|whole)\b", " ", what, flags=re.I)
    target = " ".join(target.split()).strip(" ,") or "this"
    layout = layout or "full"
    for rx, show, label in PAGES:
        if rx.search(target):
            return {"action": "open_on", "page": show, "label": label, "monitor_ref": ref, "layout": layout}
    low = re.sub(r"^(?:the|my)\s+", "", target.lower())
    if low in SITES:
        return {"action": "open_on", "url": SITES[low], "label": low.title(), "monitor_ref": ref, "layout": layout}
    return {"action": "window_place", "target": low, "monitor_ref": ref, "layout": layout}


# ── "Open Slack on my PC", "pull up live news on the computer" ─────────────
_ON_PC = r"(?:pc|computer|desktop|laptop|windows|windows\s+pc|main\s+screen|big\s+screen)"
_OPEN_RE = re.compile(
    r"^\W*(?:(?:hey|ok|okay)\s+)?(?:luna[,\s]+)?(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?(?:go\s+(?:and\s+)?)?"
    r"(?P<verb>open(?:\s+up)?|launch|start(?:\s+up)?|run|fire\s+up|bring\s+up|pull\s+up|put\s+(?:up|on)|show(?:\s+me)?|"
    r"load(?:\s+up)?|throw(?:\s+up)?|put|stick|switch\s+to|go\s+to|play)\s+(?P<what>.+?)"
    rf"(?:\s+(?:on|in|at)\s+(?:my\s+|the\s+)?(?P<where>{_ON_PC}))?(?:\s+(?:please|now|for\s+me))*\s*[.!?]*$",
    re.I,
)
_DOMAIN_RE = re.compile(r"^(?:https?://)?(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?:/\S*)?$", re.I)
_LIVE_RE = re.compile(r"\b(?:live\s+news|news\s+live|live\s+tv|the\s+news\s+channel|news\s+channel|live\s+(?:abc|cbs|nbc|cnn|bbc|sky)(?:\s+news)?)\b", re.I)
_NEWS_RE = re.compile(r"^(?:the\s+)?(?:latest\s+|today'?s\s+|top\s+|breaking\s+)?(?:news|headlines)(?:\s+(?:today|headlines))?$", re.I)


def parse_open(text: str, pc_only: bool = False) -> dict | None:
    """An "open X" request meant for the PC, or None.

    With "on my PC" (or similar) it's always for the PC. Without it, only when `pc_only` — Luna's server can't
    open apps itself (it runs in Docker), so "open Slack" can only mean the PC.
    """
    t = " ".join((text or "").replace("’", "'").split())
    m = _OPEN_RE.match(t)
    if not m:
        return None
    if not m.group("where") and not pc_only:
        return None
    what = re.sub(r"^(?:the|my|a|an)\s+", "", m.group("what").strip(" ,"), flags=re.I)
    what = re.sub(r"\s+(?:app|application|window|program)$", "", what, flags=re.I).strip()
    low = what.lower()
    if not low or len(low) > 40:
        return None
    on_pc = bool(m.group("where"))
    verb = m.group("verb").lower()
    if not on_pc and not re.match(r"^(?:open|launch|start|run|fire)\b", verb):
        return None            # "show me the news" / "pull up live news" without "on my PC" stay in chat
    if _LIVE_RE.search(low) or _NEWS_RE.match(low):
        if not on_pc:
            return None
        if _LIVE_RE.search(low):
            return {"action": "open_on", "page": "live", "label": "Live news", "monitor_ref": None, "layout": "full"}
        return {"action": "open_on", "page": "news", "label": "The latest news", "monitor_ref": None, "layout": "full"}
    if low in SITES:
        return {"action": "open_on", "url": SITES[low], "label": low.title(), "monitor_ref": None, "layout": "full", "browser": True}
    if _DOMAIN_RE.match(low) and " " not in low:
        url = low if low.startswith("http") else f"https://{low}"
        return {"action": "open_on", "url": url, "label": low, "monitor_ref": None, "layout": "full", "browser": True}
    if verb == "play":
        return None            # "play some jazz" is Spotify's
    if re.search(r"\b(?:door|lights?|garage|fan|ac|heater|tv\s+in|it|that|this)\b", low) and low not in APPS:
        return None
    return {"action": "launch", "target": low, "label": what}


def _deskspace_url(show: str) -> str:
    from server.config import settings

    base = settings.public_base_url()
    return f"{base}/#deskspace?show={show}&ambient=1"


_LAYOUT_WORDS = {"full": "full screen", "left": "the left half", "right": "the right half", "top": "the top half",
                 "bottom": "the bottom half", "center": "the middle"}


def describe(cmd: dict, result: dict | None) -> str:
    """What Luna says back, from what the PC reports."""
    if result is None:
        return "I can't reach your PC right now — the PC reporter isn't running."
    if not result.get("ok"):
        err = result.get("error") or "that didn't work"
        if result.get("monitors"):
            names = ", ".join(result["monitors"])
            return f"I couldn't do that: {err}. Connected: {names}."
        return f"I couldn't do that: {err}."
    a = cmd["action"]
    if a == "launch":
        app = (cmd.get("label") or cmd.get("target") or "it").strip()
        app = app[:1].upper() + app[1:]
        if result.get("started") and not result.get("window"):
            return f"Starting {app} on your PC — its window is still loading."
        where = f" ({result['monitor']})" if result.get("monitor") and len(screens) > 1 else ""
        return f"Opened {app} on your PC{where}." if result.get("started") else f"{app} is up front on your PC{where}."
    if a == "screens_off":
        return "Screens off."
    if a == "screens_on":
        return "Screens on."
    where = result.get("monitor") or "the screen"
    if result.get("position") in ("left", "right", "middle") and len(screens) > 1:
        where = f"the {result['position']} screen ({result['monitor']})"
    how = _LAYOUT_WORDS.get(cmd.get("layout") or "full", cmd.get("layout"))
    what = cmd.get("label") or (result.get("app") or "").removesuffix(".exe").title() or "It"
    return f"{what} is on {where}, {how}."


def run(cmd: dict) -> str:
    """Do a parsed command (blocking: waits for the PC) and say what happened."""
    if cmd["action"] == "auto_screens":
        set_pref(auto_screens=cmd["on"])
        return ("I'll turn the screens off when you leave the room, and back on when you're back." if cmd["on"]
                else "Okay, I'll leave the screens alone when you leave.")
    args = {k: v for k, v in cmd.items() if k in ("target", "monitor_ref", "layout")}
    if cmd["action"] == "open_on":
        args["url"] = cmd.get("url") or _deskspace_url(cmd["page"])
        args["app"] = "page" in cmd
    if cmd["action"] == "launch":
        args.pop("layout", None)                       # just bring it up where it is
    if cmd["action"] in ("screens_off", "screens_on"):
        _auto["off_by_us"] = False                     # you decided: presence doesn't override it
    sent = send(cmd["action"], **args)
    result = wait(sent["id"], timeout=25.0 if cmd["action"] == "launch" else WAIT_FOR_PC)   # apps can take a while
    _audit(cmd, result)
    return describe(cmd, result)


def switch_output(device: str, said: str) -> str:
    """Play the PC's sound through another output (blocking: waits for the PC). The result for the model."""
    sent = send("audio_to", device=device)
    result = wait(sent["id"])
    _audit(sent, result)
    if result is None:
        return "error: the PC didn't answer, so the sound was not switched (its reporter isn't running)"
    if not result.get("ok"):
        return f"error: not switched to '{said}': {result.get('error') or 'Windows refused'}"
    return f"switched to {result.get('device') or said}"


def fast_answer(message: str) -> str | None:
    cmd = parse(message) or parse_open(message)
    return run(cmd) if cmd else None


def open_answer(message: str, pc_only: bool = False) -> str | None:
    """'open X on my PC' (or, with pc_only, plain 'open X'): done on the PC, said back as it really went."""
    cmd = parse_open(message, pc_only=pc_only)
    return run(cmd) if cmd else None


def _audit(cmd: dict, result: dict | None) -> None:
    try:
        from server.services.access.audit_log import record_audit

        ok = bool(result and result.get("ok"))
        record_audit(f"pc.{cmd['action']}", tool="pc_reporter",
                     args={k: v for k, v in cmd.items() if k != "action"},
                     result=(result or {}).get("error") or (result or {}).get("monitor") or ("ok" if ok else "no answer"),
                     risk="low", status="ok" if ok else "error")
    except Exception:
        pass


# ── Screens off when you leave, on when you're back ──────────────────────────

def auto_screens(pc: dict, now: datetime | None = None) -> str | None:
    """Checked on every PC report. Returns the action queued ("screens_off" / "screens_on"), if any.

    Off only when all of these hold: the camera page is running (so "away" is real), you've been out of the room
    for AWAY_OFF_AFTER, nobody has touched the keyboard or mouse for IDLE_FOR_OFF, and you're not on a call.
    On again when you're back — only if Luna turned them off (yours stay off)."""
    from server.services.perception import presence
    from server.services.activity.body_state import tracker as body_tracker

    if not prefs().get("auto_screens", True):
        return None
    from server.services.away import mode as away_mode

    if away_mode.mode():
        return None                       # away mode shows the away clock instead
    now = now or datetime.now(timezone.utc)
    body = body_tracker.snapshot()
    last_sample = body.get("last_sample")
    camera_on = bool(last_sample) and now - datetime.fromisoformat(last_sample) < CAMERA_FRESH
    pres = presence.status(now=now)
    away_for = timedelta(seconds=pres.get("away_seconds") or 0) if not pres.get("present") else timedelta(0)
    gone = camera_on and not pres.get("present") and away_for >= AWAY_OFF_AFTER and body.get("state") in ("away", "in_bed", "sleeping")
    if not _auto["off_by_us"]:
        if gone and int(pc.get("idle_seconds") or 0) >= IDLE_FOR_OFF and not pc.get("call"):
            send("screens_off")
            _auto.update(off_by_us=True, off_at=now.isoformat())
            _audit({"action": "screens_off", "reason": "away"}, {"ok": True})
            return "screens_off"
        return None
    back = pres.get("present") or body.get("state") not in ("away", "in_bed", "sleeping")
    if back:
        send("screens_on")
        _auto.update(off_by_us=False, off_at=None)
        _audit({"action": "screens_on", "reason": "back"}, {"ok": True})
        return "screens_on"
    return None
