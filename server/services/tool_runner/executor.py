"""Dispatch tool calls through feature handlers with shared telemetry."""

import asyncio

from sqlalchemy.orm import Session

from server.services.tool_runner.call import ToolCall
from server.services.tool_runner.handlers import desktop, integrations, media, memory, productivity, web, workspace

_HANDLERS = {
    **desktop.TOOLS,
    **integrations.TOOLS,
    **media.TOOLS,
    **memory.TOOLS,
    **productivity.TOOLS,
    **web.TOOLS,
    **workspace.TOOLS,
}
_PREFIX_HANDLERS = {**web.PREFIXES, **integrations.PREFIXES}


def resolve_handler(tool_name: str):
    handler = _HANDLERS.get(tool_name)
    if handler is not None:
        return handler
    return next((handler for prefix, handler in _PREFIX_HANDLERS.items() if tool_name.startswith(prefix)), None)


async def execute_tool_call(tc: dict, db: Session, conversation_id: int) -> str:
    """Execute a structured tool call. Returns a short result string. Recorded as a telemetry span."""
    from server.services.diagnostics.telemetry import tracer

    from server.services.conversation import read_only_turn
    if read_only_turn.refuses(str(tc.get("tool", ""))):
        return "Not available right now: this is a read-only turn (Luna's self-test). Answer from memory."
    span = tracer.start("tool_call", conversation_id=conversation_id, tool=str(tc.get("tool", "")))
    error: BaseException | None = None
    try:
        result = await _execute_tool_call(tc, db, conversation_id)
        if isinstance(result, str) and result.lower().startswith(("failed", "error")):
            span.status = "error"
        return result
    except BaseException as exc:
        error = exc if not isinstance(exc, asyncio.CancelledError) else None
        raise
    finally:
        tracer.end(span, error)


async def _execute_tool_call(tc: dict, db: Session, conversation_id: int) -> str:
    tool_name = tc.get("tool", "")
    args = tc.get("args", {})
    try:
        handler = resolve_handler(tool_name)
        if handler is None:
            return f"unknown tool {tool_name}"
        return await handler(ToolCall(tool_name, args, db, conversation_id))
    except Exception as e:
        from server.services.diagnostics import self_health
        self_health.capture_exception(e, kind="tool", source=tool_name,
                                      context={"tool": tool_name, "arg_names": ", ".join(sorted(map(str, args or {})))})
        return f"error: {e}"
