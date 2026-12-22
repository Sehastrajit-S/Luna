"""Luna's own dashboard on the server's screen ("pull up the Luna dashboard on the server").

LUNA Infra, the native app on the server's monitor, has two dashboards: the infrastructure hub and this one, the AI
engine. It asks Luna once a second which one to show (`GET /api/engine/screen`) and, while the engine is on screen,
for its numbers (`GET /api/engine/status`). Luna never reaches into that app: she only says what she'd like shown,
and knows it worked because the app says what it is showing.

Everything here is measured, never estimated: a part nobody used in the last hour is "idle", one that can't be
checked is "unknown".
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import statistics
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

import httpx

from server.config import DATA_DIR, settings

logger = logging.getLogger(__name__)


def _active_model() -> str:
    """The chat model in use (the selector's pick), not just the configured default."""
    from server.services.llm.targets import ollama_model
    return ollama_model()


ENGINE, INFRA = "engine", "infra"
NAMES = {ENGINE: "Luna dashboard", INFRA: "infra hub"}
DAY, HOUR = 86400, 3600

# ── Which dashboard is on the server's screen ────────────────────────────────

SCREEN_FILE = DATA_DIR / "server_screen.json"
SEEN_FOR = 8                   # the app asks every second; quiet for longer means it isn't running
SWITCH_WAIT = 5.0
_lock = threading.Lock()
_wanted: dict[str, Any] | None = None
_seen: dict[str, Any] = {"at": 0.0, "showing": ""}


def _load() -> dict[str, Any]:
    global _wanted
    if _wanted is None:
        try:
            saved = json.loads(SCREEN_FILE.read_text(encoding="utf-8"))
            _wanted = {"screen": saved["screen"] if saved.get("screen") in NAMES else INFRA, "rev": int(saved["rev"])}
        except (OSError, ValueError, KeyError, TypeError):
            _wanted = {"screen": INFRA, "rev": 0}
    return _wanted


def screen(showing: str = "") -> dict[str, Any]:
    """What the server's screen should show. The app passes what it shows now, which is how a switch is confirmed."""
    with _lock:
        if showing in NAMES:
            _seen.update(at=time.time(), showing=showing)
        return dict(_load())


def want(name: str) -> dict[str, Any]:
    if name not in NAMES:
        raise ValueError(f"unknown screen {name!r}")
    with _lock:
        current = _load()
        current.update(screen=name, rev=current["rev"] + 1)
        try:
            SCREEN_FILE.parent.mkdir(parents=True, exist_ok=True)
            SCREEN_FILE.write_text(json.dumps(current), encoding="utf-8")
        except OSError as e:
            logger.warning("Couldn't save which dashboard the server's screen shows: %s", e)
        return dict(current)


def on_screen() -> str:
    """The dashboard that is really on the server's screen, or "" when the app isn't running."""
    with _lock:
        return _seen["showing"] if time.time() - _seen["at"] < SEEN_FOR else ""


async def show(name: str, conversation_id: int | None = None) -> tuple[bool, str]:
    """Switch the server's screen and say what really happened."""
    from server.services.access.audit_log import record_audit

    before = on_screen()
    if before == name:
        return True, f"The {NAMES[name]} is already on the server's screen."
    want(name)
    if before:
        until = time.monotonic() + SWITCH_WAIT
        while time.monotonic() < until and on_screen() != name:
            await asyncio.sleep(0.1)
    ok = on_screen() == name
    if ok:
        reply = f"The {NAMES[name]} is on the server's screen."
    elif before:
        reply = f"I asked the server's screen for the {NAMES[name]}, but it hasn't switched yet."
    else:
        reply = (f"The dashboard app isn't running on the server's screen, so I can't show it now. "
                 f"The {NAMES[name]} will be up when it starts.")
    record_audit("server_screen", tool="server_screen", args={"screen": name}, result=reply, risk="safe",
                 status="ok" if ok else "error", conversation_id=conversation_id)
    return ok, reply


# "pull up Luna's dashboard on the server", "show me the infra hub in server", "switch back to the infra hub".
# Speech-to-text hears "infra hub" as "infrared hub", "in for a hub", "inferhub".
_VERB = (r"(?:show|open|display|bring|pull|put|switch|change|go|get|load|launch|flip|swap|turn|give|take)"
         r"(?:\s+(?:me|us|it|that|this|(?:the|my|your)\s+(?:server|screen|monitor|display)(?:'?s)?"
         r"(?:\s+(?:screen|monitor|display))?))?"
         r"(?:\s+(?:up|back|over|on|to))*")
_WHOSE = r"(?:(?:the|your|my|a|luna'?s?|loona'?s?|lunar|own|main)\s+)*"
_INFRA = (r"(?:(?:infra(?:structure|red)?|infer|in\s*fra|in\s+for\s+a|enfra)[\s-]*"
          r"(?:hub|hop|hut|dashboard|screen|page|view|monitor(?:ing)?|map|ui|one)|infrastructure)")
_ENGINE = (r"(?:(?:ai\s+)?engine(?:'s)?(?:\s+(?:dashboard|dash\s+board|screen|page|view|monitor(?:ing)?|ui))?"
           r"|(?:ai|brain|agent|monitoring)\s+(?:dashboard|dash\s+board))")
_PLACE = (r"(?:\s+(?:up|back|now|again|please|instead|for\s+me"
          r"|(?:on|in|at|onto|into|to)\s+(?:(?:the|my|your)\s+)?"
          r"(?:server(?:'?s)?(?:\s+(?:screen|monitor|display))?|big\s+screen|screen|monitor|display)))*")
_START = (r"^\W*(?:(?:hey|ok(?:ay)?|so|and|now|alright|luna|please|can|could|would|will|you|i\s+(?:want|need)(?:\s+you)?\s+to"
          r"|let'?s|just)[\s,]+)*")
_INFRA_RE = re.compile(rf"{_START}{_VERB}\s+{_WHOSE}{_INFRA}{_PLACE}\W*$", re.IGNORECASE)
_ENGINE_RE = re.compile(rf"{_START}{_VERB}\s+{_WHOSE}{_ENGINE}{_PLACE}\W*$", re.IGNORECASE)
_OWN_RE = re.compile(rf"{_START}{_VERB}\s+(?:the\s+)?(?:luna'?s?|loona'?s?|lunar|your(?:\s+own)?)\s+"
                     rf"(?:own\s+|main\s+)?(?:dashboard|dash\s+board){_PLACE}\W*$", re.IGNORECASE)
_SERVER_DASH_RE = re.compile(rf"{_START}{_VERB}\s+(?:the\s+)?dash\s?board\s+(?:on|in|at)\s+(?:the\s+|my\s+)?server"
                             rf"{_PLACE}\W*$", re.IGNORECASE)
_ELSEWHERE_RE = re.compile(r"\b(?:here|(?:on|in)\s+(?:my|this|the)\s+(?:pc|computer|laptop|phone|ipad|desktop|tablet))\b",
                           re.IGNORECASE)


def parse(message: str) -> str | None:
    """Which dashboard the message asks to have on the server's screen, if that's all it asks."""
    text = re.sub(r"[’`]", "'", (message or "").strip())
    if not text or len(text) > 140 or _ELSEWHERE_RE.search(text):
        return None
    if _INFRA_RE.match(text):
        return INFRA
    if _OWN_RE.match(text) or _ENGINE_RE.match(text) or _SERVER_DASH_RE.match(text):
        return ENGINE
    return None


# ── Her log ──────────────────────────────────────────────────────────────────

LOG_LINES = 200
_LINE_RE = re.compile(r"^\d{4}-\d\d-\d\d (\d\d:\d\d:\d\d) \| (\w+) *\| (\S+) *\| \[[^\]]*\] ?(.*)$")
_ID_RE = re.compile(r" \[[0-9a-f-]{6,}\]$")
# The open pages asking for their data every few seconds, and this dashboard itself. Failures still show.
_POLLS_RE = re.compile(r"^(?:GET|HEAD) /(?!api/)\S* [23]\d\d |^(?:GET|POST) /api/(?:hud/|vision/(?:pc|moment)|system/(?:proactive|health)"
                       r"|engine/|knowledge/graph|memory/personality|location|calendar/|tasks/|settings|chat/(?:activity|context)|spotify/status)\S* 2\d\d ")


# Timers that run every few minutes, when all is well: each run is two lines, and they would push out everything else.
_TIMER_RE = re.compile(r'^(?:Running job|Job) "\w+ \(trigger: interval\[0:0\d:\d\d\].*(?:executed successfully|\(scheduled at .*\))$')


def _tail(path, size: int = 400_000) -> list[str]:
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - size))
            return f.read().decode("utf-8", "ignore").splitlines()[1:]       # the first is likely cut in half
    except OSError:
        return []


def log_lines() -> list[dict[str, Any]]:
    """The end of data/logs/luna.log as it is, newest last."""
    from server.core.logging import LOG_FILE

    out: list[dict[str, Any]] = []
    skip = False
    for line in _tail(LOG_FILE):
        m = _LINE_RE.match(line)
        if m is None:                                     # a traceback under the line before it
            if out and not skip and line.strip():
                out.append({**out[-1], "from": "", "text": line.rstrip()[:300]})
            continue
        at, level, name, text = m.groups()
        skip = name.startswith("chromadb.telemetry") or (name == "luna.http" and bool(_POLLS_RE.match(text))) \
            or (name.startswith("apscheduler") and level == "INFO" and bool(_TIMER_RE.match(text)))
        if not skip:
            out.append({"time": at, "level": level.lower(), "from": name.rsplit(".", 1)[-1], "text": _ID_RE.sub("", text)[:300]})
    return out[-LOG_LINES:]


# ── The parts of the engine ──────────────────────────────────────────────────

# id, name, span names, slow from (typical ms over the last hour)
_PARTS = (
    ("hearing", "Hearing", ("voice_hear",), 4000),
    ("thinking", "Thinking", ("llm_call",), 15000),
    ("memory", "Memory", ("memory_retrieve",), 2000),
    ("tools", "Tools", ("tool_call",), 15000),
    ("voice", "Voice", ("voice_speak",), 4000),
    ("search", "Meaning search", ("llm_embed",), 2000),
)


def _summary(rows: list[tuple[float, float, str, dict]], slow_ms: int, now: float) -> dict[str, Any]:
    """rows: newest first."""
    hour = [r for r in rows if now - r[0] < HOUR]
    took = [r[1] for r in hour if r[2] == "ok"]
    failed = sum(r[2] != "ok" for r in hour)
    typical = round(statistics.median(took)) if took else None
    if not hour:
        state = "idle"
    elif hour[0][2] != "ok" or failed >= max(2, len(hour) * 0.2):
        state = "error"
    elif failed or (typical or 0) > slow_ms:
        state = "warning"
    else:
        state = "ok"
    return {"state": state, "hour": len(hour), "failed_hour": failed, "day": len(rows),
            "failed_day": sum(r[2] != "ok" for r in rows), "typical_ms": typical,
            "last_at": rows[0][0] if rows else None, "last_ms": round(rows[0][1]) if rows else None}


def _spans(db, now: float) -> dict[str, list[tuple[float, float, str, dict]]]:
    from sqlalchemy import text

    out: dict[str, list] = defaultdict(list)
    rows = db.execute(text("SELECT name, start_time, latency_ms, status, attributes FROM traces "
                           "WHERE start_time > :c ORDER BY start_time DESC LIMIT 6000"), {"c": now - DAY}).fetchall()
    for name, at, ms, state, attrs in rows:
        try:
            extra = json.loads(attrs or "{}")
        except ValueError:
            extra = {}
        out[name].append((at, ms or 0.0, state or "ok", extra))
    return out


# The tree of who can use what: (agent, group, the tools in it by name or by how the name starts). First match wins.
_TREE = (
    ("coding", "Code", ("code_",)),
    ("research", "Deep research", ("web_research", "deep_research")),
    ("chat", "Music and sound", ("spotify_", "switch_audio", "get_volume", "set_volume", "mute_audio", "unmute_audio")),
    ("chat", "Her own browser", ("luna_browser_",)),
    ("chat", "Web and news", ("web_", "browse", "read_website", "open_website", "daily_news", "compare_store_prices")),
    ("chat", "Messages", ("message_contact", "open_chat", "brief_messages", "slack_")),
    ("chat", "Tasks and calendar", ("create_task", "create_event", "create_agent_task", "work_briefing")),
    ("chat", "Money", ("expenses_", "ledger_", "budget_")),
    ("chat", "Memory", ("save_memory", "forget_memory", "search_conversation", "search_past_conversations")),
    ("chat", "Library", ("search_library", "reference_search", "save_to_library", "start_recipe", "recipe_control",
                         "analyze_data", "dataset_search", "calculate")),
    ("chat", "Camera", ("room_",)),
    ("chat", "Files and skills", ("workspace_", "project_read_file", "use_skill", "list_skills", "save_skill")),
    ("chat", "Google and Microsoft", ("google_", "microsoft_")),
    ("chat", "Work tools", ("github_", "jira_", "taiga_", "enterprise_", "claude_code", "check_claude_code")),
    ("chat", "Apps and computer", ("launch_app", "close_app", "list_apps", "list_open_apps", "server_screen",
                                   "get_", "set_", "lock_screen", "turn_off_display", "sleep_system")),
)


def _tree(registry: dict, used: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    groups = [{"agent": agent, "name": name, "tools": []} for agent, name, _ in _TREE]
    other = {"agent": "chat", "name": "Other", "tools": []}
    for tool, spec in registry.items():
        where = next((g for g, (_, _, starts) in zip(groups, _TREE) if tool.startswith(starts)), other)
        t = used.get(tool, {})
        where["tools"].append({"name": tool.replace("_", " "), "ask": spec.risk.value != "safe", "calls": t.get("calls", 0),
                               "failed": t.get("failed", 0), "last_at": t.get("last_at"), "last_ok": t.get("last_ok", True)})
    return [g for g in [*groups, other] if g["tools"]]


def _tools(spans: dict) -> dict[str, Any]:
    from server.services.tool_runner.tool_registry import TOOL_REGISTRY

    used: dict[str, dict[str, Any]] = {}
    for at, ms, state, extra in spans.get("tool_call", []):
        t = used.setdefault(extra.get("tool") or "unknown",
                            {"calls": 0, "failed": 0, "ms": [], "last_at": at, "last_ok": state == "ok"})
        t["calls"] += 1
        t["failed"] += state != "ok"
        t["ms"].append(ms)
    rows = [{"name": name.replace("_", " "), "calls": t["calls"], "failed": t["failed"],
             "typical_ms": round(statistics.median(t["ms"])), "last_at": t["last_at"], "last_ok": t["last_ok"]}
            for name, t in used.items()]
    rows.sort(key=lambda r: -r["last_at"])
    return {"available": len(TOOL_REGISTRY), "ask_first": sum(t.risk.value != "safe" for t in TOOL_REGISTRY.values()),
            "calls": sum(r["calls"] for r in rows), "failed": sum(r["failed"] for r in rows), "used": rows[:12],
            "groups": _tree(TOOL_REGISTRY, used)}


_results: dict[str, dict[str, Any]] = {}


def watch_jobs(scheduler) -> None:
    """Remember how each background job's last run went."""
    from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_MISSED

    def note(event) -> None:
        error = getattr(event, "exception", None)
        missed = event.code == EVENT_JOB_MISSED
        before = _results.get(event.job_id, {})
        why = "missed its time" if missed else f"{type(error).__name__}: {error}"[:140] if error else ""
        _results[event.job_id] = {"at": time.time(), "ok": not why, "note": why, "runs": before.get("runs", 0) + 1,
                                  "failed": before.get("failed", 0) + bool(why)}

    scheduler.add_listener(note, EVENT_JOB_EXECUTED | EVENT_JOB_ERROR | EVENT_JOB_MISSED)


def _agents() -> dict[str, Any]:
    from server.services.agents.roles import ROLE_DEFINITIONS
    from server.services.hud import missions
    from server.services.scheduler.service import luna_scheduler

    jobs = []
    for job in luna_scheduler.scheduler.get_jobs() if luna_scheduler._running else []:
        ran = _results.get(job.id, {})
        jobs.append({"name": job.id.replace("_", " "), "next_at": job.next_run_time.timestamp() if job.next_run_time else None,
                     "last_at": ran.get("at"), "state": "idle" if not ran else "ok" if ran["ok"] else "error",
                     "note": ran.get("note", ""), "runs": ran.get("runs", 0), "failed": ran.get("failed", 0)})
    jobs.sort(key=lambda j: (j["state"] != "error", j["next_at"] or 9e12))
    running = [{"title": str(m.get("title") or m.get("goal") or "Mission")[:90], "state": m["status"]}
               for m in missions.list_missions() if m["status"] in ("running", "waiting")]
    return {"running": luna_scheduler._running, "jobs": jobs, "missions": running,
            "crew": [role.value for role in ROLE_DEFINITIONS]}


def _knowledge(db, now: float) -> dict[str, Any]:
    from server.models.database import Fact, FactRelationship
    from server.services.knowledge import store
    from server.services.memory_manager import selftest
    from server.services.memory_manager.trust import PENDING

    today = datetime.fromtimestamp(now, timezone.utc).replace(tzinfo=None)
    facts = [f for f in db.query(Fact).filter(Fact.is_active.is_(True), Fact.superseded_by.is_(None))
             if not (f.expires_at and f.expires_at.replace(tzinfo=None) < today)]
    kinds: dict[str, int] = defaultdict(int)
    for f in facts:
        kinds[f.category or "other"] += 1
    newest = sorted((f for f in facts if not f.is_private), key=lambda f: f.created_at or datetime.min, reverse=True)[:5]
    stats = store.stats()
    last = (selftest.history() or [{}])[-1]
    return {
        "memories": len(facts),
        "kinds": sorted(({"name": k, "count": n} for k, n in kinds.items()), key=lambda x: -x["count"]),
        "waiting": db.query(Fact).filter(Fact.trust.in_(PENDING), Fact.superseded_by.is_(None)).count(),
        "links": db.query(FactRelationship).count(),
        "documents": stats.get("documents", 0), "passages": stats.get("passages", 0), "unread": stats.get("waiting", 0),
        "recall": {"passed": last["passed"], "total": last["total"], "at": last.get("at"),
                   "missed": [t["q"] for t in last.get("tests", []) if not t["ok"]][:4]} if last.get("total") else None,
        "newest": [{"text": f.content[:120], "at": f.created_at.replace(tzinfo=timezone.utc).timestamp() if f.created_at else None}
                   for f in newest],
    }


def _mood(db) -> dict[str, Any]:
    from server.models.database import MoodEvent, PersonalityState

    state = db.query(PersonalityState).first()
    if state is None:
        return {}
    event = db.query(MoodEvent).order_by(MoodEvent.id.desc()).first()
    return {"mood": state.current_mood, "intensity": state.mood_intensity, "energy": state.energy_level,
            "cause": event.cause if event else None}


# ── Devices connected ────────────────────────────────────────────────────────

DEVICES_EVERY = 30
_devices: dict[str, Any] = {"at": 0.0, "groups": []}


def devices() -> list[dict[str, Any]]:
    """The same live readings as "what devices can you see?": network, PC screens, Spotify, camera."""
    from server.services.perception import known_devices

    if time.time() - _devices["at"] > DEVICES_EVERY:
        _devices.update(at=time.time(), groups=known_devices.read()[1])
    return _devices["groups"]


# ── What is wrong right now ──────────────────────────────────────────────────

CHECK_EVERY = 25
_checks: dict[str, Any] = {"at": 0.0, "services": []}


async def _answers(client: httpx.AsyncClient, name: str, url: str, what: str) -> dict[str, Any]:
    began = time.monotonic()
    try:
        r = await client.get(url, timeout=5)
        ok, note = r.status_code < 500, "" if r.status_code < 500 else f"answered {r.status_code}"
    except httpx.HTTPError as e:
        ok, note = False, "didn't answer in time" if isinstance(e, httpx.TimeoutException) else "can't be reached"
    return {"name": name, "what": what, "state": "ok" if ok else "error", "note": note,
            "ms": round((time.monotonic() - began) * 1000) if ok else None}


async def services() -> list[dict[str, Any]]:
    """The programs on the PC that Luna leans on, asked now and then."""
    if time.time() - _checks["at"] < CHECK_EVERY:
        return _checks["services"]
    from server.services.hud.systems import _pc

    from server.runtime.laya import supervisor as laya

    where = laya.endpoint()
    router = where[0] if where else ""
    speech = settings.tts_local_url.rstrip("/") if settings.tts_provider == "local" else ""
    async with httpx.AsyncClient() as client:
        pc, *rest = await asyncio.gather(
            _pc(client),
            *([_answers(client, "Speech", f"{speech}/health", "hears you and speaks")] if speech else []),
            *([_answers(client, "Laya", f"{router}/health", "reads feelings, guesses intent")] if router else []))
    setting_up = laya.status()
    if not router and setting_up["state"] in ("installing", "starting", "failed"):
        rest.append({"name": "Laya", "what": "reads feelings, guesses intent", "ms": None, "note": setting_up["detail"],
                     "state": "error" if setting_up["state"] == "failed" else "warning"})
    loaded = [str(m.get("name") if isinstance(m, dict) else m).split("/")[-1].split(":")[0] for m in pc.get("loaded") or []]
    gpu = {"name": "Graphics PC", "what": "runs the models", "ms": None,
           "state": {"online": "ok", "offline": "error"}.get(pc["state"], "unknown"),
           "note": pc.get("note") or (", ".join(loaded) if loaded else "no model loaded")}
    _checks.update(at=time.time(), services=[gpu, *rest])
    return _checks["services"]


def problems(parts: list[dict], checked: list[dict], agents: dict, now: float) -> list[dict[str, Any]]:
    from server.services.diagnostics import self_health

    out = [{"title": f"{s['name']}: {s['note']}", "detail": s["what"], "state": "error", "at": now, "count": 1}
           for s in checked if s["state"] == "error"]
    for p in parts:
        if p["failed_hour"]:
            out.append({"title": f"{p['name']}: {p['failed_hour']} of {p['hour']} failed in the last hour",
                        "detail": p.get("error") or "", "state": p["state"], "at": p["last_at"], "count": p["failed_hour"]})
        elif p["state"] == "warning":
            out.append({"title": f"{p['name']} is slow", "detail": f"usually {p['typical_ms'] / 1000:.1f} s in the last hour",
                        "state": "warning", "at": p["last_at"], "count": 1})
    out += [{"title": f"Background job failed: {j['name']}", "detail": j["note"], "state": "error", "at": j["last_at"],
             "count": j["failed"]} for j in agents["jobs"] if j["state"] == "error"]
    for p in self_health.problems():
        seen = [t for t in json.loads(p["recent"] or "[]") if now - t < DAY]
        fixed = (p["watch_since"] or 0) > p["last_seen"]            # a fix is live and it hasn't come back
        if seen and p["state"] != "closed" and not fixed:
            # What happens next: code bugs go to the self-fixer, the rest wait for the user.
            ticket = (f"ticket #{p['taiga_ref']}, " + ("with the self-fixer" if p["category"] == "code" else "waits on you")
                      if p["taiga_ref"] else "a ticket opens if it repeats")
            out.append({"title": p["title"], "detail": " · ".join(x for x in (p["location"], ticket) if x),
                        "state": "error" if p["category"] == "code" else "warning", "at": p["last_seen"], "count": len(seen)})
    out.sort(key=lambda p: (p["state"] != "error", -(p["at"] or 0)))
    return out[:20]


# ── All of it ────────────────────────────────────────────────────────────────

def _collect(now: float) -> dict[str, Any]:
    from server.models.database import SessionLocal

    with SessionLocal() as db:
        spans = _spans(db, now)
        parts = []
        for key, name, names, slow in _PARTS:
            rows = sorted((r for n in names for r in spans.get(n, [])), key=lambda r: -r[0])
            part = {"id": key, "name": name, **_summary(rows, slow, now)}
            bad = next((r[3] for r in rows if r[2] != "ok" and now - r[0] < HOUR), None)
            if bad:
                part["error"] = str(bad.get("error") or bad.get("failure") or bad.get("tool") or "")[:120]
            parts.append(part)
        calls = spans.get("llm_call", [])
        good = [r for r in calls if r[2] == "ok"]
        # One bar an hour for the last 24: how busy she was, and how much of it failed.
        hours = [{"calls": 0, "failed": 0} for _ in range(24)]
        for at, _ms, state, _extra in calls:
            bar = hours[23 - max(0, min(23, int((now - at) // HOUR)))]
            bar["calls"] += 1
            bar["failed"] += state != "ok"
        return {
            "parts": parts, "tools": _tools(spans), "knowledge": _knowledge(db, now), "mood": _mood(db),
            "model": {"name": _active_model().split("/")[-1].removesuffix(":latest"), "calls": len(calls),
                      "failed": len(calls) - len(good), "context": settings.llm_context_window,
                      "tokens_in": sum(r[3].get("tokens_in") or 0 for r in good),
                      "tokens_out": sum(r[3].get("tokens_out") or 0 for r in good), "hours": hours},
            "agents": _agents(), "devices": devices(), "log": log_lines(),
        }


_cache: dict[str, Any] = {"at": 0.0, "data": None}
_busy = asyncio.Lock()


async def status() -> dict[str, Any]:
    from server.services.diagnostics import self_health
    from server.services.hud.systems import _started
    from server.services.diagnostics.telemetry import tracer

    async with _busy:
        if _cache["data"] is None or time.time() - _cache["at"] > 2.5:
            await tracer.flush()
            now = time.time()
            data, checked = await asyncio.gather(asyncio.to_thread(_collect, now), services())
            wrong = await asyncio.to_thread(problems, data["parts"], checked, data["agents"], now)
            overall = "error" if any(p["state"] == "error" for p in wrong) else "warning" if wrong else "ok"
            _cache.update(at=time.time(), data={**data, "services": checked, "problems": wrong, "overall": overall,
                                                "log": [{**line, "text": self_health.redact(line["text"])} for line in data["log"]],
                                                "revision": self_health.revision()[:10], "started": _started, "at": now})
        return _cache["data"]
