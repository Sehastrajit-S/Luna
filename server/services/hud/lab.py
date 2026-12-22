"""The Lab: projects and fixes, Tony's-workshop style.

- Luna's self-fix tickets (Taiga luna-self-health) with what each one waits on and the
  buttons that move it: approve a fix, send it to Claude Code, or drop it.
- "Ask Claude Code": a change you describe becomes a ticket in Ready for fix; the
  server's self-fix worker (deploy/selffix/fixer.py) runs Claude Code on it and posts
  the diff for your approval, as it does for bugs Luna finds herself.
- Open work from Taiga, Jira and GitHub.
"""
from __future__ import annotations

import asyncio
from typing import Any

from server.config import settings

# What each self-fix status means on the page, and which buttons it gets.
STAGES = {
    "new": ("Unclear whether it's code", ["Ready for fix", "Won't fix"]),
    "needs you": ("Needs you: not a code problem", ["Ready for fix", "Won't fix"]),
    "ready for fix": ("Queued for Claude Code", []),
    "fixing": ("Claude Code is working on it", []),
    "fix ready": ("Fix ready: review and approve", ["Approved", "Ready for fix", "Won't fix"]),
    "approved": ("Approved: deploying soon", []),
    "deploying": ("Deploying", []),
    "watching": ("Live: watching for 24 h", []),
    "fix failed": ("Fix failed", ["Ready for fix", "Won't fix"]),
}
ACTION_LABELS = {"Approved": "Approve & deploy", "Ready for fix": "Send to Claude Code", "Won't fix": "Won't fix"}
WAITING_ON_YOU = {"fix ready", "needs you", "fix failed", "new"}


def _project() -> str:
    return settings.self_health_project


async def _guard(coro, seconds: float = 20):
    try:
        return await asyncio.wait_for(coro, seconds), ""
    except Exception as exc:  # noqa: BLE001 — one broken source mustn't blank the page
        return None, " ".join(str(exc).split())[:200]


async def lab() -> dict[str, Any]:
    from server.plugins.github import client as github
    from server.services.work_integrations import jira, taiga

    out: dict[str, Any] = {"self_fix": [], "work": [], "github": [], "notes": {}}
    if not taiga.is_configured():
        out["notes"]["taiga"] = "Taiga isn't connected."
        return out
    own, err = await _guard(taiga.open_items(_project(), max_results=50))
    if err:
        out["notes"]["self_fix"] = err
    for it in own or []:
        status = (it.get("status") or "").lower()
        meaning, actions = STAGES.get(status, (it.get("status") or "", []))
        subject = it["subject"] or ""
        request = subject.lower().startswith("[request]")   # asked for in the Lab, not a bug Luna found
        out["self_fix"].append({
            "ref": it["ref"], "subject": subject[len("[request]"):].strip() if request else subject, "request": request,
            "status": it.get("status"), "meaning": meaning,
            "waiting_on_you": status in WAITING_ON_YOU, "url": it.get("url", ""), "updated": it.get("updated", ""),
            "actions": [{"status": a, "label": ACTION_LABELS[a]} for a in actions],
        })
    order = ["fix ready", "needs you", "fix failed", "new", "fixing", "ready for fix", "approved", "deploying", "watching"]
    out["self_fix"].sort(key=lambda t: order.index(t["status"].lower()) if t["status"].lower() in order else 99)

    if taiga.default_project() and taiga.default_project() != _project():
        work, err = await _guard(taiga.open_items(max_results=12))
        if err:
            out["notes"]["taiga"] = err
        out["work"] += [{"source": "Taiga", "title": f"#{w['ref']} {w['subject']}", "detail": w.get("status", ""),
                         "url": w.get("url", ""), "blocked": bool(w.get("blocked"))} for w in work or []]
    if jira.is_configured():
        issues, err = await _guard(jira.search_issues(
            "assignee = currentUser() AND statusCategory != Done ORDER BY priority DESC, updated DESC", 8))
        if err:
            out["notes"]["jira"] = err
        out["work"] += [{"source": "Jira", "title": f"{i.get('key', '')} {i.get('summary', '')}".strip(),
                         "detail": i.get("status", ""), "url": i.get("url", ""), "blocked": False} for i in issues or []]
    if github.is_connected():
        found, err = await _guard(github.search_issues("is:open is:pr author:@me", 8))
        if err:
            out["notes"]["github"] = err
        out["github"] = [{"title": g.get("title", ""), "detail": g.get("repo", ""), "url": g.get("url", "")}
                         for g in found or []]
    return out


async def move(ref: int, status: str) -> dict[str, Any]:
    """Move a self-fix ticket. Only the moves the page offers are allowed."""
    from server.services.work_integrations import taiga

    if status not in ACTION_LABELS:
        raise ValueError(f"Not a Lab action: {status}")
    item = await taiga.get_item(ref, _project())
    allowed = STAGES.get((item.get("status") or "").lower(), ("", []))[1]
    if status not in allowed:
        raise ValueError(f"#{ref} is '{item.get('status')}'; it can't go to '{status}' from there.")
    note = {"Approved": "Approved from Luna's Lab.",
            "Ready for fix": "Sent to Claude Code from Luna's Lab.",
            "Won't fix": "Dropped from Luna's Lab."}[status]
    await taiga.add_comment(ref, note, _project())
    return await taiga.set_status(ref, status, _project())


async def ask_claude_code(text: str) -> dict[str, Any]:
    """A change you want: filed straight into Ready for fix for the server's Claude Code worker."""
    from server.services.work_integrations import taiga

    text = (text or "").strip()
    if len(text) < 8:
        raise ValueError("Describe the change in a sentence or two.")
    subject = "[request] " + " ".join(text.split())[:120]
    description = ("**Requested by the owner from Luna's Lab.**\n\n"
                   f"{text}\n\n"
                   "---\nThis is a change request, not a crash report: make the change, add or update tests, "
                   "and keep it small. Only `server/` and `tests/` can change.")
    return await taiga.create_issue(subject, description, _project(), tags=["request", "auto-fix"],
                                    status="Ready for fix", issue_type="Enhancement")
