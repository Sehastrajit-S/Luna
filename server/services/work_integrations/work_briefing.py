"""One briefing across the user's tools: what needs them first, then each source.

Pulls, in parallel and read-only:
  calendar  Google Calendar and Luna's own events, the next `hours`
  tasks     Luna's tasks: overdue and due within `hours`
  github    PRs waiting for your review, issues assigned to you, your open PRs
  gmail     unread mail from the last two days, grouped by sender
  slack     messages to you (when Slack is connected)
  taiga     open tickets on the Taiga board (when Taiga is connected)
  jira      open issues assigned to you (when Jira is connected)

Each source is independent: one that's down or not connected becomes a one-line
note saying how to fix it, and the rest of the briefing still comes back. The
"Needs you first" list is ranked by fixed rules, not by the model, so the same
inputs always give the same order.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

SOURCES = ("calendar", "tasks", "github", "taiga", "gmail", "slack", "jira")
SOURCE_TIMEOUT = 25
TOP_N = 7
PER_SECTION = 8

LABELS = {"calendar": "Calendar", "tasks": "Tasks", "github": "GitHub", "taiga": "Taiga", "gmail": "Gmail",
          "slack": "Slack", "jira": "Jira"}
_URGENT = {"high", "highest", "critical", "blocker", "urgent"}


@dataclass
class Item:
    title: str
    detail: str = ""
    link: str = ""
    rank: int = 50              # lower = needs attention sooner
    why: str = ""               # shown in "Needs you first"


@dataclass
class Section:
    source: str
    status: str                 # ok | off (not connected) | error
    items: list[Item] = field(default_factory=list)
    note: str = ""


# ── time helpers ──────────────────────────────────────────────────────────────

def _local_now() -> datetime:
    from server.services.hud.widgets import _local_now as now
    return now()


def _clock(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


def _parse(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat((ts or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def _ago(ts: str, now: datetime) -> str:
    dt = _parse(ts)
    if not dt:
        return ""
    mins = int((now - dt.astimezone(now.tzinfo)).total_seconds() // 60)
    if mins < 60:
        return f"{max(mins, 0)} min ago"
    if mins < 48 * 60:
        return f"{mins // 60} h ago"
    return f"{mins // 1440} days ago"


# ── sources ───────────────────────────────────────────────────────────────────

async def _calendar(db, now: datetime, hours: int) -> Section:
    from server.services.hud import widgets

    end = now + timedelta(hours=hours)
    google, status = await widgets.google_events(now - timedelta(minutes=30), end)
    local = [i for i in widgets.luna_items(db, now - timedelta(minutes=30), end) if i["kind"] == "event"] if db else []
    events = sorted(google + local, key=lambda e: e["start"])
    items = []
    for ev in events:
        start, finish = _parse(ev["start"]), _parse(ev.get("end", ""))
        if not start or (finish and finish < now):
            continue
        if ev.get("all_day"):
            items.append(Item(ev["title"], "all day", ev.get("open", ""), rank=60))
            continue
        mins = (start - now).total_seconds() / 60
        when = "now" if mins <= 0 else f"{_clock(start)} (in {int(mins)} min)" if mins < 120 else _clock(start)
        if start.date() != now.date():
            when = start.strftime("%a ") + _clock(start)
        detail = when + (f" · {ev['location']}" if ev.get("location") else "")
        link = ev.get("link") or ev.get("open", "")
        rank, why = (5, "meeting soon") if mins < 120 else (40, "")
        items.append(Item(ev["title"], detail, link, rank, why))
    if status == "off" and not local:
        return Section("calendar", "off", note="Google Calendar isn't connected to Luna.")
    if status in ("reconnect", "error") and not items:
        return Section("calendar", "error", note="Google sign-in expired or was revoked. Reconnect Google: open "
                                                  "http://127.0.0.1:8899/api/integrations/workspace/google/oauth/start "
                                                  "on this computer.")
    note = "" if status == "ok" else "Google Calendar unavailable; showing Luna's own events only."
    return Section("calendar", "ok", items, note)


def _tasks(db, now: datetime, hours: int) -> Section:
    if db is None:
        return Section("tasks", "off", note="No database.")
    from server.models.database import Task
    from server.services.hud.widgets import _to_local, _utc_naive

    horizon = _utc_naive(now + timedelta(hours=hours))
    rows = (db.query(Task).filter(Task.completed == False, Task.due_date != None, Task.due_date < horizon)  # noqa: E711,E712
            .order_by(Task.due_date.asc()).limit(30).all())
    items = []
    for t in rows:
        due = _to_local(t.due_date)
        high = (t.priority or "") == "high"
        if due < now:
            days = (now.date() - due.date()).days
            items.append(Item(t.title, f"overdue{f' by {days} days' if days > 1 else ''} (was due {due:%a} {_clock(due)})",
                              rank=8 if high else 12, why="overdue"))
        else:
            items.append(Item(t.title, f"due {_clock(due) if due.date() == now.date() else due.strftime('%a ') + _clock(due)}",
                              rank=15 if high else 30, why="due soon" if high else ""))
    return Section("tasks", "ok", items)


async def _tasks_async(db, now: datetime, hours: int) -> Section:
    # Inline, not in a thread: the request's DB session must stay on this thread. It's one indexed query.
    return _tasks(db, now, hours)


async def _github(now: datetime) -> Section:
    from server.config import reload_settings
    from server.plugins.github import client as github

    reload_settings()
    if not github.is_connected():
        return Section("github", "off", note="Connect GitHub in Settings → Integrations.")
    queries = (
        ("is:open is:pr review-requested:@me archived:false", 10, "review requested"),
        ("is:open is:issue assignee:@me archived:false", 20, "assigned to you"),
        ("is:open is:pr author:@me archived:false", 35, "your PR"),
    )
    try:
        results = await asyncio.gather(*(github.search_issues(q, PER_SECTION) for q, _, _ in queries))
    except github.GitHubError as exc:
        return Section("github", "error", note=str(exc))
    items, seen = [], set()
    for (_, rank, why), found in zip(queries, results):
        for it in found:
            if it["url"] in seen:
                continue
            seen.add(it["url"])
            kind = "PR" if it["is_pr"] else "issue"
            draft = " · draft" if it.get("draft") else ""
            items.append(Item(f"{it['repo']}#{it['number']} {it['title']}",
                              f"{why} · {kind}{draft} · updated {_ago(it['updated'], now)}", it["url"],
                              rank + (10 if it.get("draft") else 0), why if rank < 35 else ""))
    return Section("github", "ok", items)


async def _gmail() -> Section:
    from server.services.channels.messages_brief import brief_gmail

    brief = await brief_gmail()
    if not brief.ok:
        status = "off" if "isn't connected" in (brief.note or "") else "error"
        return Section("gmail", status, note=brief.note)
    items = [Item(it.sender, f"{it.count} unread · {it.preview}" if it.count > 1 else it.preview,
                  rank=45, why="") for it in brief.items]
    return Section("gmail", "ok", items, note=brief.note)


async def _slack(now: datetime, hours: int) -> Section:
    from server.services.work_integrations import slack

    if not slack.is_configured():
        return Section("slack", "off", note="Slack isn't connected (no slack_user_token).")
    since = (now - timedelta(hours=max(hours, 24))).date().isoformat()
    try:
        found = await slack.search_messages(f"to:me after:{since}", 10)
    except Exception as exc:  # noqa: BLE001 — Slack errors are plain RuntimeErrors with Slack's error code
        msg = str(exc)
        if "not_allowed_token_type" in msg:
            msg = "Slack search needs a user token (xoxp-…) in slack_user_token, not a bot token."
        return Section("slack", "error", note=msg)
    items = [Item(f"#{m['channel']}" if m.get("channel") else "Direct message",
                  f"{m.get('user', '')}: {' '.join((m.get('text') or '').split())[:140]}", m.get("permalink", ""),
                  rank=25, why="message to you") for m in found]
    return Section("slack", "ok", items)


async def _taiga(now: datetime) -> Section:
    from server.services.work_integrations import taiga

    if not taiga.is_configured():
        return Section("taiga", "off", note="Taiga isn't connected (taiga_base_url, taiga_username, taiga_password).")
    try:
        found = await taiga.open_items(max_results=25)
    except taiga.TaigaError as exc:                 # its messages already say what to fix
        return Section("taiga", "error", note=str(exc))
    items = []
    for it in found:
        level = next((v for v in (it.get("priority"), it.get("severity")) if (v or "").lower() in _URGENT), "")
        why = "blocked" if it.get("blocked") else f"{level.lower()} priority" if level else ""
        extra = [it.get("status") or "", "blocked" if it.get("blocked") else "", level.lower(),
                 f"updated {_ago(it.get('updated', ''), now)}" if it.get("updated") else ""]
        items.append(Item(f"#{it['ref']} {it['subject']}", " · ".join(e for e in extra if e), it.get("url", ""),
                          rank=13 if it.get("blocked") else 16 if level else 34, why=why))
    items = await _self_health_items() + items
    return Section("taiga", "ok", items)


# Luna's own problems (server/services/diagnostics/self_health.py) that wait on the user.
_SELF_HEALTH_WAITING = {
    "fix ready": (12, "Luna's fix is ready: approve to deploy"),
    "needs you": (14, "Luna can't fix this herself"),
    "fix failed": (15, "Luna's self-fix failed"),
}


async def _self_health_items() -> list[Item]:
    from server.config import settings
    from server.services.work_integrations import taiga

    project = settings.self_health_project
    if not (settings.self_health_enabled and project) or project == taiga.default_project():
        return []
    try:
        found = await taiga.open_items(project, max_results=25)
    except Exception:  # noqa: BLE001 — the main Taiga section already reports connection problems
        return []
    items = []
    for it in found:
        rank, why = _SELF_HEALTH_WAITING.get((it.get("status") or "").lower(), (0, ""))
        if rank:
            items.append(Item(f"Luna #{it['ref']} {it['subject']}", f"self-health · {it['status']}",
                              it.get("url", ""), rank=rank, why=why))
    return items


async def _jira() -> Section:
    from server.services.work_integrations import jira

    if not jira.is_configured():
        return Section("jira", "off", note="Jira isn't connected (jira_base_url, jira_email, jira_api_token).")
    try:
        issues = await jira.search_issues(
            "assignee = currentUser() AND statusCategory != Done ORDER BY priority DESC, updated DESC", PER_SECTION)
    except Exception as exc:  # noqa: BLE001 — jira.py raises httpx errors; show the reason
        return Section("jira", "error", note=f"Jira request failed: {exc}")
    items = []
    for n, issue in enumerate(issues):
        priority = (issue.get("priority") or "").lower()
        urgent = priority in ("highest", "high", "blocker", "critical")
        items.append(Item(f"{issue['key']} {issue['summary']}",
                          f"{issue.get('status', '')}{f' · {priority}' if priority else ''}", issue.get("url", ""),
                          rank=(14 if urgent else 32) + n, why=f"{priority} priority" if urgent else ""))
    return Section("jira", "ok", items)


# ── assembling ────────────────────────────────────────────────────────────────

async def _guard(source: str, coro) -> Section:
    try:
        return await asyncio.wait_for(coro, SOURCE_TIMEOUT)
    except asyncio.TimeoutError:
        return Section(source, "error", note=f"{LABELS[source]} didn't answer within {SOURCE_TIMEOUT}s.")
    except Exception as exc:  # noqa: BLE001 — one broken source must not sink the briefing
        logger.warning("work_briefing %s failed: %s", source, exc)
        reason = " ".join(str(exc).split())
        return Section(source, "error", note=f"{LABELS[source]} failed: "
                                              f"{reason[:160] + '…' if len(reason) > 160 else reason}")


def _line(item: Item, source: str | None = None) -> str:
    title = f"[{item.title}]({item.link})" if item.link else item.title
    prefix = f"{LABELS[source]}: " if source else ""
    return f"- {prefix}{title}" + (f" — {item.detail}" if item.detail else "")


def render(sections: list[Section], now: datetime, hours: int) -> str:
    ranked = needs_first(sections)
    out = [f"Briefing for {now:%A %B} {now.day}, {_clock(now)} — next {hours} h"]
    if ranked:
        out += ["", "**Needs you first**"] + [_line(it, src) + f" ({it.why})" for it, src in ranked]
    else:
        out += ["", "**Needs you first**: nothing urgent from the connected sources."]
    for s in sections:
        if s.status != "ok" or not s.items:
            continue
        shown = sorted(s.items, key=lambda i: i.rank)[:PER_SECTION]
        more = f"\n  …and {len(s.items) - len(shown)} more" if len(s.items) > len(shown) else ""
        note = f" — {s.note}" if s.note else ""
        out += ["", f"**{LABELS[s.source]}** ({len(s.items)}){note}"] + [_line(i) for i in shown]
        out[-1] += more
    status = []
    for s in sections:
        if s.status == "ok":
            status.append(f"{LABELS[s.source]} ✓" + ("" if s.items else " (nothing)"))
        else:
            status.append(f"{LABELS[s.source]} {'not connected' if s.status == 'off' else 'unavailable'}: {s.note}")
    connected = [st for st in status if "✓" in st]
    if connected:
        out += ["", "Sources: " + " · ".join(connected)]
    problems = [st for st in status if "✓" not in st]
    if problems:
        out += ([] if connected else [""]) + ["Not included:"] + [f"- {p}" for p in problems]
    return "\n".join(out)


async def work_briefing(db, sources: list[str] | None = None, hours: int = 24) -> str:
    hours = max(1, min(int(hours or 24), 168))
    sections, now = await collect(db, sources, hours)
    return render(sections, now, hours)


def needs_first(sections: list[Section], limit: int = TOP_N) -> list[tuple[Item, str]]:
    """The "Needs you first" list: (item, source), most pressing first."""
    ranked = sorted(((it, s.source) for s in sections if s.status == "ok" for it in s.items if it.why),
                    key=lambda p: p[0].rank)
    return ranked[:limit]


async def collect(db, sources: list[str] | None = None, hours: int = 24) -> tuple[list[Section], datetime]:
    wanted = [s for s in (sources or SOURCES) if s in SOURCES] or list(SOURCES)
    now = _local_now()
    makers = {
        "calendar": lambda: _calendar(db, now, hours),
        "tasks": lambda: _tasks_async(db, now, hours),
        "github": lambda: _github(now),
        "taiga": lambda: _taiga(now),
        "gmail": _gmail,
        "slack": lambda: _slack(now, hours),
        "jira": _jira,
    }
    sections = await asyncio.gather(*(_guard(s, makers[s]()) for s in wanted))
    return list(sections), now
