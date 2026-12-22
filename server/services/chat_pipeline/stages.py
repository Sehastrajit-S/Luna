"""
Pipeline runner — orchestrates all chat stages in sequence.
"""
import asyncio
import json
import logging
import re
from typing import AsyncGenerator

from fastapi import BackgroundTasks

from server.services.chat_pipeline.context import ChatContext
from server.services.chat_pipeline.stage_persist import persist
from server.services.chat_pipeline.stage_context import build_context
from server.services.chat_pipeline.stage_dispatch import dispatch_direct_commands
from server.services.chat_pipeline.stage_generate import generate
from server.services.chat_pipeline.stage_tools import process_tools
from server.services.chat_pipeline.stage_finalize import finalize
from server.services.chat_pipeline.stage_small_talk import answer_small_talk
from server.services.agent_loop import agent_loop_applies, run_agent_turn
from server.services.conversation.response_formatter import strip_cards

logger = logging.getLogger(__name__)


async def _answer_away(ctx: ChatContext) -> bool:
    """"I'm leaving", "good night", "I'm back", "good morning": away mode (server/services/away/mode.py), no LLM."""
    from server.services.away import mode as away_mode
    from server.services.chat_pipeline.app_context import own_words

    # The camera page sends every spoken line with a photo and camera background appended: judge the user's own
    # words, and don't let that automatic photo count as an attachment the user meant to ask about.
    words = own_words(ctx.user_message or "")
    from_camera = words != (ctx.user_message or "")
    if (ctx.attachment_ids and not from_camera) or getattr(ctx, "skill", "") or getattr(ctx, "is_business", False):
        return False

    try:
        reply = await asyncio.to_thread(away_mode.chat, words)
    except Exception:                       # noqa: BLE001 — never lose the message over it
        logger.exception("Away mode failed")
        return False
    if not reply:
        return False
    ctx.small_talk = True                   # skips context build, the model and its background work
    ctx.dispatched = True
    ctx.direct_command_type = "away_mode"
    ctx.full_response = reply
    ctx.full_response_parts = [reply]
    return True


async def _learn_song(ctx: ChatContext) -> bool:
    """"Yes, that's the one" after a song: learn what its name sounds like from this user (server/services/media/music_names.py)."""
    from server.services.media import music_names, music_taste
    from server.services.chat_pipeline.app_context import own_words

    if getattr(ctx, "is_business", False):
        return False
    words = own_words(ctx.user_message or "")
    try:
        put_right = await music_taste.not_favourite(words, ctx.db)
        learned = [] if put_right else music_names.learn(words, ctx.db)
    except Exception:                       # noqa: BLE001 — never lose the message over it
        logger.exception("Learning a song name failed")
        ctx.db.rollback()
        return False
    if put_right:
        ctx.small_talk = ctx.dispatched = True
        ctx.direct_command_type = "song_learned"
        ctx.full_response = put_right
        ctx.full_response_parts = [put_right]
        return True
    if not learned:
        return False
    heard = " or ".join(f'"{h}"' for h, _ in learned[:2])
    ctx.small_talk = True
    ctx.dispatched = True
    ctx.direct_command_type = "song_learned"
    ctx.full_response = f"Good, I'll remember it. When I hear {heard}, I'll play {learned[0][1]}."
    ctx.full_response_parts = [ctx.full_response]
    return True


async def _answer_devices(ctx: ChatContext) -> bool:
    """"What devices can you see?": the live list (server/services/perception/known_devices.py), no LLM."""
    from server.services.perception import known_devices
    from server.services.chat_pipeline.app_context import own_words, plain_request

    if getattr(ctx, "skill", "") or getattr(ctx, "is_business", False) or not known_devices.asked(plain_request(own_words(ctx.user_message or ""))):
        return False
    reply = await asyncio.to_thread(known_devices.answer)
    ctx.small_talk = True
    ctx.dispatched = True
    ctx.direct_command_type = "devices"
    ctx.full_response = reply
    ctx.full_response_parts = [reply]
    return True


async def run_pipeline(ctx: ChatContext, background_tasks: BackgroundTasks) -> AsyncGenerator[str, None]:
    """
    Execute the chat pipeline stages in order and yield SSE events.

    This is the single entry point that replaces the monolithic chat_stream function.
    Each stage mutates the ChatContext; SSE events are yielded as they're produced.
    """

    # ── Stage 1: Persist user message ─────────────────────────────────────────
    await persist(ctx)

    # Fast-router shadow mode (server/runtime/laya/router_shadow.py): asked now, logged after the reply, never acted on.
    from server.runtime.laya import router_shadow
    shadow = router_shadow.start(ctx)

    # Emit conversation meta
    yield _sse({"conversation_id": ctx.conv.id, "type": "meta"})

    # ── Small talk fast path ("hi", "good morning", "thanks") ─────────────────
    # Answered without the LLM: skips context build, dispatch, generate, tools.
    from server.services.perception import camera_answers
    if await camera_answers.handle(ctx) or await _answer_away(ctx) or await _answer_devices(ctx) or await _learn_song(ctx) or answer_small_talk(ctx):
        ctx.route = f"shortcut:{ctx.direct_command_type}" if ctx.direct_command_type in ("away_mode", "devices", "camera", "song_learned") else "small_talk"
    else:
        # ── Stage 2: Build context ────────────────────────────────────────────
        await build_context(ctx)

        # Emit proactive message if any
        if ctx.proactive_message:
            yield _sse({"type": "proactive", "message": ctx.proactive_message})

        # ── Stage 3: Dispatch direct commands ─────────────────────────────────
        # Streamed live: a shortcut can ask for approval and wait for the answer.
        async for event in _live(ctx, dispatch_direct_commands(ctx)):
            yield event

        # ── Stage 4: Agent loop (native tool calling, many steps) ─────────────
        if ctx.dispatched:
            ctx.route = f"shortcut:{ctx.direct_command_type or 'unknown'}"
        if agent_loop_applies(ctx):
            ctx.route = "agent_loop"
            page = _linked_page(ctx)
            async for event in run_agent_turn(ctx):
                yield _sse(event)
            if page:
                await _show_page(ctx, page)
            for event in ctx.sse_events:
                yield _sse(event)
            ctx.sse_events.clear()

        # ── Stage 4 (fallback): single-shot generate + one tool call ──────────
        elif not ctx.dispatched:
            from server.services.chat_pipeline.stage_generate import uses_special_agent
            ctx.route = "special_agent" if uses_special_agent(ctx) else "single_shot"
            # For streaming stages, we need to flush SSE events as they're produced.
            # The generate stage queues events in ctx.sse_events.
            await generate(ctx)

            # Flush any SSE events from generate (coding agent tokens, plans, etc.)
            for event in ctx.sse_events:
                yield _sse(event)
            ctx.sse_events.clear()

            # ── Stage 5: Process the one tool call in the reply ───────────────
            # Streamed live: confirmation_required must reach the client while the
            # stage waits for the answer, not after the wait has timed out.
            async for event in _live(ctx, process_tools(ctx)):
                yield event

    # ── Stage 6: Stream visible response to client ────────────────────────────
    # (Only if not already streamed by generate stage for voice/coding)
    # The agent loop streams voice/CLI text live (reply_streamed); nothing to resend.
    if not ctx.reply_streamed and not (ctx.voice_streamed and not ctx.had_tool_call):
        visible_events = _build_visible_response_events(ctx)
        for event in visible_events:
            yield event

    # ── Stage 7: Finalize ─────────────────────────────────────────────────────
    await finalize(ctx, background_tasks)

    # Flush finalize SSE events (commands, done)
    for event in ctx.sse_events:
        yield _sse(event)
    ctx.sse_events.clear()
    router_shadow.finish(shadow, ctx)


def _linked_page(ctx: ChatContext) -> asyncio.Task | None:
    """"Summarize https://…": the page itself opens beside the answer. Read while the answer is written."""
    from server.services.agent_loop.grounding import linked_page
    from server.services.chat_pipeline.app_context import own_words
    from server.services.browser import page_reader

    url = None if ctx.cli or getattr(ctx, "voice", False) else linked_page(own_words(ctx.user_message or ""))
    return asyncio.create_task(page_reader.open_page(url)) if url else None


async def _show_page(ctx: ChatContext, reading: asyncio.Task) -> None:
    from server.services.browser import page_reader

    try:
        page = await asyncio.wait_for(reading, 6)
        await asyncio.to_thread(page_reader.remember, ctx.db, ctx.conv.id, page)
        if "<!--luna-" not in (ctx.full_response or ""):
            ctx.full_response = (ctx.full_response or "") + page_reader.widget(page)
    except (page_reader.PageError, asyncio.TimeoutError) as e:
        logger.info("The linked page isn't shown beside the answer: %s", e)


async def _live(ctx: ChatContext, work) -> AsyncGenerator[str, None]:
    """Run a stage, sending the events it queues as they appear instead of after it ends."""
    task = asyncio.ensure_future(work)
    try:
        while True:
            done, _ = await asyncio.wait({task}, timeout=0.2)
            while ctx.sse_events:
                yield _sse(ctx.sse_events.pop(0))
            if done:
                task.result()   # re-raise a stage error
                return
    finally:
        if not task.done():
            task.cancel()


def _sse(data: dict) -> str:
    """Format a dict as an SSE data line."""
    return f"data: {json.dumps(data)}\n\n"


def _build_visible_response_events(ctx: ChatContext) -> list[str]:
    """
    Build SSE events for the visible chat response text.
    Splits response into parts with delays for non-voice/non-CLI mode.
    """
    STRIP_RE = r"\s*\[(?:LAUNCH|TASK|EVENT|SPOTIFY|BROWSE|MAP|WIDGET|FACE|WEB_SEARCH|WEB_RESEARCH|WEB_FETCH):[^\]]+\]"
    full_response = ctx.full_response

    visible_text = re.sub(STRIP_RE, "", full_response).strip()
    if ctx.cli or getattr(ctx, "voice", False):
        visible_text = strip_cards(visible_text).strip()   # cards are for rich UIs
    if ctx.cli:
        visible_text = _plain_terminal_format(visible_text)
    # Text chat shows the whole answer. Only spoken (voice) replies stay short —
    # capping text replies silently dropped long answers after paragraph two.
    _max_parts = 2 if getattr(ctx, "voice", False) and not ctx.had_tool_call else None

    refs_match = re.search(r"\n\s*References:\s*", visible_text, flags=re.IGNORECASE)
    if refs_match:
        body_text = visible_text[:refs_match.start()].strip()
        refs_text = visible_text[refs_match.start():].strip()
        body_parts = [p.strip() for p in re.split(r"\n{2,}", body_text) if p.strip()]
        visible_parts = body_parts[:_max_parts] + ([refs_text] if refs_text else [])
    else:
        visible_parts = [p.strip() for p in re.split(r"\n{2,}", visible_text) if p.strip()][:_max_parts]

    # A reply with its own spoken version goes out whole: sent in pieces, voice mode read the first ones (a headline
    # list, a page's link) out loud before it got to the piece that says what to say instead.
    if "<!--luna-speak:" in visible_text:
        visible_parts = [visible_text]
    if not visible_parts:
        visible_parts = [full_response] if full_response else [""]

    events = []
    for index, part in enumerate(visible_parts):
        content = f"\n\n{part}" if ctx.cli and index > 0 else part
        events.append(_sse({"type": "message_part", "content": content}))

    return events


def _plain_terminal_format(text: str) -> str:
    """Remove markdown emphasis markers that read poorly in terminal chat."""
    text = re.sub(r"\*\*([^*\n][\s\S]*?[^*\n])\*\*", r"\1", text)
    text = re.sub(r"__([^_\n][\s\S]*?[^_\n])__", r"\1", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", text)
    return text
