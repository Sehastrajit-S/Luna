"""Luna's self-health: notice her own failures, file them on Taiga, and hand code bugs to the fixer.

Capture (cheap, never raises):
  - every ERROR log record from Luna's own loggers, uvicorn and the scheduler (log handler)
  - every exception a tool raises (tool_runner/executor.py calls capture_exception)

Each failure gets a fingerprint (exception type + normalised message + the innermost frame in
Luna's code), so repeats are counted instead of filed again. Occurrences live in
data/self_health.db with a redacted sample: traceback, the request's recent log lines, context.

Report (an asyncio task on the main loop, every REPORT_EVERY seconds):
  - files a detailed issue in the Taiga project `self_health_project` once a problem crosses
    its threshold, already sorted:
        code bug        -> "Ready for fix"  (the server's fixer runs Claude Code on it)
        outside the code -> "Needs you"     (Ollama down, sign-in revoked, disk full, ...)
        unclear          -> "New"           (move it to "Ready for fix" to send it to Claude Code)
  - keeps the report current (count, last seen) and comments when it keeps happening
  - reopens a "Done" or "Watching" issue when the problem comes back after a fix
  - closes "Needs you" issues that stopped happening, and "Watching" ones that stayed
    quiet for WATCH_HOURS after a fix was deployed
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import sqlite3
import threading
import time
import traceback
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from server.config import BASE_DIR, DATA_DIR, settings

log = logging.getLogger(__name__)

DB_PATH = DATA_DIR / "self_health.db"
REVISION_FILE = BASE_DIR / "server" / ".revision"   # written by the self-fix deploy
REPORT_EVERY = 120
WATCH_HOURS = 24
RESOLVE_EXTERNAL_HOURS = 24
COMMENT_EVERY_HOURS = 6
WINDOW_HOURS = 24
MAX_RECENT = 60
LOG_RING = 600

# Loggers whose ERROR records count as Luna's own problems. Everything else (chromadb telemetry,
# library chatter) is ignored, and so is this module, so reporting can never feed itself.
WATCHED_LOGGERS = ("server", "luna", "uvicorn.error", "apscheduler", "__main__")
IGNORED_LOGGERS = ("server.services.diagnostics.self_health", "luna.stdout", "luna.stderr")

STATUS_FOR = {"code": "Ready for fix", "external": "Needs you", "unknown": "New"}
CLOSED = {"done", "won't fix"}


# ── classification ───────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Outside:
    pattern: re.Pattern
    advice: str


def _o(rx: str, advice: str) -> Outside:
    return Outside(re.compile(rx, re.IGNORECASE), advice)


# Ordered: the first match explains the problem. These are causes outside Luna's code, so they
# go to the user ("Needs you"), never to Claude Code.
OUTSIDE = [
    _o(r"invalid_grant|token (has been )?(expired|revoked)|sign-?in (has )?expired|reconnect google",
       "A sign-in expired or was revoked. Reconnect it (see docs/connectors.md)."),
    _o(r"suspended", "An account behind one of Luna's tokens is suspended. Replace that token."),
    _o(r"not configured|isn't connected|is not connected|not set in \.env|no [a-z_]*token\b",
       "A connector isn't set up. Add its keys to the server's .env (docs/connectors.md), or ignore."),
    _o(r"no space left|disk (is )?full|database or disk is full", "A disk is full. Free space on the server."),
    _o(r"rate.?limit|too many requests|\b429\b|quota", "An outside service is rate-limiting Luna; it usually passes."),
    _o(r"11434|ollama|bad gateway|gateway time-?out|\b50[234]\b",
       "Ollama on the RTX PC didn't answer. Is the PC on and the on-demand proxy running?"),
    _o(r"\b(401|403)\b|unauthori[sz]ed|forbidden|invalid api key|bad credentials|authentication failed",
       "Credentials were rejected. Check the token or password for that service."),
    _o(r"connection refused|connect(ion)? ?error|connecttimeout|readtimeout|timed out|timeout|"
       r"name or service not known|temporary failure in name resolution|network is unreachable|"
       r"remoteprotocolerror|server disconnected|connection reset",
       "A service or the network wasn't reachable. Usually temporary; check it if this keeps happening."),
]

CODE_TYPES = {
    "AttributeError", "KeyError", "TypeError", "ValueError", "IndexError", "NameError", "UnboundLocalError",
    "ImportError", "ModuleNotFoundError", "AssertionError", "ZeroDivisionError", "RecursionError",
    "NotImplementedError", "StopIteration", "LookupError", "UnicodeDecodeError", "UnicodeEncodeError",
    "JSONDecodeError", "ValidationError", "IntegrityError", "ProgrammingError", "InvalidRequestError",
    "DetachedInstanceError", "StatementError", "OperationalError",
}


def classify(exc_type: str, message: str, has_luna_frame: bool) -> tuple[str, str]:
    """(category, advice). category: code | external | unknown."""
    text = f"{exc_type}: {message}"
    for o in OUTSIDE:
        if o.pattern.search(text):
            return "external", o.advice
    if exc_type in CODE_TYPES or (exc_type and has_luna_frame):
        return "code", "Looks like a bug in Luna's code."
    return "unknown", "Not sure whether this is a code bug. Move it to 'Ready for fix' to send it to Claude Code."


# ── redaction & fingerprints ─────────────────────────────────────────────────

_SECRET_RX = [
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}"), r"\1[redacted]"),
    (re.compile(r"\b(xox[abposr]-|ghp_|gho_|ghs_|github_pat_|sk-|sk_|AIza|ya29\.)[A-Za-z0-9._-]{6,}"), "[redacted-token]"),
    (re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key|authorization|refresh_token|access_token)"
                r"(\"?\s*[:=]\s*\"?)[^\s\"',}&]+"), r"\1\2[redacted]"),
    (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"), "[email]"),
    (re.compile(r"\b[A-Za-z0-9_-]{40,}\b"), "[redacted-long]"),
]


def _secret_values() -> list[str]:
    values = []
    for name in type(settings).model_fields:
        if re.search(r"token|secret|password|api_key|key$", name):
            v = getattr(settings, name, "")
            if isinstance(v, str) and len(v) >= 6:
                values.append(v)
    return values


def redact(text: str) -> str:
    if not text:
        return ""
    for value in _secret_values():
        text = text.replace(value, "[redacted]")
    for rx, sub in _SECRET_RX:
        text = rx.sub(sub, text)
    return text


_NORMALISE = [
    (re.compile(r"0x[0-9a-fA-F]+"), "0x?"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"), "<uuid>"),
    (re.compile(r"'[^']{0,200}'|\"[^\"]{0,200}\""), "<str>"),
    (re.compile(r"\d+(\.\d+)?"), "<n>"),
    (re.compile(r"\s+"), " "),
]


def normalise(message: str) -> str:
    m = (message or "")[:500]
    for rx, sub in _NORMALISE:
        m = rx.sub(sub, m)
    return m.strip()


def _luna_frames(tb) -> list[traceback.FrameSummary]:
    frames = traceback.extract_tb(tb) if tb else []
    return [f for f in frames if "/server/" in f.filename.replace("\\", "/") and "/site-packages/" not in f.filename]


def _rel(path: str) -> str:
    p = path.replace("\\", "/")
    return p[p.rfind("/server/") + 1:] if "/server/" in p else p


def fingerprint(kind: str, exc_type: str, message: str, where: str) -> str:
    raw = f"{kind}|{exc_type}|{normalise(message)}|{where}"
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


# ── storage ──────────────────────────────────────────────────────────────────

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None
_ring: deque[tuple[float, str, str]] = deque(maxlen=LOG_RING)     # (time, request_id, line)


def _db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=5)
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("""CREATE TABLE IF NOT EXISTS problems (
            fp TEXT PRIMARY KEY, kind TEXT, source TEXT, category TEXT, advice TEXT, exc_type TEXT,
            title TEXT, location TEXT, count INTEGER, first_seen REAL, last_seen REAL, recent TEXT,
            sample TEXT, taiga_ref INTEGER, reported_count INTEGER DEFAULT 0, last_comment REAL DEFAULT 0,
            watch_since REAL DEFAULT 0, state TEXT DEFAULT 'open')""")
        _conn.commit()
    return _conn


def reset_for_tests(path: Path | None = None) -> None:
    global _conn, DB_PATH
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn = None
        if path is not None:
            DB_PATH = path
        _ring.clear()


def _row(fp: str) -> dict[str, Any] | None:
    cur = _db().execute("SELECT * FROM problems WHERE fp = ?", (fp,))
    r = cur.fetchone()
    return dict(zip([c[0] for c in cur.description], r)) if r else None


def problems() -> list[dict[str, Any]]:
    with _lock:
        cur = _db().execute("SELECT * FROM problems ORDER BY last_seen DESC")
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


def _update(fp: str, **fields: Any) -> None:
    with _lock:
        sets = ", ".join(f"{k} = ?" for k in fields)
        _db().execute(f"UPDATE problems SET {sets} WHERE fp = ?", (*fields.values(), fp))
        _db().commit()


def revision() -> str:
    try:
        return REVISION_FILE.read_text(encoding="utf-8").strip()[:40] or "unknown"
    except OSError:
        return "unknown"


# ── capture ──────────────────────────────────────────────────────────────────

def _record(kind: str, source: str, exc_type: str, message: str, tb_text: str, where: str,
            has_frame: bool, context: dict[str, Any], request_id: str = "") -> str | None:
    if not settings.self_health_enabled:
        return None
    message = redact(message)
    category, advice = classify(exc_type, message, has_frame)
    fp = fingerprint(kind, exc_type, message, where)
    now = time.time()
    log_tail = [line for t, rid, line in list(_ring) if (request_id and rid == request_id) or now - t < 30][-40:]
    sample = {
        "message": message[:2000],
        "traceback": redact(tb_text)[-6000:],
        "context": {k: redact(str(v))[:300] for k, v in (context or {}).items()},
        "log_tail": [redact(line)[:400] for line in log_tail],
        "request_id": request_id,
        "revision": revision(),
        "at": now,
    }
    title = f"{exc_type}: {message}" if exc_type else message
    title = re.sub(r"\s+", " ", title)[:140]
    with _lock:
        row = _row(fp)
        if row is None:
            _db().execute(
                "INSERT INTO problems (fp, kind, source, category, advice, exc_type, title, location, count, "
                "first_seen, last_seen, recent, sample) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (fp, kind, source, category, advice, exc_type, title, where, 1, now, now, json.dumps([now]),
                 json.dumps(sample)))
        else:
            recent = [t for t in json.loads(row["recent"] or "[]") if now - t < WINDOW_HOURS * 3600][-MAX_RECENT + 1:]
            recent.append(now)
            _db().execute("UPDATE problems SET count = count + 1, last_seen = ?, recent = ?, sample = ? WHERE fp = ?",
                          (now, json.dumps(recent), json.dumps(sample), fp))
        _db().commit()
    return fp


def capture_exception(exc: BaseException, *, kind: str, source: str, context: dict[str, Any] | None = None,
                      request_id: str = "") -> str | None:
    """Record an exception Luna caught. Never raises."""
    try:
        frames = _luna_frames(exc.__traceback__)
        inner = frames[-1] if frames else None
        where = f"{_rel(inner.filename)}:{inner.name}" if inner else ""
        tb_text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        if inner:
            context = {**(context or {}), "location": f"{_rel(inner.filename)}:{inner.lineno} in {inner.name}()"}
        return _record(kind, source, type(exc).__name__, str(exc), tb_text, where, bool(frames), context or {},
                       request_id or _current_request_id())
    except Exception:  # noqa: BLE001 — self-health must never break the thing it watches
        return None


def report_problem(title: str, details: str, *, source: str, context: dict[str, Any] | None = None) -> str | None:
    """Report something Luna found wrong with herself that isn't an exception (a recall test that failed).
    Filed as soon as the next report runs, as "unclear" (New): the user decides whether it goes to the fixer."""
    try:
        return _record("selftest", source, "", title, details, f"selftest:{source}", False, context or {})
    except Exception:  # noqa: BLE001 — never raises
        return None


def _current_request_id() -> str:
    try:
        from server.core.logging import request_id_var
        rid = request_id_var.get("-")
        return "" if rid in ("", "-") else rid
    except Exception:  # noqa: BLE001
        return ""


class Handler(logging.Handler):
    """Keeps a ring of recent log lines (for context) and records ERROR+ records as problems."""

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            name = record.name
            if name.startswith(IGNORED_LOGGERS) or not name.startswith(WATCHED_LOGGERS):
                return
            rid = _current_request_id()
            msg = record.getMessage()
            _ring.append((record.created, rid,
                          f"{datetime.fromtimestamp(record.created):%H:%M:%S} {record.levelname} {name}: {msg[:300]}"))
            if record.levelno < logging.ERROR:
                return
            kind = "http" if name.startswith("uvicorn") else "job" if name.startswith("apscheduler") else "log"
            if record.exc_info and record.exc_info[1] is not None:
                exc = record.exc_info[1]
                capture_exception(exc, kind=kind, source=name, context={"logged_as": msg[:300]}, request_id=rid)
            else:
                where = f"{record.pathname and _rel(record.pathname)}:{record.funcName}"
                _record(kind, name, "", msg, "", where, False,
                        {"location": f"{_rel(record.pathname)}:{record.lineno} in {record.funcName}()"}, rid)
        except Exception:  # noqa: BLE001
            pass


_handler: Handler | None = None


def install() -> None:
    """Attach the log handler to the root logger (idempotent)."""
    global _handler
    if _handler is None:
        _handler = Handler()
        logging.getLogger().addHandler(_handler)


# ── reporting ────────────────────────────────────────────────────────────────

def due(row: dict[str, Any], now: float | None = None) -> bool:
    """Has this problem crossed the line for a ticket?"""
    now = now or time.time()
    recent = [t for t in json.loads(row["recent"] or "[]") if now - t < WINDOW_HOURS * 3600]
    if row["kind"] == "selftest":
        return True                                            # a failed self-test is already a conclusion
    if row["category"] == "code":
        return row["kind"] == "http" or len(recent) >= 2       # crashes at once; others when they repeat
    return len(recent) >= 3


def _when(ts: float) -> str:
    if not ts:
        return "—"
    from server.services.hud.widgets import _tz
    return datetime.fromtimestamp(ts, _tz()).strftime("%b %d %I:%M %p %Z").replace(" 0", " ")


def severity(row: dict[str, Any]) -> tuple[str, str]:
    """(Taiga severity, priority)."""
    recent = len(json.loads(row["recent"] or "[]"))
    if recent >= 20:
        return "Critical", "High"
    if row["kind"] == "http" or row["source"].startswith(("server.services.chat_pipeline", "server.services.agent_loop")):
        return "Important", "High"
    return "Normal", "Normal"


def _area(row: dict[str, Any]) -> str:
    if row["kind"] == "tool":
        return row["source"]
    loc = row["location"] or row["source"]
    m = re.match(r"server/(?:services/)?([a-z_]+)", loc)
    return m.group(1) if m else (row["source"].split(".")[-1] or "luna")


def describe(row: dict[str, Any]) -> str:
    s = json.loads(row["sample"] or "{}")
    recent = [t for t in json.loads(row["recent"] or "[]") if time.time() - t < WINDOW_HOURS * 3600]
    route = {"code": "**Code bug** → sent to Claude Code on the server (status *Ready for fix*). You approve the fix "
                     "before it's deployed.",
             "external": "**Outside Luna's code** → needs you (status *Needs you*). Claude Code isn't used for these.",
             "unknown": "**Unclear** → left in *New*. Move it to *Ready for fix* to send it to Claude Code, or "
                        "*Won't fix*."}[row["category"]]
    kind = {"tool": f"tool `{row['source']}` raised an exception", "http": "a web request crashed (HTTP 500)",
            "job": "a background job failed", "log": f"logged as an error by `{row['source']}`",
            "selftest": f"Luna's own self-test `{row['source']}` failed"}.get(row["kind"], row["kind"])
    ctx = s.get("context") or {}
    lines = [
        f"**What happened:** {kind}.",
        f"**Where:** `{ctx.get('location') or row['location'] or row['source']}`",
        f"**How often:** {row['count']} time(s) in total, {len(recent)} in the last {WINDOW_HOURS} h · "
        f"first {_when(row['first_seen'])} · last {_when(row['last_seen'])}",
        f"**Classified as:** {route}",
        f"**Luna version:** `{s.get('revision', 'unknown')}`",
        f"**Fingerprint:** `{row['fp']}`",
        "",
        "### Error",
        "```",
        (s.get("message") or row["title"])[:1500],
        "```",
    ]
    if row["category"] != "code":
        lines += ["", f"### What to do\n{row['advice']}"]
    if s.get("traceback"):
        head = "### Details" if row["kind"] == "selftest" else "### Traceback (secrets removed)"
        lines += ["", head, "```", s["traceback"][-4500:], "```"]
    extra = {k: v for k, v in ctx.items() if k != "location"}
    if extra:
        lines += ["", "### Context"] + [f"- **{k}:** `{v}`" for k, v in extra.items()]
    if s.get("log_tail"):
        lines += ["", "### Log lines around the failure", "```", *s["log_tail"][-30:], "```"]
    lines += ["", "---", "_Filed automatically by Luna's self-health monitor. It updates this report when the "
                         "problem repeats, reopens it if it comes back after a fix, and closes it when it stops._"]
    return "\n".join(lines)


async def _file(row: dict[str, Any], project: str) -> None:
    from server.services.work_integrations import taiga
    sev, prio = severity(row)
    title = f"[{_area(row)}] {row['title']}"[:200]
    tags = ["self-health", row["category"], f"kind:{row['kind']}", f"area:{_area(row)}"]
    if row["category"] == "code":
        tags.append("auto-fix")
    out = await taiga.create_issue(title, describe(row), project, tags=tags, status=STATUS_FOR[row["category"]],
                                   severity=sev, priority=prio, issue_type="Bug")
    _update(row["fp"], taiga_ref=out["ref"], reported_count=row["count"], last_comment=time.time(), state="filed")
    log.info("self-health: filed #%s for %s (%s)", out["ref"], row["fp"], row["category"])


async def _follow_up(row: dict[str, Any], status: str | None, project: str) -> None:
    """A filed problem happened again: update the report; reopen it if it came back after a fix."""
    from server.services.work_integrations import taiga
    ref, now = row["taiga_ref"], time.time()
    new = row["count"] - (row["reported_count"] or 0)
    st = (status or "").lower()
    if st in ("done", "watching"):
        back_to = STATUS_FOR[row["category"]]
        why = "after the fix was deployed" if st == "watching" else "after it was marked Done"
        await taiga.add_comment(ref, f"It's back {why}: {new} new occurrence(s), last at {_when(row['last_seen'])}. "
                                     f"Moved to *{back_to}*. The report above has the latest traceback.", project)
        await taiga.set_status(ref, back_to, project)
        _update(row["fp"], watch_since=0, state="filed")
    elif st == "won't fix":
        pass                                            # you decided; just keep the counts current
    elif now - (row["last_comment"] or 0) >= COMMENT_EVERY_HOURS * 3600:
        await taiga.add_comment(ref, f"Happened {new} more time(s) (total {row['count']}), last at "
                                     f"{_when(row['last_seen'])}.", project)
        _update(row["fp"], last_comment=now)
    await taiga.update_issue(ref, project, description=describe(row))
    _update(row["fp"], reported_count=row["count"])


async def _settle(row: dict[str, Any], status: str, project: str) -> None:
    """Close problems that stopped: fixed ones after WATCH_HOURS quiet, outside ones after they stop."""
    from server.services.work_integrations import taiga
    now, st = time.time(), status.lower()
    if st == "watching":
        if not row["watch_since"]:
            _update(row["fp"], watch_since=now)
        elif now - row["watch_since"] >= WATCH_HOURS * 3600 and row["last_seen"] < row["watch_since"]:
            await taiga.add_comment(row["taiga_ref"], f"No recurrence in {WATCH_HOURS} h since the fix went live. "
                                                      "Closing.", project)
            await taiga.set_status(row["taiga_ref"], "Done", project)
            _update(row["fp"], state="closed", watch_since=0)
    elif st == "needs you" and row["category"] == "external" and now - row["last_seen"] >= RESOLVE_EXTERNAL_HOURS * 3600:
        await taiga.add_comment(row["taiga_ref"], f"Hasn't happened since {_when(row['last_seen'])} "
                                                  f"({RESOLVE_EXTERNAL_HOURS} h). Closing; it reopens if it returns.",
                                project)
        await taiga.set_status(row["taiga_ref"], "Done", project)
        _update(row["fp"], state="closed")


async def report_once() -> dict[str, int]:
    """One reporting pass. Returns counts of what it did (for tests and logs)."""
    from server.services.work_integrations import taiga
    done = {"filed": 0, "updated": 0, "settled": 0}
    project = settings.self_health_project
    if not (settings.self_health_enabled and project and taiga.is_configured()):
        return done
    rows = problems()
    statuses: dict[int, str] = {}
    if any(r["taiga_ref"] for r in rows):
        for item in await taiga.open_items(project, max_results=100):
            if item["kind"] == "issue":
                statuses[item["ref"]] = item["status"]
    for row in rows:
        try:
            if not row["taiga_ref"]:
                if due(row):
                    await _file(row, project)
                    done["filed"] += 1
                continue
            status = statuses.get(row["taiga_ref"])
            if status is None:                              # closed on the board
                if row["count"] > (row["reported_count"] or 0):
                    item = await taiga.get_item(row["taiga_ref"], project)
                    await _follow_up(row, item["status"], project)
                    done["updated"] += 1
                continue
            if row["count"] > (row["reported_count"] or 0):
                await _follow_up(row, status, project)
                done["updated"] += 1
            else:
                before = row["state"]
                await _settle(row, status, project)
                if _row(row["fp"])["state"] != before:
                    done["settled"] += 1
        except Exception as exc:  # noqa: BLE001 — try the others; this one is retried next pass
            log.warning("self-health: reporting %s failed: %s", row["fp"], exc)
    return done


async def run_forever() -> None:
    await asyncio.sleep(30)                             # let startup noise settle
    while True:
        try:
            done = await report_once()
            if any(done.values()):
                log.info("self-health pass: %s", done)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("self-health pass failed: %s", exc)
        await asyncio.sleep(REPORT_EVERY)
