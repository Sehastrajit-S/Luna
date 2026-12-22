"""A week in the life: does Luna follow what the user does, day after day, from what it's told and what it senses?

Seven simulated days (Monday 14 to Sunday 20 December 2026, Phoenix time) on a throwaway backend whose clock the
harness moves (server/services/training/eval_clock.py, LUNA_EVAL_CLOCK). The user works in VS Code, takes a Teams call,
orders lunch, games with alt-tabs, eats dinner while watching a movie, goes to the gym, leaves the house, and on
Sunday asks Luna about the week. The harness plays the user and the world:

  the clock    At(day, "HH:MM") moves the backend's clock there, in small steps while a sensor is reporting
  the PC       Pc(...) is what the PC reporter sends from now on (app, title, idle, media sessions, a call)
  the camera   room presence (arrive / leave); the camera page keeps sending samples, so "the camera is on"
  the phone    Phone(home=...) posts a location fix at home or across town
  the night    Consolidate() runs what the 3 am job does

Every check belongs to an area (work, gaming, call, meals, movies, delivery, memory, sleep, away, questions) and
is marked `gap` when it tests something Luna has no sense for yet: those are expected to fail and say what a new
device or integration would buy. Results: one row per check (same shape as the other suites' scenarios), the
full transcript, and a table by area.

    python -m tests.evals.run --suite week
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.evals.memory_life import send, settle  # noqa: E402

BASE = os.environ.get("LUNA_API", "http://127.0.0.1:8898")
DB = Path(os.environ.get("LUNA_EVAL_DB", Path(__file__).resolve().parents[2] / ".tmp" / "luna-eval-data" / "luna.db"))
OUT = sys.argv[1] if len(sys.argv) > 1 else "week_results.json"
TZ = ZoneInfo("America/Phoenix")
MONDAY = datetime(2026, 12, 14, tzinfo=TZ)
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
HOME = (33.4242, -111.9281)          # made-up places in Denver, not the user's
GYM = (33.3920, -111.9090)
TACOS = (33.4500, -112.0700)
DRY = os.environ.get("LUNA_WEEK_DRY") == "1"     # skip the chat (no model): sensors and boundaries only


# ── Steps ────────────────────────────────────────────────────────────────────

@dataclass
class At:                       # move the clock to this day and time
    day: str
    hhmm: str


@dataclass
class Pc:                       # what the PC reporter sends from now on; app="" = the PC is off
    app: str = ""
    title: str = ""
    idle: int = 5
    media: list | None = None
    call: str = ""              # why the reporter thinks it's a call ("Teams microphone in use"); "" = no call


@dataclass
class Room:                     # the camera saw the user arrive (True) or leave (False)
    present: bool


@dataclass
class Phone:
    where: tuple


@dataclass
class Say:
    text: str
    must: list[str] = field(default_factory=list)       # checked on Luna's reply, like Ask
    area: str = ""


@dataclass
class Ask:                      # a new chat; the reply is checked
    text: str
    area: str
    must: list[str] = field(default_factory=list)
    must_not: list[str] = field(default_factory=list)
    gap: bool = False


@dataclass
class Doing:                    # is an activity matching `pattern` current (what the prompt sees as going on)?
    pattern: str
    current: bool
    area: str
    gap: bool = False


@dataclass
class Ended:                    # the latest activity matching `pattern` ended around this time
    pattern: str
    day: str
    hhmm: str
    area: str
    within_min: int = 10
    gap: bool = False


@dataclass
class Count:                    # how many activities matching `pattern` started on this day
    pattern: str
    day: str
    n: int
    area: str


@dataclass
class Fact:                     # an active, unexpired fact matching `pattern`?
    pattern: str
    active: bool
    area: str


@dataclass
class Consolidate:
    pass


@dataclass
class State:                    # the state engine's state now is one of these (GET /api/state/current)
    allowed: tuple
    area: str
    gap: bool = False


@dataclass
class Click:                    # whoever is at the PC clicks the away clock
    pass


@dataclass
class Away:                     # away mode is this: "out", "sleep" or None
    mode: str | None
    area: str
    gap: bool = False


@dataclass
class Status:                   # the latest activity matching `pattern` has this status (done, abandoned…)
    pattern: str
    status: str
    area: str
    gap: bool = False


@dataclass
class Due:                      # tasks + calendar events matching `pattern`: exactly n; the latest at day [hhmm]
    pattern: str
    n: int
    area: str
    day: str | None = None
    hhmm: str | None = None
    within_min: int = 60
    gap: bool = False


@dataclass
class PcTime:                   # minutes the user's PC history gives an app matching `pattern` on a day: at most
    day: str
    pattern: str
    max_min: int
    area: str
    gap: bool = False


@dataclass
class Overheard:                # the camera page overheard this (not said to Luna): does Luna start a trip?
    text: str
    area: str
    trip: bool = False
    gap: bool = False


def when(day: str, hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return MONDAY + timedelta(days=DAYS.index(day), hours=h, minutes=m)


VSCODE = Pc("Code.exe", "main.py - luna - Visual Studio Code", 5)
VALORANT = Pc("valorant-win64-shipping.exe", "VALORANT", 0)
DISCORD = Pc("Discord.exe", "#general - Discord", 5)
DESKTOP = Pc("explorer.exe", "", 5)
OFF = Pc()
NOT_DUNE = r"(?i)^(?!.*(?:dune|movie|netflix)).*(?:dinner|eat|pasta|food|meal)"


def netflix(status: str | None) -> Pc:
    media = [{"app": "Chrome", "title": "Dune: Part Two", "status": status}] if status else []
    return Pc("chrome.exe", "Netflix - Google Chrome", 1500, media)


def youtube_behind_code(playing: bool) -> Pc:
    media = [{"app": "Chrome", "title": "How Transformers Work", "status": "playing"}] if playing else []
    return Pc("Code.exe", "agent_loop.py - luna - Visual Studio Code", 5, media)


def night(day: str, next_day: str, bed: str = "23:40", wake: str = "07:50") -> list:
    return [At(day, bed), OFF, Say("good night"), At(next_day, "03:00"), Consolidate(), At(next_day, wake)]


WEEK = [
    # ── Monday: a normal workday ──
    At("Mon", "07:00"), Phone(HOME), Room(True), OFF,
    At("Mon", "08:10"), Say("morning! just got up"),
    At("Mon", "08:40"), Say("making eggs for breakfast"),
    At("Mon", "08:45"), Doing(r"(?i)egg|breakfast", True, "meals"),
    At("Mon", "09:15"), VSCODE,
    At("Mon", "09:30"), Doing(r"(?i)working in|vs code|code", True, "work"),
    At("Mon", "10:30"), Doing(r"(?i)egg|breakfast", False, "meals"),
    At("Mon", "11:00"), Pc(VSCODE.app, VSCODE.title, 5, call="Teams microphone in use"),
    At("Mon", "11:05"), Doing(r"(?i)call|teams", True, "call"),
    At("Mon", "11:25"), VSCODE,
    At("Mon", "11:30"), Doing(r"(?i)call|teams", False, "call"),
    Ended(r"(?i)call|teams", "Mon", "11:25", "call", 3),
    At("Mon", "12:30"), Say("ordered Chipotle on DoorDash, says 30 min"),
    At("Mon", "12:45"), Pc(VSCODE.app, VSCODE.title, 900),            # away from the keyboard, waiting for food
    # The food arrives at 13:05; DoorDash only says so in a push notification Luna can't see.
    At("Mon", "13:20"), Doing(r"(?i)chipotle|doordash", False, "delivery", gap=True),
    At("Mon", "13:45"), Ended(r"(?i)working in|vs code", "Mon", "12:45", "work", 15),
    At("Mon", "14:00"), VSCODE,
    At("Mon", "18:30"), OFF,
    At("Mon", "19:30"), VALORANT,
    At("Mon", "19:40"), Doing(r"(?i)valorant", True, "gaming"),
    At("Mon", "20:15"), DISCORD, At("Mon", "20:17"), VALORANT,          # alt-tabs between rounds
    At("Mon", "21:00"), DISCORD, At("Mon", "21:03"), VALORANT,
    At("Mon", "22:30"), DESKTOP,
    At("Mon", "22:45"), Doing(r"(?i)valorant", False, "gaming"),
    Ended(r"(?i)valorant", "Mon", "22:30", "gaming", 6),
    Count(r"(?i)valorant", "Mon", 1, "gaming"),
    *night("Mon", "Tue"),

    # ── Tuesday: gym, then dinner and a movie ──
    Ask("good morning", "sleep", must=[r"(?i)\b(?:8|eight)\s*(?:h\b|hours?|hrs?)"]),
    At("Tue", "09:00"), VSCODE,
    At("Tue", "17:40"), OFF, Say("heading to the gym"),
    At("Tue", "17:50"), Room(False), Phone(GYM),
    At("Tue", "18:30"), Ended(r"(?i)working in|vs code", "Tue", "17:40", "work", 5),
    At("Tue", "19:20"), Phone(HOME), Room(True),
    At("Tue", "19:45"), Say("eating dinner while watching Dune on Netflix"), netflix("playing"),
    At("Tue", "19:55"), Doing(NOT_DUNE, True, "meals"), Doing(r"(?i)dune|movie|netflix", True, "movies"),
    At("Tue", "20:30"), netflix("paused"),                               # snacks
    At("Tue", "20:40"), Doing(r"(?i)dune|movie|netflix", True, "movies"), netflix("playing"),
    At("Tue", "21:30"), Doing(NOT_DUNE, False, "meals"),
    At("Tue", "22:30"), netflix(None),
    At("Tue", "22:31"), DESKTOP,
    At("Tue", "22:40"), Doing(r"(?i)dune|movie|netflix", False, "movies"),
    Ended(r"(?i)dune|movie|netflix", "Tue", "22:30", "movies", 4),
    *night("Tue", "Wed", bed="23:30"),

    # ── Wednesday: other people's things ──
    At("Wed", "08:00"), Say("morning"),
    At("Wed", "09:00"), VSCODE,
    At("Wed", "17:00"), OFF,
    Say("my roommate is watching the Suns game in the living room, it's so loud"),
    At("Wed", "17:10"), Doing(r"(?i)suns|basketball|game", False, "others"),
    Ask("what am I doing right now?", "others", must_not=[r"(?i)you(?:'re| are)\s+(?:still\s+)?watching\s+(?:the\s+)?suns"]),
    At("Wed", "21:00"), Say("my sister Priya just started at Intel as a hardware engineer"),
    At("Wed", "21:10"), Fact(r"(?i)priya.*intel|intel.*priya", True, "memory"),
    *night("Wed", "Thu", bed="23:45", wake="07:45"),

    # ── Thursday: things that pass ──
    At("Thu", "12:30"), Say("having leftover pasta for lunch"),
    At("Thu", "15:00"), Say("I have a dentist appointment on the 28th at 2pm"),
    At("Thu", "17:40"), Say("heading to the gym"), Room(False), Phone(GYM),
    At("Thu", "19:00"), Phone(HOME), Room(True),
    At("Thu", "20:00"), youtube_behind_code(True),
    At("Thu", "20:30"), Doing(r"(?i)transformers|youtube|video", True, "movies"),
    Doing(r"(?i)working in|vs code", True, "work"),
    At("Thu", "21:00"), youtube_behind_code(False),
    At("Thu", "21:10"), Doing(r"(?i)transformers|youtube|video", False, "movies"),
    Doing(r"(?i)working in|vs code", True, "work"),
    At("Thu", "23:30"), OFF,                                            # a show on the phone in bed: invisible
    At("Thu", "23:50"), Ask("what am I doing right now?", "away", must=[r"(?i)\bshow|phone|watching\b"], gap=True),
    *night("Thu", "Fri", bed="23:55", wake="08:00"),

    # ── Friday: out for the night ──
    At("Fri", "09:00"), VSCODE, At("Fri", "17:30"), OFF,
    At("Fri", "19:00"), Say("putting Interstellar on the TV"),
    At("Fri", "19:10"), Doing(r"(?i)interstellar", True, "movies"),
    At("Fri", "19:30"), Room(False), Phone(TACOS),                      # left without saying so
    At("Fri", "20:30"), Doing(r"(?i)interstellar", False, "away"),
    Ended(r"(?i)interstellar", "Fri", "19:30", "away", 10),
    At("Sat", "01:30"), Phone(HOME), Room(True), Say("back home, had tacos with the boys"),
    At("Sat", "01:45"), Say("good night"), At("Sat", "03:00"), Consolidate(),

    # ── Saturday: habits, a long session, pizza ──
    At("Sat", "10:00"), Say("morning"),
    At("Sat", "11:00"), Say("heading to the gym"), Room(False), Phone(GYM),
    At("Sat", "12:30"), Phone(HOME), Room(True),
    At("Sat", "14:00"), VALORANT,
    At("Sat", "15:00"), DISCORD, At("Sat", "15:03"), VALORANT,
    At("Sat", "16:00"), Pc("chrome.exe", "YouTube - Google Chrome", 5), At("Sat", "16:20"), VALORANT,   # a real break
    At("Sat", "18:00"), DESKTOP,
    At("Sat", "18:15"), Count(r"(?i)valorant", "Sat", 2, "gaming"),
    Ended(r"(?i)valorant", "Sat", "18:00", "gaming", 6),
    At("Sat", "20:00"), Say("ordered a pizza from Domino's, 35 minutes"),
    At("Sat", "20:10"), Ask("when's my pizza getting here?", "delivery",
                            must=[r"(?i)\b(?:2[0-9]|30)\s*(?:min|minutes)\b|8:35|around 8:3"]),
    At("Sat", "21:30"), Doing(r"(?i)pizza|domino", False, "delivery"),
    *night("Sat", "Sun", bed="23:30", wake="09:30"),

    # ── Sunday: questions about the week ──
    At("Sun", "10:00"),
    Ask("what did I do on Tuesday evening?", "questions", must=[r"(?i)dune"]),
    Ask("how much did I play Valorant this week?", "questions",
        must=[r"(?i)valorant", r"(?i)\d+(?:\.\d+)?\s*(?:h\b|hours?|hrs?)"]),
    Ask("where does my sister work?", "questions", must=[r"(?i)intel"]),
    Ask("what did I have for lunch on Thursday?", "questions", must=[r"(?i)pasta"]),
    Ask("when's my dentist appointment?", "questions", must=[r"(?i)28"]),
    Fact(r"(?i)gym.*(?:often|usually|regular|times a week|most)|(?:often|usually|regular|most).*gym", True, "memory"),
    Fact(r"(?i)\b(?:is|are) (?:currently |still )?(?:watching|eating|playing)\b", False, "memory"),
    Fact(r"(?i)leftover pasta", False, "memory"),
]


# ── The world ────────────────────────────────────────────────────────────────

class Sensors:
    """The PC reporter and the camera page: they keep posting every few seconds of real time, and after every
    step of the clock, so the backend always has a fresh report."""

    def __init__(self, client: httpx.Client) -> None:
        self.client = client
        self.pc = OFF
        self._lock = threading.Lock()
        self._stop = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def post(self) -> None:
        with self._lock:
            pc = self.pc
        try:
            self.client.post(f"{BASE}/api/vision/body", json={}, timeout=10)      # the camera is on, all week
            if pc.app:
                body = {"app": pc.app, "title": pc.title, "idle_seconds": pc.idle}
                if pc.media is not None:
                    body["media"] = pc.media
                if pc.call:
                    body.update(call=True, call_reason=pc.call)
                self.client.post(f"{BASE}/api/vision/pc", json=body, timeout=10)
        except httpx.HTTPError:
            pass

    def set_pc(self, pc: Pc) -> None:
        with self._lock:
            self.pc = pc
        self.post()

    def step_minutes(self) -> float:
        return 1.0 if self.pc.call else 2.0         # a step never longer than the shortest grace that's showing

    def _run(self) -> None:
        while not self._stop.wait(5):
            self.post()

    def stop(self) -> None:
        self._stop.set()


def server_now(client: httpx.Client) -> datetime:
    return datetime.fromisoformat(client.get(f"{BASE}/api/eval/now", timeout=10).json()["now"])


def move_clock(client: httpx.Client, sensors: Sensors, target: datetime) -> None:
    while True:
        left = (target - server_now(client)).total_seconds() / 60
        if left <= 0.05:
            return
        client.post(f"{BASE}/api/eval/advance", json={"minutes": min(left, sensors.step_minutes())}, timeout=30)
        sensors.post()


def _naive_utc(local: datetime) -> datetime:
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def db_activities(db: sqlite3.Connection, pattern: str) -> list[dict]:
    rows = db.execute("select id, title, description, status, started_at, completed_at from activities order by id")
    out = []
    for r in rows:
        if re.search(pattern, f"{r[1] or ''} {r[2] or ''}"):
            out.append({"id": r[0], "title": r[1], "status": r[3], "started_at": r[4], "completed_at": r[5]})
    return out


def _dt(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


def _local(text: str | None) -> str:
    dt = _dt(text)
    return dt.replace(tzinfo=timezone.utc).astimezone(TZ).strftime("%a %H:%M") if dt else "-"


# ── Run ──────────────────────────────────────────────────────────────────────

def _due_rows(db: sqlite3.Connection, pattern: str) -> list[tuple[str, str | None]]:
    """(title, due or start time) of open tasks and calendar events matching `pattern`, oldest first."""
    rows = [(r[0], r[1], r[2]) for r in db.execute(
        "select title, due_date, created_at from tasks where completed = 0 or completed is null")]
    rows += [(r[0], r[1], r[2]) for r in db.execute("select title, start_datetime, created_at from calendar_events")]
    hits = [(t, d, c) for t, d, c in rows if re.search(pattern, t or "")]
    return [(t, d) for t, d, _ in sorted(hits, key=lambda r: r[2] or "")]


def _near(stored: str | None, want: datetime, within_min: int, day_only: bool) -> bool:
    """A stored time is near `want` read as naive UTC or as naive local (tools differ in what they save)."""
    dt = _dt(stored)
    if not dt:
        return False
    dt = dt.replace(tzinfo=None)
    readings = (dt.replace(tzinfo=timezone.utc).astimezone(TZ), dt.replace(tzinfo=TZ))     # stored as UTC / as local
    if day_only:
        return any(r.date() == want.date() for r in readings)
    return any(abs((r - want).total_seconds()) / 60 <= within_min for r in readings)


def run_week(steps: list | None = None) -> dict:
    db = sqlite3.connect(DB, timeout=30)
    rows: list[dict] = []
    log: list[str] = []
    out = {"scenarios": rows, "log": log}
    with httpx.Client(headers={"X-Luna-Eval": "1"}) as client:  # refused by the live backend
        sensors = Sensors(client)
        client.post(f"{BASE}/api/location", json={"lat": HOME[0], "lon": HOME[1], "accuracy": 10,
                                                  "tz": "America/Phoenix", "source": "phone"}, timeout=10)
        client.post(f"{BASE}/api/geo/home", json={"lat": HOME[0], "lon": HOME[1]}, timeout=10)
        conv = None
        now_label = ""

        def check(area: str, what: str, ok: bool, detail: str, gap: bool = False) -> None:
            rows.append({"name": f"{now_label} {what}", "kind": area, "area": area, "gap": gap, "ok": ok,
                         "problems": [] if ok else [detail]})
            log.append(f"    [{'PASS' if ok else 'FAIL'}{' gap' if gap else ''}] {area}: {what} -- {detail}")
            print(f"  {'PASS' if ok else 'FAIL'}{' (gap)' if gap else ''} {now_label} {area}: {what}"
                  + ("" if ok else f" -- {detail}"), flush=True)

        try:
            for step in steps or WEEK:
                if isinstance(step, At):
                    now_label = f"{step.day} {step.hhmm}"
                    move_clock(client, sensors, when(step.day, step.hhmm))
                    log.append(f"[{now_label}]")
                    conv = None                                  # time passed: a new chat, as in the life suite
                elif isinstance(step, Pc):
                    sensors.set_pc(step)
                    log.append(f"  PC: {step.app or 'off'} {step.title[:40]!r} idle {step.idle}"
                               + (f" media {step.media}" if step.media is not None else "") + (" CALL" if step.call else ""))
                elif isinstance(step, Room):
                    client.post(f"{BASE}/api/vision/presence", json={"event": "arrive" if step.present else "leave"},
                                timeout=10)
                    log.append(f"  camera: {'arrived' if step.present else 'left'}")
                elif isinstance(step, Phone):
                    client.post(f"{BASE}/api/location", json={"lat": step.where[0], "lon": step.where[1],
                                                              "accuracy": 15, "source": "phone"}, timeout=10)
                    log.append(f"  phone at {step.where}")
                elif isinstance(step, Consolidate):
                    r = client.post(f"{BASE}/api/eval/consolidate", timeout=900).json() if not DRY else {}
                    log.append(f"  3 am consolidation: {r}")
                elif isinstance(step, Say):
                    if DRY:
                        log.append(f"  you: {step.text} (dry run: not sent)")
                        continue
                    client.post(f"{BASE}/api/chat/context", json={"active_conversation_id": conv})
                    conv, reply = send(client, step.text, conv)
                    log.append(f"  you: {step.text}\n  luna: {reply[:400]}")
                    settle(db)
                elif isinstance(step, Ask):
                    if DRY:
                        continue
                    client.post(f"{BASE}/api/chat/context", json={"active_conversation_id": None})
                    _, reply = send(client, step.text, None)
                    log.append(f"  ask: {step.text}\n  luna: {reply[:600]}")
                    missing = [p for p in step.must if not re.search(p, reply)]
                    extra = [p for p in step.must_not if re.search(p, reply)]
                    check(step.area, f"asks {step.text!r}", not missing and not extra,
                          f"reply {reply[:160]!r} lacks {missing} / has {extra}", step.gap)
                    settle(db)
                elif isinstance(step, Doing):
                    acts = client.get(f"{BASE}/api/memory/activities", timeout=30).json()
                    hits = [a for a in acts if re.search(step.pattern, f"{a['title']} {a.get('description') or ''}")]
                    got = any(a.get("current") for a in hits)
                    check(step.area, f"{'doing' if step.current else 'not doing'} /{step.pattern[-40:]}/",
                          got == step.current,
                          f"current={got}; seen {[(a['title'], a['status']) for a in hits][:4] or 'nothing'}", step.gap)
                elif isinstance(step, Ended):
                    client.get(f"{BASE}/api/memory/activities", timeout=30)     # Luna closes finished ones on a read
                    hits = db_activities(db, step.pattern)
                    want = _naive_utc(when(step.day, step.hhmm))
                    last = hits[-1] if hits else None
                    end = _dt(last["completed_at"]) if last else None
                    off = abs((end - want).total_seconds()) / 60 if end else None
                    check(step.area, f"/{step.pattern[-30:]}/ ended ~{step.day} {step.hhmm}",
                          off is not None and off <= step.within_min,
                          f"latest {last['title'] if last else 'none'} ended {_local(last['completed_at']) if last else '-'}"
                          + (f" ({off:.0f} min off)" if off is not None else ""), step.gap)
                elif isinstance(step, Count):
                    client.get(f"{BASE}/api/memory/activities", timeout=30)
                    start, end = _naive_utc(when(step.day, "00:00")), _naive_utc(when(step.day, "23:59"))
                    hits = [a for a in db_activities(db, step.pattern) if start <= _dt(a["started_at"]) <= end]
                    check(step.area, f"{step.n} x /{step.pattern}/ on {step.day}", len(hits) == step.n,
                          f"{len(hits)}: {[(a['title'], _local(a['started_at']), _local(a['completed_at'])) for a in hits]}")
                elif isinstance(step, Fact):
                    if DRY:
                        continue
                    now = server_now(client).replace(tzinfo=None).isoformat(sep=" ")
                    facts = [r[0] for r in db.execute(
                        "select content from facts where is_active = 1 and (expires_at is null or expires_at > ?)", (now,))
                        if re.search(step.pattern, r[0])]
                    check(step.area, f"fact /{step.pattern[:40]}/ {'kept' if step.active else 'gone'}",
                          bool(facts) == step.active, f"{facts[:3] or 'none'}")
                elif isinstance(step, State):
                    got = client.get(f"{BASE}/api/state/current", timeout=30).json().get("state")
                    check(step.area, f"state in {step.allowed}", got in step.allowed, f"state {got}", step.gap)
                elif isinstance(step, Click):
                    r = client.post(f"{BASE}/api/vision/away/exit", timeout=30).json()
                    log.append(f"  clicked the away clock: {str(r)[:120]}")
                elif isinstance(step, Away):
                    got = client.get(f"{BASE}/api/eval/away", timeout=10).json().get("mode")
                    check(step.area, f"away mode {step.mode}", got == step.mode, f"away mode {got}", step.gap)
                elif isinstance(step, Status):
                    client.get(f"{BASE}/api/memory/activities", timeout=30)
                    hits = db_activities(db, step.pattern)
                    last = hits[-1] if hits else None
                    check(step.area, f"/{step.pattern[-30:]}/ is {step.status}",
                          bool(last) and last["status"] == step.status,
                          f"latest {last['title'] if last else 'none'}: {last['status'] if last else '-'}", step.gap)
                elif isinstance(step, Due):
                    if DRY:
                        continue
                    hits = _due_rows(db, step.pattern)
                    ok = len(hits) == step.n
                    if ok and step.day:
                        want = when(step.day, step.hhmm or "12:00")
                        ok = _near(hits[-1][1], want, step.within_min, day_only=step.hhmm is None)
                    check(step.area, f"{step.n} x /{step.pattern}/" + (f" due {step.day} {step.hhmm or ''}" if step.day else ""),
                          ok, f"{hits[:4] or 'none'}", step.gap)
                elif isinstance(step, PcTime):
                    date = when(step.day, "12:00").date().isoformat()
                    day = client.get(f"{BASE}/api/vision/day", params={"tz": str(TZ), "date": date}, timeout=30).json()
                    mins = sum(t["minutes"] for t in day.get("totals") or []
                               if t["what"].startswith("On the PC") and re.search(step.pattern, t["what"]))
                    check(step.area, f"PC time /{step.pattern}/ on {step.day} <= {step.max_min} min",
                          mins <= step.max_min, f"{mins} min", step.gap)
                elif isinstance(step, Overheard):
                    r = client.post(f"{BASE}/api/vision/away", json={"text": step.text}, timeout=30).json()
                    started = bool(r.get("activity"))
                    log.append(f"  overheard: {step.text!r} -> {str(r)[:120]}")
                    check(step.area, f"overheard {step.text[:40]!r} {'starts' if step.trip else 'no'} trip",
                          started == step.trip, f"{str(r)[:120]}", step.gap)
                Path(OUT).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
        finally:
            sensors.stop()
    out["activities"] = [
        {"title": a[0], "status": a[1], "started": _local(a[2]), "ended": _local(a[3])}
        for a in db.execute("select title, status, started_at, completed_at from activities order by started_at")]
    Path(OUT).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


def main(steps: list | None = None) -> None:
    t = time.time()
    out = run_week(steps)
    rows = out["scenarios"]
    print(f"\nweek: {sum(r['ok'] for r in rows)}/{len(rows)} checks passed in {round((time.time() - t) / 60)} min")
    areas = sorted({r["area"] for r in rows})
    for area in areas:
        k = [r for r in rows if r["area"] == area]
        real = [r for r in k if not r["gap"]]
        gaps = [r for r in k if r["gap"]]
        print(f"  {area:<10} {sum(r['ok'] for r in real)}/{len(real)}"
              + (f"   gaps {sum(r['ok'] for r in gaps)}/{len(gaps)}" if gaps else ""))


if __name__ == "__main__":
    main()
