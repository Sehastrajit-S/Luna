"""Short follow-ups, written out in full before anything acts on them.

"What about tomorrow?", "actually make it 6", "what's the second one about?" mean nothing without what came before.
With the whole conversation in front of it the small local model still answered the topic it found most of, so one
quick question to it first ("what is being asked?") gives the shortcuts, the tools and the answer a full request.
"""
from __future__ import annotations

import asyncio
import logging
import re

logger = logging.getLogger(__name__)

TIMEOUT_S = 15.0
MAX_WORDS = 14
_DAY = r"(?:today|tonight|tomorrow|this\s+weekend|(?:on\s+|this\s+|next\s+)?(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
_CUE_RE = re.compile(
    r"^(?:and|but|or)?\s*(?:what|how)\s+about\b(?!\s+you\W*$)"
    r"|\b(?:make|change|move|push|switch|set)\s+(?:it|that|them)\s+(?:to\s+|at\s+|for\s+)?\w"
    r"|\b(?:first|second|third|fourth|fifth|sixth|last|other|next)\s+(?:one|story|article|headline|news|link|result|item)\b"
    rf"|^(?:and\s+)?(?:for\s+|on\s+)?{_DAY}\W*$"
    r"|^(?:no\W+)?i\s+mean[t]?\b|\binstead\W*$", re.I)

SYSTEM = (
    "You rewrite the user's latest chat message as one complete request that makes sense without the conversation. "
    "It usually continues the most recent exchange. Use only what the conversation says; never answer it. "
    "When they change a reminder, task or event, write it out again with its name and the new time: "
    "\"Remind me to stretch tomorrow at 5 PM\" (keep the day and AM/PM it had). "
    "When they point at an item of a list, use that item's title. "
    "If the message is already complete, repeat it unchanged. Output only the request."
)


def needs_writing_out(message: str) -> bool:
    text = " ".join((message or "").split())
    return bool(text) and "\n" not in (message or "").strip() and len(text.split()) <= MAX_WORDS and bool(_CUE_RE.search(text))


_CLOCK = r"\d{1,2}(?::\d{2})?(?:\s*(?:a\.?m\b\.?|p\.?m\b\.?))?"
_NEW_TIME_RE = re.compile(rf"\b(?:make|change|move|push|set)\s+(?:it|that)\s+(?:to\s+|at\s+|for\s+)?(?P<time>{_CLOCK})(?:\s+instead)?\W*$", re.I)
_OLD_TIME_RE = re.compile(rf"\bat\s+(?P<time>{_CLOCK})", re.I)
_DAY_RE = re.compile(rf"^(?:(?:and|but)\s+)?(?:(?:what|how)\s+about\s+|for\s+|on\s+)?(?P<day>{_DAY})\W*$", re.I)
_WEATHER_ASKED_RE = re.compile(r"\bweather\b|\bforecast\b", re.I)


def known(message: str, history: list[dict]) -> str | None:
    """The two commonest ones, without asking the model: a new time for the reminder just made, another day's weather."""
    from server.services.command_parser.schedule import ADD_REQUEST_RE

    asked = [m["content"] for m in history if m.get("role") == "user" and m.get("content")][-4:]
    time = _NEW_TIME_RE.search(message)
    if time:
        new = time["time"].strip()
        for said in reversed(asked):
            old = _OLD_TIME_RE.search(said)
            if old and (ADD_REQUEST_RE.search(said) or _NEW_TIME_RE.search(said)):
                half = re.search(r"[ap]\.?m", old["time"], re.I)
                if half and not re.search(r"[ap]\.?m", new, re.I):
                    new = f"{new} {half.group(0)}"
                return f"{said[:old.start('time')]}{new}{said[old.end('time'):]}"
        return None
    day = _DAY_RE.match(message)
    if day and asked and _WEATHER_ASKED_RE.search(asked[-1]) and len(asked[-1].split()) <= 12:
        return f"What's the weather {day['day']}?"
    return None


_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_ONE_DAY = r"(?:today|tonight|tomorrow(?:\s+(?:morning|afternoon|evening|night))?|(?:on\s+|this\s+)?(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
_REMIND_RE = re.compile(
    rf"^(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?remind\s+me\s+(?:(?P<d1>{_ONE_DAY})\s+)?(?:at\s+(?P<t1>{_CLOCK})\s+)?(?:(?P<d2>{_ONE_DAY})\s+)?"
    rf"to\s+(?P<what>\S.{{1,80}}?)(?:\s+(?P<d3>{_ONE_DAY}))?(?:\s+(?:at|by)\s+(?P<t2>{_CLOCK}))?(?:\s+(?P<d4>{_ONE_DAY}))?(?:\s+please)?\W*$", re.I)


def plain_reminder(message: str, now=None) -> tuple[str, str] | None:
    """("Buy groceries", "2026-12-17 17:00") from "remind me to buy groceries tomorrow at 5 pm". None unless it gives one
    clear time: everything else is the model's to work out."""
    from datetime import datetime, timedelta

    now = now or datetime.now()
    m = _REMIND_RE.match(" ".join((message or "").split()))
    if not m:
        return None
    times, days = [t for t in (m["t1"], m["t2"]) if t], [d.lower() for d in (m["d1"], m["d2"], m["d3"], m["d4"]) if d]
    what = m["what"].strip(" ,.")
    if len(times) != 1 or len(days) > 1 or re.search(rf"\b(?:at|by)\s+\d|\b(?:every|each|and then|also|next week|in \d)\b|[.?!]\s|\b{_ONE_DAY}\b", what, re.I):
        return None
    c = re.match(r"(\d{1,2})(?::(\d{2}))?\s*([ap])?", times[0], re.I)
    hour, minute, half = int(c[1]), int(c[2] or 0), (c[3] or "").lower()
    day = days[0] if days else ""
    if hour > 23 or minute > 59 or (half and not 1 <= hour <= 12):
        return None
    if not half and hour <= 12:            # "at 5" is the afternoon, "at 9" the morning, unless the day says otherwise
        half = "p" if re.search(r"night|evening|afternoon", day) or (hour < 7 or hour == 12) and "morning" not in day else "a"
    if half:
        hour = hour % 12 + (12 if half == "p" else 0)
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if "tomorrow" in day:
        due += timedelta(days=1)
    elif (name := next((w for w in _WEEKDAYS if w in day), None)):
        due += timedelta(days=(_WEEKDAYS.index(name) - now.weekday()) % 7)
        if due <= now:
            due += timedelta(days=7)
    elif due <= now:
        if day:
            return None                    # "today at 9 am" when that has passed: ask, don't guess
        due += timedelta(days=1)
    return what[0].upper() + what[1:], due.strftime("%Y-%m-%d %H:%M")


def set_reminder(ctx, message: str) -> bool:
    """Save a plainly worded reminder without the model, which in a long talk sometimes said it had and hadn't."""
    from server.services.command_parser.commands import save_and_verify

    asked = plain_reminder(message)
    if not asked:
        return False
    _saved(ctx, save_and_verify(ctx.db, {"type": "task", "title": asked[0], "due": asked[1]}))
    return True


def _saved(ctx, reply: str) -> None:
    ctx.full_response = reply
    ctx.full_response_parts = [ctx.full_response]
    ctx.dispatched = ctx.had_tool_call = True
    ctx.tool_succeeded = not reply.lower().startswith(("error", "couldn't", "i couldn't"))
    ctx.direct_command_type = "reminder"


def change_time(ctx, full: str, message: str) -> bool:
    """"Actually make it 6" for the reminder saved a moment ago: change it and say so. The small model answered that it
    had, without doing it. False when there is no such reminder."""
    from datetime import datetime, timedelta, timezone

    from server.models.database import Task
    from server.services.command_parser.commands import save_and_verify
    from server.services.command_parser.schedule import ADD_REQUEST_RE

    new = _NEW_TIME_RE.search(message)
    when = _OLD_TIME_RE.search(full)
    if not new or not when or not ADD_REQUEST_RE.search(full):
        return False
    task = (ctx.db.query(Task).filter(Task.created_at >= datetime.utcnow() - timedelta(hours=1), Task.due_date.isnot(None))
            .order_by(Task.id.desc()).first())
    words = {w for w in re.findall(r"[a-z]{4,}", (task.title if task else "").lower())}
    if not task or not any(w in full.lower() for w in words):
        return False
    m = re.match(r"(\d{1,2})(?::(\d{2}))?\s*([ap])?", when["time"].strip(), re.I)
    hour, minute, half = int(m[1]), int(m[2] or 0), (m[3] or "").lower()
    if hour > 23 or minute > 59:
        return False
    due = task.due_date.replace(tzinfo=timezone.utc).astimezone()
    if half and hour <= 12:
        hour = hour % 12 + (12 if half == "p" else 0)
    due = due.replace(hour=hour, minute=minute, tzinfo=None)
    _saved(ctx, save_and_verify(ctx.db, {"type": "task", "title": task.title, "due": due.strftime("%Y-%m-%d %H:%M")}))
    return True


async def write_out(message: str, history: list[dict]) -> str | None:
    """The message as a complete request, or None when it already is one (or the model isn't free)."""
    turns = [m for m in history if m.get("content")][-6:]
    if not turns or not needs_writing_out(message):
        return None
    simple = known(message, history)
    if simple:
        return simple
    from server.services.conversation.response_formatter import strip_cards
    talk = "\n".join(f"{'User' if m['role'] == 'user' else 'Luna'}: {' '.join(strip_cards(m['content']).split())[:1400 if m is turns[-1] else 400]}" for m in turns)
    try:
        from server.services.llm import ollama
        raw = await asyncio.wait_for(ollama.complete(prompt=f"Conversation:\n{talk}\n\nLatest message: {message}\n\nComplete request:",
                                                     system=SYSTEM, temperature=0.0), timeout=TIMEOUT_S)
    except Exception as e:  # noqa: BLE001 — busy or down: the message goes on as it was said
        logger.warning("Follow-up not written out (%s)", type(e).__name__)
        return None
    full = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.S).strip()
    full = (full.splitlines() or [""])[0].strip().strip('"“”').strip()
    if len(full.split()) < 3 or len(full) > 240 or full.lower().rstrip(".?!") == message.lower().rstrip(".?!"):
        return None
    logger.info("Follow-up written out: %r -> %r", message, full)
    return full
