"""Tool handlers for memory."""

from server.services.tool_runner.call import ToolCall


async def save_memory(call: ToolCall) -> str | None:
    args = call.args
    db = call.db
    conversation_id = call.conversation_id
    # Read back from the database: the reply says what is stored, not what was meant.
    from server.models.database import Fact
    from server.services.memory_manager import MemoryManager
    fact = " ".join(str(args.get("fact", "")).split())
    if len(fact) < 4:
        return "Error: nothing to remember — give the fact as a sentence."
    fact_id = await MemoryManager(db).store_fact(
        fact, str(args.get("category") or "personal"), conversation_id=conversation_id,
        confidence=1.0, importance=0.8, source="explicit")
    if not fact_id:
        return ("Not saved: the current date or time isn't something to remember, "
                "since it changes. Luna reads the clock instead.")
    stored = db.query(Fact).filter_by(id=fact_id, is_active=True).first()
    return f"Saved to memory: {stored.content}" if stored else "Error: the memory didn't save."


async def forget_memory(call: ToolCall) -> str | None:
    args = call.args
    db = call.db
    from server.services.memory_manager import MemoryManager
    about = str(args.get("about", "")).strip()
    forgotten = MemoryManager(db).forget(about)
    if not forgotten:
        return f"Nothing in memory matched “{about}”, so there was nothing to forget."
    return f"Forgot {len(forgotten)} memor{'y' if len(forgotten) == 1 else 'ies'}: " + "; ".join(forgotten)


async def search_library(call: ToolCall) -> str | None:
    args = call.args
    from server.services.knowledge import search as library
    return await library.tool_search(args)


async def reference_search(call: ToolCall) -> str | None:
    args = call.args
    from server.services.knowledge import reference
    return await reference.tool_search(args)


async def save_to_library(call: ToolCall) -> str | None:
    args = call.args
    db = call.db
    conversation_id = call.conversation_id
    from server.services.knowledge import search as library
    return await library.tool_save(args, db, conversation_id)


async def search_conversation(call: ToolCall) -> str | None:
    args = call.args
    db = call.db
    conversation_id = call.conversation_id
    from server.services.conversation.session_state import search_conversation
    return search_conversation(db, conversation_id, str(args.get("query", "")))


async def search_past_conversations(call: ToolCall) -> str | None:
    args = call.args
    db = call.db
    conversation_id = call.conversation_id
    # One search over memories, the journal and earlier conversations, each with where it came from.
    from server.services.memory_manager.recall import recall
    try:
        days = int(args.get("days") or 0) or None
    except (TypeError, ValueError):
        days = None
    return recall(db, str(args.get("query", "")), exclude_conversation_id=conversation_id, days=days)


TOOLS = {
    "save_memory": save_memory,
    "forget_memory": forget_memory,
    "search_library": search_library,
    "reference_search": reference_search,
    "save_to_library": save_to_library,
    "search_conversation": search_conversation,
    "search_past_conversations": search_past_conversations,
}
