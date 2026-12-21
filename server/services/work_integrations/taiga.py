"""Taiga (self-hosted, open source) client: Luna's local issue tracker.

Taiga runs on this PC in Docker (see docs/taiga.md) at http://127.0.0.1:9000.
Luna signs in with a Taiga user's name and password from .env and keeps the
session token in memory only; it is never written to disk or logged.

Reads:  search_items, get_item, list_statuses
Writes: add_comment, set_status, create_issue  (risky: the tool layer asks first)

Every call is audited with the provider, action, target and outcome. Errors
say which of these went wrong: not configured, sign-in failed, missing
permission, not found, rate limited, or Taiga itself failing.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

import httpx
from pydantic import BaseModel

from server.config import reload_settings, settings

logger = logging.getLogger("luna.taiga")

TIMEOUT = httpx.Timeout(15.0)
TOKEN_TTL_SECONDS = 20 * 60          # sign in again well before Taiga's token expires
_REF_RE = re.compile(r"^(?:(?P<slug>[\w-]+)#|#)?(?P<ref>\d+)$")   # 12, #12, slug#12


# ── Errors ────────────────────────────────────────────────────────────────────

class TaigaError(RuntimeError):
    kind = "upstream"


class TaigaNotConfiguredError(TaigaError):
    kind = "not_configured"


class TaigaAuthError(TaigaError):
    kind = "auth"


class TaigaPermissionError(TaigaError):
    kind = "missing_permission"


class TaigaNotFoundError(TaigaError):
    kind = "not_found"


class TaigaRateLimitError(TaigaError):
    kind = "rate_limited"


# ── Models ────────────────────────────────────────────────────────────────────

class TaigaComment(BaseModel):
    author: str
    created: str
    text: str


class TaigaItem(BaseModel):
    kind: str                       # issue | story | task
    ref: int
    project: str                    # project slug
    subject: str
    status: str = ""
    assignee: str = ""
    updated: str = ""
    description: str = ""
    url: str = ""
    comments: list[TaigaComment] = []


_KINDS = {
    # kind: (API collection, history key, resolver key, web path)
    "issue": ("issues", "issue", "issue", "issue"),
    "story": ("userstories", "userstory", "us", "us"),
    "task": ("tasks", "task", "task", "task"),
}


# ── Session ───────────────────────────────────────────────────────────────────

_session: dict[str, Any] = {"token": "", "at": 0.0}
_session_lock = asyncio.Lock()


def _base_url() -> str:
    reload_settings()
    return (settings.taiga_base_url or "").rstrip("/")


def _web_url() -> str:
    """Where people open Taiga: links must work from a phone even when Luna talks to Taiga on 127.0.0.1."""
    return (settings.taiga_public_url or "").rstrip("/") or _base_url()


def is_configured() -> bool:
    return bool(_base_url() and settings.taiga_username and settings.taiga_password)


def default_project() -> str:
    return (settings.taiga_project or "").strip()


def _raise_for(response: httpx.Response, what: str) -> None:
    code = response.status_code
    if code < 400:
        return
    detail = ""
    try:
        body = response.json()
        detail = str(body.get("_error_message") or body.get("detail") or "")[:200]
    except ValueError:
        pass
    suffix = f": {detail}" if detail else ""
    if code == 401:
        raise TaigaAuthError(f"Taiga rejected Luna's sign-in while trying to {what}{suffix}")
    if code == 403:
        raise TaigaPermissionError(f"The Taiga user can't {what} (no permission in that project){suffix}")
    if code == 404:
        raise TaigaNotFoundError(f"Taiga couldn't find it while trying to {what}{suffix}")
    if code == 429:
        raise TaigaRateLimitError("Taiga is rate limiting Luna; try again in a minute.")
    raise TaigaError(f"Taiga failed to {what} (HTTP {code}){suffix}")


async def _login(client: httpx.AsyncClient) -> str:
    if not is_configured():
        raise TaigaNotConfiguredError(
            "Taiga isn't set up. Set taiga_base_url, taiga_username and taiga_password in .env.")
    try:
        r = await client.post(f"{_base_url()}/api/v1/auth", json={
            "type": "normal", "username": settings.taiga_username, "password": settings.taiga_password})
    except httpx.HTTPError as e:
        raise TaigaError(f"Can't reach Taiga at {_base_url()} ({type(e).__name__}). Is it running?") from e
    if r.status_code in (400, 401):
        raise TaigaAuthError("Taiga sign-in failed: check taiga_username and taiga_password.")
    _raise_for(r, "sign in")
    token = r.json().get("auth_token", "")
    if not token:
        raise TaigaAuthError("Taiga sign-in returned no token.")
    return token


async def _token(client: httpx.AsyncClient, *, fresh: bool = False) -> str:
    async with _session_lock:
        if fresh or not _session["token"] or time.time() - _session["at"] > TOKEN_TTL_SECONDS:
            _session["token"] = await _login(client)
            _session["at"] = time.time()
        return _session["token"]


async def _request(client: httpx.AsyncClient, method: str, path: str, what: str, **kwargs) -> Any:
    """One API call; signs in again once if the token was revoked or expired."""
    for attempt in (0, 1):
        token = await _token(client, fresh=attempt == 1)
        headers = {"Authorization": f"Bearer {token}", "x-disable-pagination": "True"}
        try:
            r = await client.request(method, f"{_base_url()}/api/v1{path}", headers=headers, **kwargs)
        except httpx.HTTPError as e:
            raise TaigaError(f"Can't reach Taiga at {_base_url()} ({type(e).__name__}). Is it running?") from e
        if r.status_code == 401 and attempt == 0:
            continue
        _raise_for(r, what)
        return r.json() if r.content else {}
    raise TaigaAuthError("Taiga rejected Luna's sign-in.")


def _audit(action: str, target: dict[str, Any], status: str, error: str = "") -> None:
    try:
        from server.services.access.audit_log import record_audit
        record_audit("taiga", tool=action, args=target, status=status, result=error[:300] or None,
                     risk="risky" if action in ("add_comment", "set_status", "create_issue") else "safe")
    except Exception as e:      # auditing must not break the call
        logger.warning("Could not audit Taiga %s: %s", action, e)


async def _audited(action: str, target: dict[str, Any], run):
    try:
        result = await run()
    except TaigaError as e:
        _audit(action, target, "error", f"{e.kind}: {e}")
        raise
    _audit(action, target, "ok")
    return result


# ── Helpers ───────────────────────────────────────────────────────────────────

def parse_ref(ref: str | int, project: str = "") -> tuple[str, int]:
    """'#12', '12' or 'my-project#12' -> (project slug, 12)."""
    text = str(ref).strip().replace(" ", "")
    match = _REF_RE.match(text)
    if not match:
        raise TaigaNotFoundError(f"'{ref}' isn't a Taiga reference; use a number like #12.")
    slug = match.group("slug") or project or default_project()
    if not slug:
        raise TaigaNotConfiguredError("Which Taiga project? Pass project or set taiga_project in .env.")
    return slug, int(match.group("ref"))


async def _project(client: httpx.AsyncClient, slug: str) -> dict[str, Any]:
    return await _request(client, "GET", "/projects/by_slug", f"open project '{slug}'", params={"slug": slug})


def _name(user: Any) -> str:
    if isinstance(user, dict):
        return user.get("full_name_display") or user.get("username") or ""
    return ""


def _item(kind: str, slug: str, raw: dict[str, Any]) -> TaigaItem:
    status = raw.get("status_extra_info") or {}
    web = _KINDS[kind][3]
    return TaigaItem(
        kind=kind, ref=int(raw.get("ref") or 0), project=slug,
        subject=raw.get("subject", ""), status=status.get("name", ""),
        assignee=_name(raw.get("assigned_to_extra_info")),
        updated=raw.get("modified_date", ""), description=(raw.get("description") or "")[:4000],
        url=f"{_web_url()}/project/{slug}/{web}/{raw.get('ref')}",
    )


async def _resolve(client: httpx.AsyncClient, slug: str, ref: int) -> tuple[str, int]:
    """(kind, internal id) of the item with this ref, whatever its type."""
    found = await _request(client, "GET", "/resolver", f"find #{ref} in '{slug}'",
                           params={"project": slug, "ref": ref})
    for kind, (_, _, key, _) in _KINDS.items():
        if found.get(key):
            return kind, int(found[key])
    raise TaigaNotFoundError(f"No issue, story or task #{ref} in Taiga project '{slug}'.")


# ── Reads ─────────────────────────────────────────────────────────────────────

async def search_items(text: str, project: str = "", max_results: int = 5) -> list[dict[str, Any]]:
    """Issues, stories and tasks in a project that match the text, newest first."""
    slug = project or default_project()
    if not slug:
        raise TaigaNotConfiguredError("Which Taiga project? Pass project or set taiga_project in .env.")
    limit = max(1, min(int(max_results or 5), 25))

    async def run():
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            proj = await _project(client, slug)
            found = await _request(client, "GET", "/search", f"search '{slug}'",
                                   params={"project": proj["id"], "text": text})
        items = [_item(kind, slug, raw)
                 for kind in ("issue", "story", "task")
                 for raw in (found.get(_KINDS[kind][0]) or [])]
        items.sort(key=lambda i: i.updated, reverse=True)
        return [i.model_dump(exclude={"comments"}) for i in items[:limit]]

    return await _audited("search", {"project": slug, "text": text[:120]}, run)


async def open_items(project: str = "", max_results: int = 20) -> list[dict[str, Any]]:
    """Open issues, stories and tasks in a project, with priority/severity names and the blocked flag."""
    slug = project or default_project()
    if not slug:
        raise TaigaNotConfiguredError("Which Taiga project? Pass project or set taiga_project in .env.")
    limit = max(1, min(int(max_results or 20), 100))

    async def run():
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            proj = await _project(client, slug)
            names = {key: {p["id"]: p["name"] for p in proj.get(key) or []} for key in ("priorities", "severities")}
            items = []
            for kind in ("issue", "story", "task"):
                raws = await _request(client, "GET", f"/{_KINDS[kind][0]}", f"list open {kind}s in '{slug}'",
                                      params={"project": proj["id"], "status__is_closed": "false"})
                for raw in raws or []:
                    item = _item(kind, slug, raw).model_dump(exclude={"comments", "description"})
                    item["priority"] = names["priorities"].get(raw.get("priority"), "")
                    item["severity"] = names["severities"].get(raw.get("severity"), "")
                    item["blocked"] = bool(raw.get("is_blocked"))
                    items.append(item)
        items.sort(key=lambda i: i["updated"], reverse=True)
        return items[:limit]

    return await _audited("list_open", {"project": slug}, run)


async def get_item(ref: str | int, project: str = "") -> dict[str, Any]:
    """One issue, story or task by its #ref, with its last five comments."""
    slug, number = parse_ref(ref, project)

    async def run():
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            kind, item_id = await _resolve(client, slug, number)
            collection, history_key, _, _ = _KINDS[kind]
            raw = await _request(client, "GET", f"/{collection}/{item_id}", f"read #{number}")
            history = await _request(client, "GET", f"/history/{history_key}/{item_id}",
                                     f"read comments on #{number}")
        item = _item(kind, slug, raw)
        comments = [h for h in (history or []) if (h.get("comment") or "").strip() and not h.get("delete_comment_date")]
        item.comments = [TaigaComment(author=_name(h.get("user")), created=h.get("created_at", ""),
                                      text=h["comment"][:2000]) for h in comments[-5:]]
        return item.model_dump()

    return await _audited("get_item", {"project": slug, "ref": number}, run)


async def list_statuses(project: str = "", kind: str = "issue") -> list[str]:
    slug = project or default_project()
    endpoint = {"issue": "issue-statuses", "story": "userstory-statuses", "task": "task-statuses"}[kind]
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        proj = await _project(client, slug)
        statuses = await _request(client, "GET", f"/{endpoint}", "list statuses", params={"project": proj["id"]})
    return [s["name"] for s in sorted(statuses, key=lambda s: s.get("order", 0))]


# ── Writes (the tool layer asks the owner first) ──────────────────────────────

async def _patch(client: httpx.AsyncClient, slug: str, number: int, changes: dict[str, Any], what: str):
    kind, item_id = await _resolve(client, slug, number)
    collection = _KINDS[kind][0]
    current = await _request(client, "GET", f"/{collection}/{item_id}", f"read #{number}")
    # Taiga rejects edits without the current version (optimistic locking).
    raw = await _request(client, "PATCH", f"/{collection}/{item_id}", what,
                         json={**changes, "version": current.get("version")})
    return kind, raw


async def add_comment(ref: str | int, text: str, project: str = "") -> dict[str, Any]:
    slug, number = parse_ref(ref, project)
    if not (text or "").strip():
        raise TaigaError("The comment is empty.")

    async def run():
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            kind, raw = await _patch(client, slug, number, {"comment": text.strip()[:10000]},
                                     f"comment on #{number}")
        return {"ok": True, "ref": number, "url": _item(kind, slug, raw).url}

    return await _audited("add_comment", {"project": slug, "ref": number}, run)


async def set_status(ref: str | int, status: str, project: str = "") -> dict[str, Any]:
    slug, number = parse_ref(ref, project)

    async def run():
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            kind, item_id = await _resolve(client, slug, number)
            proj = await _project(client, slug)
            endpoint = {"issue": "issue-statuses", "story": "userstory-statuses", "task": "task-statuses"}[kind]
            statuses = await _request(client, "GET", f"/{endpoint}", "list statuses", params={"project": proj["id"]})
            match = next((s for s in statuses if s["name"].lower() == status.strip().lower()), None)
            if match is None:
                names = ", ".join(s["name"] for s in statuses)
                raise TaigaNotFoundError(f"No status '{status}' in '{slug}'. Choose one of: {names}.")
            kind, raw = await _patch(client, slug, number, {"status": match["id"]}, f"move #{number} to {status}")
        return {"ok": True, "ref": number, "status": match["name"], "url": _item(kind, slug, raw).url}

    return await _audited("set_status", {"project": slug, "ref": number, "status": status}, run)


def _named(proj: dict[str, Any], key: str, name: str) -> int | None:
    """Id of a project's status/priority/severity/type by its name (case-insensitive), or None."""
    want = (name or "").strip().lower()
    return next((o["id"] for o in proj.get(key) or [] if o.get("name", "").lower() == want), None) if want else None


async def create_issue(subject: str, description: str = "", project: str = "", *, tags: list[str] | None = None,
                       status: str = "", priority: str = "", severity: str = "", issue_type: str = "") -> dict[str, Any]:
    """Create an issue. Status/priority/severity/type are names from the project; unknown names are ignored."""
    slug = project or default_project()
    if not (subject or "").strip():
        raise TaigaError("An issue needs a subject.")

    async def run():
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            proj = await _project(client, slug)
            body: dict[str, Any] = {"project": proj["id"], "subject": subject.strip()[:500],
                                    "description": description[:10000]}
            if tags:
                body["tags"] = [t[:50] for t in tags][:10]
            for field, key, name in (("status", "issue_statuses", status), ("priority", "priorities", priority),
                                     ("severity", "severities", severity), ("type", "issue_types", issue_type)):
                found = _named(proj, key, name)
                if found is not None:
                    body[field] = found
            raw = await _request(client, "POST", "/issues", f"create an issue in '{slug}'", json=body)
        item = _item("issue", slug, raw)
        return {"ok": True, "ref": item.ref, "url": item.url}

    return await _audited("create_issue", {"project": slug, "subject": subject[:120]}, run)


async def update_issue(ref: str | int, project: str = "", *, description: str | None = None,
                       subject: str | None = None) -> dict[str, Any]:
    """Replace an issue's description and/or subject (used to keep a self-health report current)."""
    slug, number = parse_ref(ref, project)
    changes: dict[str, Any] = {}
    if description is not None:
        changes["description"] = description[:10000]
    if subject is not None:
        changes["subject"] = subject.strip()[:500]
    if not changes:
        raise TaigaError("Nothing to change.")

    async def run():
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            kind, raw = await _patch(client, slug, number, changes, f"update #{number}")
        return {"ok": True, "ref": number, "url": _item(kind, slug, raw).url}

    return await _audited("update_issue", {"project": slug, "ref": number}, run)


def error_payload(e: Exception) -> dict[str, str]:
    """A tool result the model can act on, without stack traces or secrets."""
    kind = getattr(e, "kind", "upstream")
    return {"error": kind, "message": str(e)}
