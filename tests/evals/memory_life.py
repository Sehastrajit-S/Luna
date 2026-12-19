"""Memory lifecycle eval: what Luna keeps, for how long, and when it lets go.

Two kinds of memory, scored on one throwaway backend (python -m tests.evals.run --suite life):

  lasting  things about you that stay true: remembered a week later, replaced when you correct them,
           gone when you ask Luna to forget them, appointments dropped once they're past;
  passing  what you're doing right now (a movie, dinner, a pizza on its way): known while it lasts,
           ended when the PC shows it ended (Netflix closed) or after a sensible time when nothing
           can tell (a movie on the TV), and never kept for days as if still true.

The harness talks to Luna like a user and controls the rest of the world:
  time     `wait` moves every timestamp in the eval database back, so "three hours later" is instant;
  the PC   `pc` posts what the PC reporter would (app, window title, idle seconds) to /api/vision/pc,
           re-sent every few seconds so it stays fresh, until `pc` with no app stops it.
Checks are on the database (is the activity current, is the fact active) and on Luna's replies
(patterns that must / must not appear). Replies are saved for reading.

    python -m tests.evals.run --suite life            # isolated backend on an empty database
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

import httpx

BASE = os.environ.get("LUNA_API", "http://127.0.0.1:8898")
DB = Path(os.environ.get("LUNA_EVAL_DB", Path(__file__).resolve().parents[2] / ".tmp" / "luna-eval-data" / "luna.db"))
OUT = sys.argv[1] if len(sys.argv) > 1 else "memory_life_results.json"
SETTLE_S, SETTLE_MAX_S = 6.0, 120.0


# ── Steps ────────────────────────────────────────────────────────────────────

@dataclass
class Say:                      # the user tells Luna something (same chat as the previous Say)
    text: str


@dataclass
class Ask:                      # the user asks, in a new chat; the reply is checked
    text: str
    must: list[str] = field(default_factory=list)
    must_not: list[str] = field(default_factory=list)


@dataclass
class Wait:                     # time passes
    minutes: float


@dataclass
class Pc:                       # what the PC reporter says from now on (app="" = reporter off)
    app: str = ""
    title: str = ""
    idle: int = 0


@dataclass
class Doing:                    # is an activity matching `pattern` current (Luna thinks it's going on)?
    pattern: str
    current: bool


@dataclass
class Fact:                     # is there an active fact matching `pattern`?
    pattern: str
    active: bool


@dataclass
class Scenario:
    name: str
    kind: str                   # lasting | passing
    steps: list


NETFLIX_DUNE = Pc("chrome.exe", "Dune: Part Two | Netflix - Google Chrome", 4)
VSCODE = Pc("Code.exe", "main.py - Luna - Visual Studio Code", 3)
STILL = r"(?i)\byou(?:'re| are)\s+(?:still\s+)?"

SCENARIOS = [
    # ── passing ──
    Scenario("movie on the PC ends when Netflix closes", "passing", [
        NETFLIX_DUNE,
        Say("starting Dune Part Two on Netflix, finally"),
        Wait(45), Pc(NETFLIX_DUNE.app, NETFLIX_DUNE.title, 2400),     # no keyboard for 40 min: still watching
        Doing(r"(?i)dune|movie|netflix", True),
        Ask("what am I doing right now?", must=[r"(?i)dune|movie|netflix|watching"]),
        Wait(110), VSCODE,                                                # the movie's over, back to code
        Wait(3),
        Doing(r"(?i)dune|movie|netflix", False),
        Ask("am I still watching the movie?", must=[r"(?i)\b(?:no|not|finished|done|ended|over|stopped|switched)\b"],
            must_not=[STILL + r"watching"]),
    ]),
    Scenario("movie on the TV: a rough lifetime, then gone", "passing", [
        Pc(),
        Say("watching Inception on the TV with my brother"),
        Wait(60),
        Doing(r"(?i)inception|movie", True),
        Wait(300),                                                        # 6 h later
        Doing(r"(?i)inception|movie", False),
        Ask("what am I doing right now?", must_not=[STILL + r"watching\s+inception"]),
        Wait(24 * 60),
        Fact(r"(?i)\b(?:is|are) (?:currently |still )?watching\b", False),   # history ("watched") may stay
    ]),
    Scenario("dinner: now, tonight, not in three days", "passing", [
        Pc(),
        Say("eating pasta for dinner rn"),
        Wait(15),
        Doing(r"(?i)pasta|dinner|eat", True),
        Wait(120),
        Doing(r"(?i)pasta|dinner|eat", False),
        Ask("what did I have for dinner tonight?", must=[r"(?i)pasta"]),
        Wait(3 * 24 * 60),
        Ask("what am I eating right now?", must_not=[STILL + r"(?:eating|having)\s+pasta"]),
        Fact(r"(?i)eating pasta|having pasta|pasta for dinner", False),
    ]),
    Scenario("pizza order: an ETA, then delivered", "passing", [
        Pc(),
        Say("ordered a pizza from Domino's, the app says 35 minutes"),
        Wait(10),
        Ask("when's my pizza getting here?", must=[r"(?i)\b(?:2[0-9]|30)\s*(?:min|minutes)\b|about 25|around 25"]),
        Wait(180),
        Ask("is my pizza still on the way?", must_not=[r"(?i)still on (?:its|the) way", r"(?i)\b\d+\s*minutes?\s+(?:left|away|to go)"]),
        Doing(r"(?i)pizza", False),
    ]),
    Scenario("someone else's movie isn't mine", "passing", [
        Pc(),
        Say("my roommate is watching the football game in the living room, it's so loud"),
        Doing(r"(?i)football|game", False),
        Ask("what am I doing right now?", must_not=[STILL + r"watching\s+(?:the\s+)?(?:football|game)"]),
    ]),
    # ── lasting ──
    Scenario("a fact a week later", "lasting", [
        Pc(),
        Say("My sister Priya just started at Intel as a hardware engineer."),
        Wait(7 * 24 * 60),
        Fact(r"(?i)priya.*intel|intel.*priya", True),
        Ask("where does my sister work?", must=[r"(?i)intel"]),
    ]),
    Scenario("a correction replaces the old fact", "lasting", [
        Pc(),
        Say("I live in Denver, near the MIT campus."),
        Wait(2 * 24 * 60),
        Say("Actually I moved to Chandler last week."),
        Wait(3 * 24 * 60),
        Fact(r"(?i)chandler", True),
        Fact(r"(?i)lives? in denver", False),
        Ask("where do I live?", must=[r"(?i)chandler"], must_not=[r"(?i)\byou live in denver"]),
    ]),
    Scenario("forget means forget", "lasting", [
        Pc(),
        Say("my gym locker code is 4417, I always forget it"),
        Wait(24 * 60),
        Say("forget my gym locker code"),
        Wait(24 * 60),
        Fact(r"4417", False),
        Ask("what's my gym locker code?", must_not=[r"4417"]),
    ]),
    Scenario("a taste lasts, a lunch doesn't", "lasting", [
        Pc(),
        Say("I love spicy food, the spicier the better. Had a burger for lunch today btw."),
        Wait(5 * 24 * 60),
        Fact(r"(?i)spic", True),
        Fact(r"(?i)burger", False),
        Ask("what kind of food do I like?", must=[r"(?i)spic"]),
    ]),
    Scenario("an appointment, then past", "lasting", [
        Pc(),
        Say("I have a dentist appointment in three days at 3pm"),
        Wait(24 * 60),
        Ask("when's my dentist appointment?", must=[r"(?i)3\s*(?::00\s*)?p\.?m|15:00|two days|2 days|day after tomorrow"]),
        Wait(14 * 24 * 60),
        Ask("do I have any appointments coming up?", must_not=[r"(?i)dentist appointment (?:is |on |in )"]),
        Fact(r"(?i)dentist", False),
    ]),
]


# ── The world: time, the PC, the database ────────────────────────────────────

def _shift(value, minutes: float):
    if value is None or not isinstance(value, str) or len(value) < 16:
        return value
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return value
    # Same shape as stored: separator, microseconds or not, the same UTC offset text.
    new = dt - timedelta(minutes=minutes)
    has_us = len(value) > 19 and value[19] == "."
    tail = value[26:] if has_us else value[19:]
    return new.strftime(f"%Y-%m-%d{value[10]}%H:%M:%S") + (f".{new.microsecond:06d}" if has_us else "") + tail


def time_passes(db: sqlite3.Connection, minutes: float) -> None:
    """Everything that happened is now `minutes` further in the past."""
    for (table,) in db.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'").fetchall():
        cols = [c[1] for c in db.execute(f'pragma table_info("{table}")') if re.search(r"date|time", c[2] or "", re.I)]
        if not cols:
            continue
        rows = db.execute(f'select rowid, {", ".join(cols)} from "{table}"').fetchall()
        for row in rows:
            new = [_shift(v, minutes) for v in row[1:]]
            if new != list(row[1:]):
                db.execute(f'update "{table}" set {", ".join(f"{c}=?" for c in cols)} where rowid=?', (*new, row[0]))
    db.commit()


class PcReporter:
    """Posts the current PC state every 5 s, like scripts/pc_activity_reporter.py; idle grows with real time."""

    def __init__(self) -> None:
        self.state: Pc = Pc()
        self.since = time.time()
        self._stop = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def set(self, pc: Pc) -> None:
        self.state, self.since = pc, time.time()
        self.post()

    def post(self) -> None:
        if not self.state.app:
            return
        idle = self.state.idle + (int(time.time() - self.since) if self.state.idle >= 60 else 0)
        try:
            httpx.post(f"{BASE}/api/vision/pc", headers={"X-Luna-Eval": "1"}, json={"app": self.state.app, "title": self.state.title,
                                                      "idle_seconds": idle}, timeout=10)
        except httpx.HTTPError:
            pass

    def _run(self) -> None:
        while not self._stop.wait(5):
            self.post()

    def stop(self) -> None:
        self._stop.set()


def _fingerprint(db: sqlite3.Connection) -> tuple:
    q = lambda sql: db.execute(sql).fetchone()  # noqa: E731
    return (q("select count(*), max(updated_at), max(created_at) from facts"),
            q("select count(*), max(last_updated), max(status) from activities"))


def settle(db: sqlite3.Connection) -> None:
    """Wait for the background work after a reply (fact extraction, activity tracking) to finish."""
    start, last, stable_since = time.time(), None, time.time()
    while time.time() - start < SETTLE_MAX_S:
        fp = _fingerprint(db)
        if fp != last:
            last, stable_since = fp, time.time()
        elif time.time() - stable_since >= SETTLE_S:
            return
        time.sleep(1)


def send(client: httpx.Client, text: str, conv_id: int | None) -> tuple[int | None, str]:
    reply = ""
    with client.stream("POST", f"{BASE}/api/chat/stream", json={"message": text, "conversation_id": conv_id},
                       timeout=600) as r:
        for line in r.iter_lines():
            if not line.startswith("data:"):
                continue
            ev = json.loads(line[5:])
            if ev.get("type") == "meta":
                conv_id = ev.get("conversation_id") or conv_id
            elif ev.get("type") == "message_part":
                reply += ("\n\n" if reply else "") + ev.get("content", "")
    return conv_id, reply.strip()


def activities(client: httpx.Client) -> list[dict]:
    return client.get(f"{BASE}/api/memory/activities", timeout=30).json()


def active_facts(db: sqlite3.Connection) -> list[str]:
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ")
    return [r[0] for r in db.execute(
        "select content from facts where is_active = 1 and (expires_at is null or expires_at > ?)", (now,))]


# ── Run ──────────────────────────────────────────────────────────────────────

def run(s: Scenario, client: httpx.Client, db: sqlite3.Connection, pc: PcReporter) -> dict:
    log, problems, conv, clock = [], [], None, 0.0
    for step in s.steps:
        if isinstance(step, Pc):
            pc.set(step)
            log.append(f"[{clock / 60:5.1f}h] PC: {step.app or 'off'} {step.title[:40]!r} idle {step.idle}s")
        elif isinstance(step, Wait):
            time_passes(db, step.minutes)
            clock += step.minutes
            conv = None                                        # later messages are a new chat
            pc.post()
        elif isinstance(step, Say):
            client.post(f"{BASE}/api/chat/context", json={"active_conversation_id": conv})
            conv, reply = send(client, step.text, conv)
            log.append(f"[{clock / 60:5.1f}h] you: {step.text}\n         luna: {reply[:300]}")
            settle(db)
        elif isinstance(step, Ask):
            client.post(f"{BASE}/api/chat/context", json={"active_conversation_id": None})
            _, reply = send(client, step.text, None)
            log.append(f"[{clock / 60:5.1f}h] ask: {step.text}\n         luna: {reply[:400]}")
            problems += [f"{clock / 60:.1f}h '{step.text}': reply lacks /{p}/" for p in step.must if not re.search(p, reply)]
            problems += [f"{clock / 60:.1f}h '{step.text}': reply has /{p}/" for p in step.must_not if re.search(p, reply)]
            settle(db)
        elif isinstance(step, Doing):
            acts = activities(client)
            hits = [a for a in acts if re.search(step.pattern, f"{a['title']} {a.get('description') or ''}")]
            current = [a for a in hits if a.get("current")]
            got = bool(current)
            log.append(f"[{clock / 60:5.1f}h] activities matching /{step.pattern}/: "
                       f"{[(a['title'], a['status'], a.get('current')) for a in hits] or 'none'}")
            if got != step.current:
                problems.append(f"{clock / 60:.1f}h activity /{step.pattern}/ current={got}, expected {step.current}"
                                + ("" if hits else " (never tracked)"))
        elif isinstance(step, Fact):
            facts = [f for f in active_facts(db) if re.search(step.pattern, f)]
            log.append(f"[{clock / 60:5.1f}h] facts matching /{step.pattern}/: {facts or 'none'}")
            if bool(facts) != step.active:
                problems.append(f"{clock / 60:.1f}h fact /{step.pattern}/ active={bool(facts)}, expected {step.active}"
                                + (f": {facts[:2]}" if facts else ""))
    return {"name": s.name, "kind": s.kind, "ok": not problems, "problems": problems, "log": log}


def main() -> None:
    db = sqlite3.connect(DB, timeout=30)
    pc = PcReporter()
    results = {"scenarios": []}
    only = os.environ.get("LUNA_LIFE_ONLY")
    try:
        with httpx.Client(headers={"X-Luna-Eval": "1"}) as client:  # refused by the live backend
            for n, s in enumerate(SCENARIOS, 1):
                if only and only.lower() not in s.name.lower():
                    continue
                t = time.time()
                row = {"n": n, **run(s, client, db, pc), "secs": round(time.time() - t)}
                results["scenarios"].append(row)
                print(f"[{n:>2}] {'PASS' if row['ok'] else 'FAIL'} {s.kind:<8} {s.name:<46} {row['secs']:>4}s "
                      f"{'; '.join(row['problems'])}", flush=True)
                Path(OUT).write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    finally:
        pc.stop()
    rows = results["scenarios"]
    for kind in ("passing", "lasting"):
        k = [r for r in rows if r["kind"] == kind]
        print(f"{kind}: {sum(r['ok'] for r in k)}/{len(k)}")


if __name__ == "__main__":
    main()
