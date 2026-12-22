"""Shadow mode for the fast router (Laya, experiments/laya_router): asked about every message, never acted on.

At the start of a turn the user's own words go to Laya's router head (server/runtime/laya/supervisor.py: on this machine, or
the service LAYA_ROUTER_URL names) in the background. After Luna has answered, one line is logged with the router's pick next to what Luna actually
did. That log is the training data for retraining the router, and the evidence for when it's good enough to act.

Nothing here changes a reply. While Laya is off, setting up or down, it does nothing.

Log: DATA_DIR/training/router-shadow-YYYY-MM.jsonl, one JSON object per turn:
  text, router {group, p, abstain, route, ms}, would_act (+ why_not), luna {route, command, tools, group}, agree
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
from datetime import datetime, timezone

import httpx

from server.config import DATA_DIR
from server.runtime.laya import supervisor as laya

logger = logging.getLogger(__name__)

TIMEOUT_S = 8.0
MIN_P = 0.90                 # below this the router would hand the turn to the model
SIDE_EFFECT_MIN_P = 0.97     # acting on these changes something (sleep mode, apps, messages…): a higher bar
SIDE_EFFECTS = {"away", "trip", "apps", "pc", "messages", "schedule", "music", "camera"}
_lock = threading.Lock()

# What Luna did → the router's group (weak labels for retraining).
TOOL_GROUP = {
    "web_search": "lookup", "use_skill": "lookup", "web_fetch": "lookup", "browse_url": "lookup",
    "read_website": "lookup", "daily_news": "lookup", "compare_store_prices": "lookup", "dataset_search": "lookup",
    "web_download_file": "lookup", "web_research": "lookup", "browser_read": "lookup", "browser_open": "lookup",
    "spotify_play": "music", "spotify_pause": "music", "spotify_next": "music", "spotify_prev": "music",
    "spotify_queue": "music",
    "launch_app": "apps", "close_app": "apps", "list_open_apps": "apps", "list_apps": "apps", "open_website": "apps",
    "get_volume": "pc", "set_volume": "pc", "mute_audio": "pc", "unmute_audio": "pc", "get_brightness": "pc",
    "set_brightness": "pc", "lock_screen": "pc", "turn_off_display": "pc", "sleep_system": "pc",
    "get_clipboard": "pc", "set_clipboard": "pc", "get_system_info": "pc", "switch_audio": "pc",
    "create_task": "schedule", "create_event": "schedule",
    "message_contact": "messages", "open_chat": "messages", "brief_messages": "messages",
    "google_workspace": "messages", "microsoft_workspace": "messages",
    "save_memory": "memory", "forget_memory": "memory", "search_conversation": "memory", "search_past_conversations": "memory", "save_skill": "memory",
    "room_where_is": "camera", "room_changes": "camera", "room_near": "camera", "room_inventory": "camera",
    "calculate": "calculate",
}
COMMAND_GROUP = {"away_mode": "away", "away_plan": "trip", "spotify": "music", "launch": "apps", "gmail": "messages"}
TAG_GROUP = {"SPOTIFY": "music", "LAUNCH": "apps", "TASK": "schedule", "EVENT": "schedule", "FACE": "camera",
             "MESSAGE_CONTACT": "messages", "AWAY": "away"}


def enabled() -> bool:
    return laya.endpoint() is not None


async def ask(words: str) -> dict | None:
    """The router's pick for these words, or None (not configured, down, slow)."""
    where = laya.endpoint()
    if not where or not words.strip():
        return None
    url, token = where
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
            r = await client.post(f"{url}/route", json={"text": words[:2000]},
                                  headers={"X-Router-Token": token})
        if r.status_code != 200:
            logger.info("Router shadow: service answered %s", r.status_code)
            return None
        return r.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.debug("Router shadow: service unreachable (%s)", e)
        return None


def would_act(router: dict, words: str) -> tuple[bool, str]:
    """Whether the router would have handled this turn alone, and if not, why."""
    if router.get("abstain") or router.get("route") != "auto":
        return False, "unsure"
    group, p = router.get("group"), float(router.get("p") or 0)
    if p < MIN_P:
        return False, "low_p"
    if group in SIDE_EFFECTS and p < SIDE_EFFECT_MIN_P:
        return False, "side_effect_low_p"
    if group == "away":
        # Sleep / out / back: the strict phrase check must agree ("finishing up so I can sleep" isn't good night).
        from server.services.away import mode as away_mode
        if not away_mode.parse(words):
            return False, "away_phrase_disagrees"
    return True, ""


def luna_group(ctx) -> str | None:
    """The group of what Luna actually did this turn (None when it can't be told)."""
    reply = ctx.full_response or ""
    if re.search(r"\[SILENT:?\]", reply, re.I):
        return "ignore"
    if ctx.direct_command_type in COMMAND_GROUP:
        return COMMAND_GROUP[ctx.direct_command_type]
    for tool in list(ctx.tools_used or []) + [t.get("tool", "") for t in (ctx.tool_trace or [])]:
        if tool in TOOL_GROUP:
            return TOOL_GROUP[tool]
    for tag in re.findall(r"\[([A-Z_]+)[:\]]", reply):
        if tag in TAG_GROUP:
            return TAG_GROUP[tag]
    if ctx.route in ("small_talk", "agent_loop", "single_shot") and not ctx.had_tool_call:
        return "chat"
    return None


def record(words: str, router: dict | None, ctx) -> None:
    if not router:
        return
    act, why = would_act(router, words)
    luna = {"route": ctx.route, "command": ctx.direct_command_type, "tools": list(ctx.tools_used or [])[:8],
            "group": luna_group(ctx)}
    line = {"at": datetime.now(timezone.utc).isoformat(), "text": words[:2000], "router": router,
            "would_act": act, "why_not": why, "luna": luna,
            "agree": luna["group"] is not None and luna["group"] == router.get("group")}
    path = DATA_DIR / "training" / f"router-shadow-{datetime.now():%Y-%m}.jsonl"
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")


def start(ctx) -> asyncio.Task | None:
    """Ask the router in the background as the turn begins. Temporary chats are never logged."""
    if getattr(ctx, "temporary", False):
        return None
    from server.services.state_engine import moment
    from server.services.chat_pipeline.app_context import own_words

    words = own_words(ctx.user_message or "").strip()
    moment.heard(words)                  # the live decision loop reads what you said lately
    if not words or not enabled():
        return None
    task = asyncio.ensure_future(ask(words))
    task.words = words              # type: ignore[attr-defined]
    return task


def finish(task: asyncio.Task | None, ctx) -> None:
    """After the reply: log the router's pick next to what Luna did (in the background, never blocking)."""
    if not getattr(ctx, "temporary", False):
        from server.services.state_engine import moment

        reply = re.sub(r"\[[A-Z_]+(?::[^\]]*)?\]", "", ctx.full_response or "").strip()
        if reply:
            moment.said(reply)          # [SILENT] and command tags aren't something Luna said
        elif re.search(r"\[SILENT:?\]", ctx.full_response or "", re.I):
            moment.overheard(ctx.user_message or "")    # speech near the mic that wasn't for Luna
    if task is None:
        return

    async def _done():
        try:
            router = await asyncio.wait_for(asyncio.shield(task), TIMEOUT_S)
            await asyncio.to_thread(record, task.words, router, ctx)   # type: ignore[attr-defined]
        except Exception as e:      # noqa: BLE001 — shadow mode must never affect a turn
            logger.debug("Router shadow: not logged (%s)", e)

    asyncio.ensure_future(_done())
