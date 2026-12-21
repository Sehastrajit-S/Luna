"""Missions: goals Luna works on in the background ("research X and draft the email").

A mission runs Luna's normal chat pipeline (same tools, memory and permissions) through a
loopback call, as the Telegram/Discord bridge does, but the phone doesn't have to stay on
the page: steps are recorded as they happen, and a notification says when it's done or
needs your OK. Risky actions still wait for approval (Missions page or the chat), and are
declined if nobody answers in time (agent_confirm_timeout_s).

Runs one at a time (one GPU); the rest wait in line. Stored in data/missions.json.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from typing import Any

from server.config import DATA_DIR, settings

log = logging.getLogger(__name__)

STORE = DATA_DIR / "missions.json"
KEEP = 40
MAX_STEPS = 60
READ_TIMEOUT = 30 * 60
PROMPT = ("Mission (work on it on your own, then report): {goal}\n\n"
          "Use your tools as needed and finish the whole job if you can. End with a short report: what you "
          "did, the result, and anything that still needs me.")

_missions: list[dict[str, Any]] | None = None
_tasks: dict[str, asyncio.Task] = {}
_line = asyncio.Lock()


def _load() -> list[dict[str, Any]]:
    global _missions
    if _missions is None:
        try:
            _missions = json.loads(STORE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _missions = []
        for m in _missions:                       # a restart interrupts whatever was running
            if m["status"] in ("queued", "running", "waiting"):
                m["status"], m["error"] = "failed", "Luna restarted while this was running."
                m["finished"] = m.get("finished") or time.time()
    return _missions


def _save() -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_load()[:KEEP], indent=1), encoding="utf-8")
    tmp.replace(STORE)


def _public(m: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in m.items() if not k.startswith("_")}


def list_missions() -> list[dict[str, Any]]:
    return [_public(m) for m in _load()]


def get(mission_id: str) -> dict[str, Any] | None:
    return next((m for m in _load() if m["id"] == mission_id), None)


def start(goal: str) -> dict[str, Any]:
    goal = " ".join((goal or "").split())
    if not goal:
        raise ValueError("Say what the mission is.")
    m = {"id": uuid.uuid4().hex[:10], "goal": goal[:600], "status": "queued", "created": time.time(),
         "started": None, "finished": None, "steps": [], "result": "", "error": "", "confirm": None,
         "conversation_id": None}
    _load().insert(0, m)
    del _load()[KEEP:]
    _save()
    _tasks[m["id"]] = asyncio.create_task(_run(m))
    return _public(m)


def cancel(mission_id: str) -> bool:
    m = get(mission_id)
    task = _tasks.get(mission_id)
    if not m or m["status"] not in ("queued", "running", "waiting"):
        return False
    if task:
        task.cancel()
    m.update(status="cancelled", finished=time.time(), confirm=None)
    _save()
    return True


def _label(name: str, args: dict) -> str:
    """A short human description of a tool call: name plus its main argument."""
    main = next((str(args[k]) for k in ("query", "q", "url", "title", "subject", "text", "message", "file", "path",
                                          "goal", "ref") if args.get(k)), "")
    pretty = name.replace("_", " ")
    return f"{pretty}: {main[:90]}" if main else pretty


def _step(m: dict[str, Any], **step: Any) -> None:
    step["at"] = time.time()
    m["steps"].append(step)
    del m["steps"][:-MAX_STEPS]


def _notify(text: str) -> None:
    try:
        from server.services.scheduler import proactive_bus
        proactive_bus.push(text)
    except Exception:  # noqa: BLE001
        log.debug("mission notification failed", exc_info=True)


async def _run(m: dict[str, Any]) -> None:
    try:
        async with _line:
            if m["status"] == "cancelled":
                return
            m.update(status="running", started=time.time())
            _save()
            await _stream(m)
        if m["status"] == "running":
            m.update(status="done", finished=time.time(), confirm=None)
            _notify(f"Mission done: {m['goal'][:80]}")
    except asyncio.CancelledError:
        m.update(status="cancelled", finished=time.time(), confirm=None)
    except Exception as exc:  # noqa: BLE001
        log.warning("mission %s failed: %s", m["id"], exc)
        m.update(status="failed", finished=time.time(), error=str(exc)[:400], confirm=None)
        _notify(f"Mission failed: {m['goal'][:80]}")
    finally:
        _tasks.pop(m["id"], None)
        _save()


async def _stream(m: dict[str, Any]) -> None:
    import httpx
    from server.services.persistence.settings_store import local_api_token

    url = f"http://127.0.0.1:{settings.port}/api/chat/stream?cli=true"
    payload = {"message": PROMPT.format(goal=m["goal"]), "standalone": True}
    parts: list[str] = []
    calls: dict[str, dict] = {}
    timeout = httpx.Timeout(connect=10.0, read=READ_TIMEOUT, write=30.0, pool=5.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("POST", url, json=payload, headers={"X-Luna-Token": local_api_token()}) as resp:
            if resp.status_code != 200:
                raise RuntimeError(f"Luna's chat answered {resp.status_code}")
            async for line in resp.aiter_lines():
                if not line.startswith("data: "):
                    continue
                try:
                    ev = json.loads(line[6:])
                except ValueError:
                    continue
                kind = ev.get("type")
                if ev.get("conversation_id") and not m["conversation_id"]:
                    m["conversation_id"] = int(ev["conversation_id"])
                if kind == "tool_call":
                    args = ev.get("args") if isinstance(ev.get("args"), dict) else {}
                    step = {"kind": "tool", "tool": ev.get("tool") or ev.get("name") or "tool",
                            "label": _label(str(ev.get("tool") or ev.get("name") or "tool"), args), "state": "running"}
                    _step(m, **step)
                    calls[str(ev.get("call_id") or ev.get("id") or len(calls))] = m["steps"][-1]
                elif kind == "tool_result":
                    key = str(ev.get("call_id") or ev.get("id") or "")
                    step = calls.get(key) or next((s for s in reversed(m["steps"]) if s.get("state") == "running"), None)
                    if step:
                        step["state"] = "ok" if ev.get("ok", True) else "error"
                        step["summary"] = re.sub(r"\s+", " ", str(ev.get("summary") or ""))[:160]
                elif kind == "confirmation_required":
                    m.update(status="waiting", confirm={"id": ev.get("confirm_id"), "message": ev.get("message", "")})
                    _step(m, kind="confirm", label=str(ev.get("message") or "Needs your OK"), state="waiting")
                    _notify(f"Mission needs your OK: {ev.get('message') or m['goal'][:60]}")
                elif kind == "confirmation_resolved":
                    ok = bool(ev.get("approved"))
                    for s in reversed(m["steps"]):
                        if s["kind"] == "confirm" and s["state"] == "waiting":
                            s["state"] = "ok" if ok else "declined"
                            break
                    m.update(status="running", confirm=None)
                elif kind in ("message_part", "message_delta"):
                    if kind == "message_delta":       # a live draft replaces what came before
                        parts[:] = [str(ev.get("content") or "")]
                    else:
                        parts.append(str(ev.get("content") or ""))
                    m["result"] = _clean("".join(parts))
                elif kind == "error":
                    raise RuntimeError(str(ev.get("message") or ev.get("error") or "the chat pipeline failed"))
                _save()
    final = _saved_reply(m["conversation_id"])
    if final:
        m["result"] = final
    if not m["result"]:
        m["result"] = "Finished, but Luna didn't write a report."


def _saved_reply(conversation_id: int | None) -> str:
    """The reply as Luna saved it: streamed text arrives as tokens or parts depending on the route."""
    if not conversation_id:
        return ""
    from server.models.database import Message, SessionLocal
    with SessionLocal() as db:
        row = (db.query(Message).filter(Message.conversation_id == conversation_id, Message.role == "assistant")
               .order_by(Message.id.desc()).first())
        return _clean(row.content) if row else ""


def _clean(text: str) -> str:
    return re.sub(r"<!--[\s\S]*?-->", "", text).strip()
