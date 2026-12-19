"""A read-only chat turn: Luna answering her own memory self-test. It may look things up, never act.

Set for the request by the chat endpoint (header X-Luna-Selftest from this machine). Direct commands
("play…", "open…") are not dispatched, and only tools that only read run.
"""
from __future__ import annotations

from contextvars import ContextVar

active: ContextVar[bool] = ContextVar("read_only_turn", default=False)

READ_ONLY_TOOLS = frozenset({
    "search_past_conversations", "search_conversation", "search_library", "reference_search", "web_search",
    "calculate", "daily_news", "get_system_info", "list_skills",
})


def refuses(tool: str) -> bool:
    return active.get() and tool not in READ_ONLY_TOOLS
