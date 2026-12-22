"""One guest agent per approved sender: their own history, their own notes, sandboxed tools.

A guest is someone the owner approved with a pairing code (pairing.py).
Each guest has a folder, DATA_DIR/channel_agents/<channel>_<hash>/, holding:
  history.json   the last MAX_HISTORY messages
  notes.md       what the agent chose to remember about them (MAX_NOTES chars)
  meta.json      channel, display name, created time

Guests never see the owner's memory, conversations, skills or accounts, and
every tool call goes through server/services/access/sandbox.py and the audit log.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

from server.config import DATA_DIR
from server.services.access import sandbox

logger = logging.getLogger("luna.channel_agents")

AGENTS_DIR = DATA_DIR / "channel_agents"
MAX_HISTORY = 30
MAX_NOTES = 3000
MAX_TOOL_ROUNDS = 4
_locks: dict[str, asyncio.Lock] = {}


def agent_dir(key: str) -> Path:
    channel, _, user = key.partition(":")
    safe_channel = re.sub(r"[^a-z0-9]", "", channel.lower())[:20] or "channel"
    return AGENTS_DIR / f"{safe_channel}_{hashlib.sha256(user.encode()).hexdigest()[:16]}"


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load_history(key: str) -> list[dict]:
    data = _read_json(agent_dir(key) / "history.json", [])
    return [m for m in data if isinstance(m, dict) and m.get("role") in ("user", "assistant")][-MAX_HISTORY:]


def load_notes(key: str) -> str:
    try:
        return (agent_dir(key) / "notes.md").read_text(encoding="utf-8")[:MAX_NOTES]
    except OSError:
        return ""


def _save(key: str, display: str, history: list[dict]) -> None:
    folder = agent_dir(key)
    folder.mkdir(parents=True, exist_ok=True)
    meta = folder / "meta.json"
    if not meta.exists():
        meta.write_text(json.dumps({"key": key, "display": display, "created": time.time()}), encoding="utf-8")
    (folder / "history.json").write_text(json.dumps(history[-MAX_HISTORY:], ensure_ascii=False), encoding="utf-8")


def add_note(key: str, note: str) -> str:
    note = " ".join((note or "").split())[:300]
    if not note:
        return "Nothing to remember."
    folder = agent_dir(key)
    folder.mkdir(parents=True, exist_ok=True)
    lines = [line for line in load_notes(key).splitlines() if line.strip()]
    if f"- {note}" in lines:
        return "Already noted."
    lines.append(f"- {note}")
    while lines and len("\n".join(lines)) > MAX_NOTES:      # oldest notes go first
        lines.pop(0)
    (folder / "notes.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return "Noted."


def forget(key: str) -> None:
    shutil.rmtree(agent_dir(key), ignore_errors=True)


def _system_prompt(channel: str, display: str, notes: str, docker: bool) -> str:
    tools = "web_search, read_page, remember" + (", run_python (isolated, no internet)" if docker else "")
    notes_block = f"\nWhat you've noted about them before:\n{notes}\n" if notes.strip() else ""
    return (
        f"You are Luna, a personal assistant. You're talking with {display} on {channel}. "
        "They are a guest your owner approved, not your owner.\n"
        f"Current time: {datetime.now().strftime('%A, %B %d, %Y at %I:%M %p')}.\n"
        f"{notes_block}\n"
        "You know nothing about your owner's private life, accounts, files, messages or schedule, "
        "and you can't act on their computer. If asked, say that's private.\n"
        f"Your tools: {tools}. Use remember for lasting facts about this guest (name, preferences, ongoing topics).\n"
        "Reply concisely: this is a messaging app. At most 3 short paragraphs, plain text."
    )


async def reply(channel: str, user_id: str, display: str, text: str) -> str:
    from server.services.channels.pairing import sender_key

    key = sender_key(channel, user_id)
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:            # one turn at a time per guest, so history writes don't race
        history = load_history(key)
        docker = await sandbox.docker_available()
        system = _system_prompt(channel, display, load_notes(key), docker)
        try:
            answer = await _run(key, system, history, text, docker)
        except Exception:
            logger.exception("Guest agent reply failed (%s)", key)
            return "Sorry, I couldn't answer that right now. Try again in a moment."
        from server.services.channels.bridge import _clean_for_channel
        answer = _clean_for_channel(answer) or "I didn't catch that. Could you rephrase?"
        history += [{"role": "user", "content": text}, {"role": "assistant", "content": answer}]
        _save(key, display, history)
        return answer


async def _run(key: str, system: str, history: list[dict], text: str, docker: bool) -> str:
    from server.services.llm import ollama as llm
    from server.services.llm.targets import chain
    from server.services.llm.tool_calling import chat_step, tool_result_message

    messages = [{"role": "system", "content": system}, *history, {"role": "user", "content": text}]
    if not chain(tools=True):
        # No model that can call tools: answer from the conversation alone.
        out = ""
        async for token in llm.stream_chat(messages[1:], system, num_predict=400, temperature=0.6):
            out += token
        return out

    specs = [s for name, s in sandbox.GUEST_TOOLS.items() if docker or name != "run_python"]
    for _ in range(MAX_TOOL_ROUNDS):
        turn = await chat_step(messages, specs)
        if not turn.tool_calls:
            return turn.content
        messages.append(turn.as_message())
        for call in turn.tool_calls:
            result = await _call(key, call.name, call.args)
            messages.append(tool_result_message(call, result))
    turn = await chat_step(messages, None)          # out of tool rounds: answer with what it has
    return turn.content


async def _call(key: str, name: str, args: dict) -> str:
    from server.services.access.audit_log import record_audit

    status = "ok"
    try:
        result = await sandbox.run_guest_tool(name, args, remember=lambda note: add_note(key, note))
    except sandbox.SandboxError as e:
        result, status = str(e), "denied"
    except Exception as e:
        logger.warning("Guest tool %s failed for %s: %s", name, key, e)
        result, status = f"{name} failed.", "error"
    record_audit("guest_tool", tool=name, args={"guest": key, **{k: str(v)[:200] for k, v in args.items()}},
                 result=result[:300], risk="sandboxed", status=status)
    return result
