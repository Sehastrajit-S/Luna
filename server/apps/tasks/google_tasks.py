"""The user's Google Tasks, for Home's My day: open tasks from every list, and checking one off.

Google gives a task's due *day* only (the time in its timestamp is always midnight UTC and means nothing),
so it is passed on as a plain date.
"""
from __future__ import annotations

import asyncio
import re
import time

from server.services.access.audit_log import record_audit
from server.services.workspace_integrations.base import GOOGLE_BASES, WorkspaceIntegrationError, _request

_BASE = GOOGLE_BASES["tasks"]
_KEEP_SECONDS = 60
_ID = re.compile(r"^[A-Za-z0-9_\-:=]{1,200}$")
_cache: tuple[float, list[dict]] | None = None


def error_kind(error: WorkspaceIntegrationError) -> str:
    text = str(error).lower()
    if "not configured" in text:
        return "not_configured"
    if "expired" in text or "revoked" in text:
        return "expired_token"
    if "api error 403" in text:
        return "rate_limited" if "ratelimit" in text.replace(" ", "") or "quota" in text else "missing_scope"
    if "api error 429" in text:
        return "rate_limited"
    if "api error 404" in text:
        return "not_found"
    return "upstream"


async def _pages(url: str, params: dict) -> list[dict]:
    items: list[dict] = []
    page = None
    for _ in range(10):
        data = await _request("GET", url, "google", params={**params, "pageToken": page})
        items += data.get("items") or []
        page = data.get("nextPageToken")
        if not page:
            break
    return items


async def open_tasks(fresh: bool = False) -> list[dict]:
    """Every open task: {id, list_id, list_name, title, due (YYYY-MM-DD or None)}."""
    global _cache
    if not fresh and _cache and time.monotonic() - _cache[0] < _KEEP_SECONDS:
        return _cache[1]
    try:
        lists = await _pages(f"{_BASE}/users/@me/lists", {"maxResults": 100})
        found = await asyncio.gather(*(
            _pages(f"{_BASE}/lists/{l['id']}/tasks", {"maxResults": 100, "showCompleted": "false"}) for l in lists))
    except WorkspaceIntegrationError as e:
        record_audit("google_tasks.list", status="error", args={"provider": "google"}, result=error_kind(e))
        raise
    tasks = [{"id": t["id"], "list_id": l["id"], "list_name": l.get("title") or "", "title": t["title"].strip(),
              "due": (t.get("due") or "")[:10] or None}
             for l, items in zip(lists, found) for t in items
             if (t.get("title") or "").strip() and t.get("status") != "completed"]
    record_audit("google_tasks.list", args={"provider": "google"}, result=f"{len(tasks)} open in {len(lists)} lists")
    _cache = (time.monotonic(), tasks)
    return tasks


async def complete(list_id: str, task_id: str) -> None:
    """Check a task off in Google."""
    global _cache
    if not _ID.match(list_id) or not _ID.match(task_id):
        raise ValueError("That isn't a Google task.")
    target = {"provider": "google", "list_id": list_id, "task_id": task_id}
    try:
        await _request("PATCH", f"{_BASE}/lists/{list_id}/tasks/{task_id}", "google", json_body={"status": "completed"})
    except WorkspaceIntegrationError as e:
        record_audit("google_tasks.complete", status="error", args=target, result=error_kind(e))
        raise
    _cache = None
    record_audit("google_tasks.complete", args=target, result="completed")
