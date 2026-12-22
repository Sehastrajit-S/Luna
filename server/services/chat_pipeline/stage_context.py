"""
context stage — Assemble memory, personality, state, and system prompt.
"""
import asyncio
import logging

from server.config import settings
from server.services.memory_manager import MemoryManager
from server.services.personality import PersonalityEngine, feeling
from server.services.activity.activity_tracker import ActivityTracker
from server.services.state_engine import situation
from server.services.state_engine import state_engine
from server.services.scheduler import proactive_queue
from server.services.conversation.prompt_builder import (
    build_system_prompt,
    build_cli_system_prompt,
    build_business_system_prompt,
    get_live_data_section,
)
from server.services.memory_manager.contradiction_store import pop as _pop_contradiction_notes
from server.services.chat_pipeline.app_context import own_words
from server.services.chat_pipeline.context import ChatContext

logger = logging.getLogger(__name__)

_SKIP_RETRIEVAL = {
    "hi", "hey", "hello", "heyy", "yo", "sup", "what's up",
    "whats up", "good morning", "morning", "good night", "night",
    "bye", "goodbye", "ok", "okay", "yep", "yup", "mm", "hmm",
}


async def build_context(ctx: ChatContext) -> None:
    """Retrieve memories, update personality/state, assemble the system prompt."""
    db = ctx.db
    ctx.is_business = settings.luna_variant == "business"

    memory = MemoryManager(db)
    personality = PersonalityEngine(db)
    activity_tracker = ActivityTracker(db)

    # How the user feels, from what they typed. Read while the memories are looked up; used for the mood below.
    typed = own_words(ctx.user_message)
    felt = asyncio.create_task(feeling.read(typed))
    try:
        from server.services.activity import day_status

        day_status.note(ctx.user_message)        # "I'm sick today", "taking Friday off": the whole day changes
    except Exception:                            # noqa: BLE001 — the reply goes on without it
        logger.warning("Day status not read from the message", exc_info=True)
    current_state = state_engine.update(
        db,
        transcript=ctx.user_message,
        emotion=ctx.voice_emotion if ctx.voice_emotion != "neutral" else "neutral",
        volume=ctx.volume or None,
        speech_speed=ctx.speech_speed or None,
        speech_duration=ctx.speech_duration or None,
    )
    ctx.state_context = state_engine.build_state_context(current_state)

    # Memory retrieval (skip for trivial messages)
    _msg_lower = ctx.user_message.lower().strip(" .,!?")
    _skip = ctx.cli or ctx.voice or (len(_msg_lower.split()) < 4 and _msg_lower in _SKIP_RETRIEVAL)
    if _skip:
        ctx.relevant_memories = {"short_term": [], "long_term": []}
    else:
        ctx.relevant_memories = await memory.retrieve_relevant(ctx.user_message, cite=True,
                                                               strengthen=not ctx.temporary)

    personality.update_mood(
        typed,
        voice_emotion=ctx.voice_emotion if ctx.voice_emotion != "neutral" else None,
        remember=not ctx.temporary,
        reading=await felt,
        message_id=getattr(ctx.user_msg_obj, "id", None),
    )

    # The transcript itself is sent as chat messages and fitted to the context
    # window at generation time; repeating it here only doubled its cost.
    ctx.conversation_summary = (getattr(ctx.conv, "summary", None) or "").strip()
    recent_context = (
        "- The conversation so far is in the chat messages. "
        "Older turns are summarized at the end of this prompt when they no longer fit."
    )
    # All the live senses together (PC, what's playing, camera, sound, phone, away mode), not just the window.
    watching_context = await asyncio.to_thread(situation.as_prompt_text)

    user_name = settings.user_name

    # Skills load their full instructions only when relevant; include the last
    # couple of user turns so follow-ups ("do the same for X") keep the skill.
    _recent_user_turns = [
        m["content"] for m in memory.get_recent_conversation(ctx.conv.id, 5) if m["role"] == "user"
    ][-3:]
    skill_hint = " ".join(_recent_user_turns + [ctx.user_message])

    # Build system prompt based on variant/mode
    if ctx.cli:
        ctx.system_prompt = build_cli_system_prompt(user_name, recent_context, skill_hint=skill_hint)
    elif ctx.is_business:
        ctx.system_prompt = build_business_system_prompt(
            user_name, recent_context,
            agenda=memory.get_upcoming_agenda(),
            live_data=get_live_data_section(),
        )
    else:
        from server.plugins.spotify.client import spotify_service
        spotify_track = None if ctx.cli else spotify_service.get_current()
        ctx.system_prompt = build_system_prompt(
            memory, personality, activity_tracker, ctx.relevant_memories,
            user_name, recent_context, watching_context, spotify_track,
            state_context=ctx.state_context,
            skill_hint=skill_hint,
        )

    # Working state (code written, files attached) re-read every turn, so it
    # survives context fitting and summaries.
    try:
        from server.services.browser import page_reader, site_view
        if _seen := await site_view.showing(ctx.conv.id):      # the panel's live page, where the user has got to
            await asyncio.to_thread(page_reader.remember, ctx.db, ctx.conv.id,
                                    await asyncio.to_thread(page_reader.parse, *_seen))
    except Exception as e:  # noqa: BLE001 — the text from when it opened is still there
        logger.warning("Live page not re-read: %s", e)
    try:
        from server.services.conversation.session_state import session_state_block
        _state = session_state_block(ctx.db, ctx.conv.id, ctx.user_message)
        if _state:
            ctx.system_prompt += "\n\n" + _state
    except Exception as e:
        logger.warning("Session state unavailable: %s", e)

    # The library: passages from saved documents and notes that clearly answer this message.
    if not ctx.cli:
        try:
            from server.services.knowledge.search import context_block as _library
            _lib = await _library(ctx.user_message)
            if _lib:
                ctx.system_prompt += "\n\n" + _lib
        except Exception as e:  # noqa: BLE001 — never let the library break a chat turn
            logger.warning("Library context unavailable: %s", e)

    # "What did I do last Saturday": the journal entries for the days the message asks about.
    if not ctx.cli:
        try:
            from server.services.memory_manager.journal import journal_block
            _journal = journal_block(ctx.db, ctx.user_message)
            if _journal:
                ctx.system_prompt += "\n\n" + _journal
        except Exception as e:  # noqa: BLE001 — never let the journal break a chat turn
            logger.warning("Journal context unavailable: %s", e)

    # Cooking a recipe with Luna: the recipe and the step you're on, every turn.
    try:
        from server.services.hud.recipes import prompt_block as _cooking
        _cook = _cooking()
        if _cook:
            ctx.system_prompt += "\n\n" + _cook
    except Exception as e:  # noqa: BLE001 — never let the recipe block break a chat turn
        logger.warning("Recipe context unavailable: %s", e)

    # Append contradiction notes if any
    _contradiction_notes = _pop_contradiction_notes(ctx.conv.id)
    if _contradiction_notes:
        ctx.system_prompt += "\n\n## Memory updates since last turn\n" + "\n".join(
            f"- {n}" for n in _contradiction_notes
        )

    # Build message history
    history_limit = min(settings.max_conversation_history, 6) if ctx.cli else settings.max_conversation_history
    history = memory.get_recent_conversation(ctx.conv.id, history_limit)
    if history and history[-1]["role"] == "user":
        history = history[:-1]

    from server.services.conversation.response_formatter import as_history
    # Earlier messages as the user said them: what the camera or screen showed back then is out of date and long.
    history = [{**m, "content": own_words(m["content"]) if m["role"] == "user" else as_history(m["content"])} for m in history]
    ctx.history = history
    ctx.messages = history + [{"role": "user", "content": ctx.user_message}]

    # Find previous Luna response for RL reward calculation
    for m in reversed(history):
        if m["role"] == "assistant":
            ctx.prev_luna = m["content"]
            break

    # Asking once: the user's yes/no to "should I remember…?" confirms or forgets that memory; otherwise Luna may
    # check one inferred identity/health/people memory at the end of this reply. Never in temporary chats.
    if not ctx.temporary and not ctx.cli:
        try:
            from server.services.memory_manager import confirm as _confirm
            _answer = _confirm.resolve_answer(ctx.db, memory, ctx.prev_luna, ctx.user_message)
            if _answer:
                ctx.system_prompt += "\n\n## Memory update\n- " + _answer
            else:
                _ask, ctx.memory_question_id = _confirm.question_block(ctx.db)
                if _ask:
                    ctx.system_prompt += "\n\n" + _ask
        except Exception as e:  # noqa: BLE001 — never let memory checks break a chat turn
            logger.warning("Memory confirmation unavailable: %s", e)

    # Pop proactive message if any
    ctx.proactive_message = proactive_queue.pop(0) if proactive_queue else None

    logger.debug(
        "Context built: memories=%d, history=%d msgs, proactive=%s",
        sum(len(v) for v in ctx.relevant_memories.values()),
        len(ctx.history),
        bool(ctx.proactive_message),
    )
