"""Read-only ClearML client: signs in and lists jobs. It never starts, stops or edits one."""

from datetime import datetime, timezone

import httpx

from server.plugins.definition import PluginError

STATUS = {"in_progress": "running", "queued": "queued", "completed": "done", "published": "done", "closed": "done", "failed": "failed", "stopped": "stopped"}
FIELDS = ["id", "name", "status", "started", "completed", "runtime.progress"]

_tokens: dict[tuple, str] = {}


def _key(saved: dict) -> tuple:
    return saved["server"], saved["access_key"], saved["secret_key"]


async def _login(client: httpx.AsyncClient, saved: dict) -> str:
    response = await client.post("/auth.login", auth=(saved["access_key"], saved["secret_key"]), json={})
    if response.status_code in (400, 401, 403):
        raise PluginError("ClearML didn't accept that key. Check the access key and secret key.")
    response.raise_for_status()
    token = (response.json().get("data") or {}).get("token")
    if not isinstance(token, str) or not token:
        raise PluginError("That address didn't answer like a ClearML API server.")
    _tokens.clear()
    _tokens[_key(saved)] = token
    return token


async def _call(saved: dict, endpoint: str, payload: dict) -> dict:
    async with httpx.AsyncClient(base_url=saved["server"].rstrip("/"), timeout=10) as client:
        cached = _tokens.get(_key(saved))
        token = cached or await _login(client, saved)
        response = await client.post(f"/{endpoint}", headers={"Authorization": f"Bearer {token}"}, json=payload)
        if response.status_code == 401 and cached:   # the token ran out
            token = await _login(client, saved)
            response = await client.post(f"/{endpoint}", headers={"Authorization": f"Bearer {token}"}, json=payload)
        response.raise_for_status()
        return response.json().get("data") or {}


async def account_name(saved: dict) -> str:
    _tokens.pop(_key(saved), None)   # a new key is always checked
    user = (await _call(saved, "users.get_current_user", {})).get("user") or {}
    return str(user.get("name") or "ClearML")


def _when(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _item(task: dict) -> dict:
    status = STATUS.get(task.get("status"), "other")
    try:
        percent = min(100, max(0, int(float((task.get("runtime") or {}).get("progress")))))
    except (TypeError, ValueError):
        percent = None
    start, end = _when(task.get("started")), _when(task.get("completed")) or datetime.now(timezone.utc)
    return {
        "id": task["id"], "title": task.get("name") or "Job", "status": status,
        "percent": percent if status == "running" else None,
        "minutes": max(0, int((end - start).total_seconds() // 60)) if start else None,
    }


async def jobs_card(saved: dict) -> dict:
    data = await _call(saved, "tasks.get_all_ex", {"page": 0, "page_size": 20, "order_by": ["-last_update"], "only_fields": FIELDS})
    items = [_item(task) for task in data.get("tasks") or [] if task.get("id")]
    return {"title": "Training jobs", "items": sorted(items, key=lambda item: item["status"] != "running")}
