"""Native tool calling: one model step that may return tool calls.

The model gets the tool schemas in the request and answers with structured tool
calls instead of JSON written into its text. Supported natively:
  - Ollama            /api/chat `tools`
  - OpenAI protocol   /chat/completions `tools` (OpenAI/OpenRouter, NVIDIA NIM, Groq, Mistral)
  - Anthropic         /v1/messages `tools` (tool_use / tool_result blocks)

The conversation is kept in one shape (Ollama's: assistant `tool_calls` with dict
arguments, `role: tool` results) and converted per provider at send time.

chat_step walks targets.chain(tools=True): if a target fails before anything was
streamed to the user or any tool call arrived, the same step goes to the next.
A small text fallback catches models that still write the call into their reply.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import Awaitable, Callable

import httpx

from server.config import settings
from server.services.llm.providers import _TIMEOUT, _anthropic_headers, _openai_headers
from server.services.llm.targets import Target, chain, mark_failed, mark_ok, primary
from server.services.diagnostics.telemetry import tracer
from server.services.tool_runner.parser import find_text_tool_calls, parse_arguments as _parse_arguments

logger = logging.getLogger(__name__)

OnToken = Callable[[str], Awaitable[None]] | None


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class AssistantTurn:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    # Real prompt size reported by an Ollama server, compared with llm_context_window by the agent loop.
    # Stays 0 for cloud models: their windows are far larger than the local one.
    prompt_tokens: int = 0

    def as_message(self) -> dict:
        """The assistant message to append to the conversation before tool results."""
        message: dict = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            message["tool_calls"] = [
                {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.args}}
                for c in self.tool_calls
            ]
        return message


def tool_result_message(call: ToolCall, content: str) -> dict:
    return {"role": "tool", "tool_call_id": call.id, "tool_name": call.name, "content": content}


def native_tools_supported() -> bool:
    return bool(settings.agent_loop_enabled) and primary().supports_tools


def _new_id() -> str:
    return f"call_{uuid.uuid4().hex[:10]}"


def calls_from_text(content: str, known_tools: set[str]) -> tuple[str, list[ToolCall]]:
    """Tool calls a model wrote into its reply instead of calling natively (formats: tool_runner/parser.py)."""
    text, found = find_text_tool_calls(content, known_tools)
    return text, [ToolCall(_new_id(), name, args) for name, args in found]


class _Step:
    """What one attempt produced, so failover can tell whether the user already saw part of it."""

    def __init__(self, on_token: OnToken):
        self.on_token = on_token
        self.parts: list[str] = []
        self.turn = AssistantTurn()
        self.tokens_in = 0
        self.tokens_out = 0

    async def text(self, token: str) -> None:
        if token:
            self.parts.append(token)
            if self.on_token:
                await self.on_token(token)

    @property
    def started(self) -> bool:
        return bool(self.parts or self.turn.tool_calls)


# ── Ollama ────────────────────────────────────────────────────────────────────

def _live_part_last(messages: list[dict]) -> list[dict]:
    """Move what changes with every message out of the system prompt, next to the user's own words.

    Local models reuse what they already read up to the first difference. Their format puts the tool list after the
    system prompt, so the time or a new memory in there meant reading the tools and the whole chat again each turn."""
    from server.services.llm.context_window import LIVE_HEADING

    last = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
    if last < 1 or messages[0].get("role") != "system":
        return messages
    fixed, found, live = str(messages[0]["content"]).partition(f"\n{LIVE_HEADING}\n")
    if not found:
        return messages
    out = list(messages)
    out[0] = {**messages[0], "content": fixed.rstrip()}
    out[last] = {**messages[last], "content": (
        f"<background>\nLuna's own notes for this reply. The user didn't write or see them.\n{LIVE_HEADING}\n{live.strip()}\n</background>\n\n"
        f"{messages[last].get('content', '')}")}
    return out


async def _ollama_step(target: Target, messages: list[dict], tools: list[dict] | None,
                       temperature: float, step: _Step) -> None:
    from server.services.llm import selector

    think, predict = selector.think_options(target.always_thinks, settings.llm_max_output_tokens)
    payload = {
        "model": target.model,
        "messages": _live_part_last(messages),
        "stream": True,
        "think": think,
        "options": {
            "temperature": temperature,
            "top_p": 0.9,
            "repeat_penalty": 1.1,
            "num_ctx": settings.llm_context_window,
            "num_predict": predict,
        },
    }
    if tools:
        payload["tools"] = tools
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        async with client.stream("POST", f"{target.base_url}/api/chat", json=payload) as response:
            if response.status_code >= 400:
                await response.aread()
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if data.get("error"):
                    raise RuntimeError(f"Ollama error: {data['error']}")
                message = data.get("message") or {}
                await step.text(message.get("content") or "")
                for raw in message.get("tool_calls") or []:
                    fn = raw.get("function") or {}
                    name = str(fn.get("name") or "")
                    if name:
                        step.turn.tool_calls.append(ToolCall(raw.get("id") or _new_id(), name,
                                                             _parse_arguments(fn.get("arguments"))))
                if data.get("done"):
                    step.turn.prompt_tokens = step.tokens_in = int(data.get("prompt_eval_count") or 0)
                    step.tokens_out = int(data.get("eval_count") or 0)
                    break


# ── OpenAI chat-completions protocol ──────────────────────────────────────────

def to_openai_messages(messages: list[dict]) -> list[dict]:
    out = []
    for m in messages:
        role = m.get("role")
        if role == "tool":
            out.append({"role": "tool", "tool_call_id": m.get("tool_call_id") or _new_id(),
                        "content": str(m.get("content") or "")})
        elif role == "assistant" and m.get("tool_calls"):
            out.append({"role": "assistant", "content": m.get("content") or None, "tool_calls": [
                {"id": c.get("id") or _new_id(), "type": "function",
                 "function": {"name": c["function"]["name"],
                              "arguments": json.dumps(c["function"].get("arguments") or {})}}
                for c in m["tool_calls"]]})
        else:
            out.append({"role": role or "user", "content": str(m.get("content") or "")})
    return out


async def _openai_step(target: Target, messages: list[dict], tools: list[dict] | None,
                       temperature: float, step: _Step) -> None:
    payload: dict = {"model": target.model, "messages": to_openai_messages(messages), "stream": True,
                     "temperature": temperature}
    if tools:
        payload["tools"] = tools
    pending: dict[int, dict] = {}            # tool calls arrive in fragments, keyed by index
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        async with client.stream("POST", f"{target.base_url}/chat/completions",
                                 headers=_openai_headers(target.api_key), json=payload) as response:
            if response.status_code >= 400:
                await response.aread()
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                chunk = line[6:].strip()
                if chunk == "[DONE]":
                    break
                try:
                    data = json.loads(chunk)
                except json.JSONDecodeError:
                    continue
                if data.get("error"):
                    raise RuntimeError(f"{target.provider} error: {data['error']}")
                for choice in data.get("choices") or []:
                    delta = choice.get("delta") or {}
                    await step.text(delta.get("content") or "")
                    for frag in delta.get("tool_calls") or []:
                        slot = pending.setdefault(int(frag.get("index") or 0), {"id": "", "name": "", "args": ""})
                        fn = frag.get("function") or {}
                        slot["id"] = frag.get("id") or slot["id"]
                        slot["name"] = fn.get("name") or slot["name"]
                        slot["args"] += fn.get("arguments") or ""
    for _, slot in sorted(pending.items()):
        if slot["name"]:
            step.turn.tool_calls.append(ToolCall(slot["id"] or _new_id(), slot["name"], _parse_arguments(slot["args"])))


# ── Anthropic Messages API ────────────────────────────────────────────────────

_ANTHROPIC_ID_RE = re.compile(r"[^a-zA-Z0-9_-]")


def _anthropic_id(value: str | None) -> str:
    return _ANTHROPIC_ID_RE.sub("_", value or "") or _new_id()


def to_anthropic(messages: list[dict]) -> tuple[str, list[dict]]:
    """(system prompt, messages) in Anthropic's shape: tool calls as tool_use blocks, results as
    tool_result blocks in a user turn, and consecutive turns of one role merged."""
    system_parts: list[str] = []
    out: list[dict] = []

    def add(role: str, blocks: list[dict]) -> None:
        blocks = [b for b in blocks if b.get("type") != "text" or b.get("text")]
        if not blocks:
            return
        if out and out[-1]["role"] == role:
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": role, "content": blocks})

    for m in messages:
        role, text = m.get("role"), str(m.get("content") or "")
        if role == "system":
            system_parts.append(text)
        elif role == "tool":
            add("user", [{"type": "tool_result", "tool_use_id": _anthropic_id(m.get("tool_call_id")),
                          "content": text or "(no output)"}])
        elif role == "assistant":
            add("assistant", [{"type": "text", "text": text}] + [
                {"type": "tool_use", "id": _anthropic_id(c.get("id")), "name": c["function"]["name"],
                 "input": c["function"].get("arguments") or {}}
                for c in m.get("tool_calls") or []])
        else:
            add("user", [{"type": "text", "text": text}])
    return "\n\n".join(p for p in system_parts if p), out


def to_anthropic_tools(tools: list[dict]) -> list[dict]:
    return [{"name": t["function"]["name"], "description": t["function"].get("description", ""),
             "input_schema": t["function"].get("parameters") or {"type": "object", "properties": {}}}
            for t in tools]


async def _anthropic_step(target: Target, messages: list[dict], tools: list[dict] | None,
                          temperature: float, step: _Step) -> None:
    system, converted = to_anthropic(messages)
    payload: dict = {"model": target.model, "system": system, "messages": converted, "stream": True,
                     "max_tokens": max(1024, int(settings.llm_max_output_tokens or 0)), "temperature": temperature}
    if tools:
        payload["tools"] = to_anthropic_tools(tools)
    blocks: dict[int, dict] = {}
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        async with client.stream("POST", "https://api.anthropic.com/v1/messages",
                                 headers=_anthropic_headers(target.api_key), json=payload) as response:
            if response.status_code >= 400:
                await response.aread()
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                try:
                    data = json.loads(line[6:])
                except json.JSONDecodeError:
                    continue
                kind = data.get("type")
                if kind == "error":
                    raise RuntimeError(f"Anthropic error: {data.get('error')}")
                if kind == "message_start":
                    step.tokens_in = int(((data.get("message") or {}).get("usage") or {}).get("input_tokens") or 0)
                elif kind == "content_block_start":
                    block = data.get("content_block") or {}
                    if block.get("type") == "tool_use":
                        blocks[int(data.get("index") or 0)] = {"id": block.get("id"), "name": block.get("name"),
                                                               "json": ""}
                elif kind == "content_block_delta":
                    delta = data.get("delta") or {}
                    if delta.get("type") == "text_delta":
                        await step.text(delta.get("text") or "")
                    elif delta.get("type") == "input_json_delta" and int(data.get("index") or 0) in blocks:
                        blocks[int(data.get("index") or 0)]["json"] += delta.get("partial_json") or ""
                elif kind == "message_delta":
                    step.tokens_out = int((data.get("usage") or {}).get("output_tokens") or 0)
                elif kind == "message_stop":
                    break
    for _, b in sorted(blocks.items()):
        if b.get("name"):
            step.turn.tool_calls.append(ToolCall(b.get("id") or _new_id(), b["name"], _parse_arguments(b["json"] or "{}")))


_STEPS = {"ollama": _ollama_step, "anthropic": _anthropic_step}


def _step_for(target: Target):
    return _STEPS.get(target.provider, _openai_step)


# ── one step, with failover ───────────────────────────────────────────────────

async def chat_step(
    messages: list[dict],
    tools: list[dict] | None,
    *,
    temperature: float = 0.6,
    on_token: OnToken = None,
) -> AssistantTurn:
    """One model call with tools. Streams text tokens to `on_token` as they arrive."""
    from server.services.llm.client import NoModelAvailable, describe_failure

    targets = chain(tools=True)
    if not targets:
        raise NoModelAvailable("No configured model can call tools (llm_provider and llm_fallback_chain).")

    for attempt, target in enumerate(targets, 1):
        step = _Step(on_token)
        span = tracer.start("llm_call", kind="tools", provider=target.provider, model=target.model,
                            attempt=attempt, tools_offered=len(tools or []))
        error: BaseException | None = None
        try:
            await _step_for(target)(target, messages, tools, temperature, step)
            mark_ok(target)
            break
        except BaseException as exc:
            if isinstance(exc, asyncio.CancelledError):
                raise
            error = exc
            span.record(failure=describe_failure(exc))
            mark_failed(target)
            if step.started or attempt == len(targets):
                raise
            logger.warning("Tool step on %s failed (%s); trying %s", target.label(), describe_failure(exc),
                           targets[attempt].label())
        finally:
            span.record(tokens_in=step.tokens_in, tokens_out=step.tokens_out, tool_calls=len(step.turn.tool_calls))
            tracer.end(span, error)

    turn = step.turn
    turn.content = "".join(step.parts)
    if not turn.tool_calls and tools:
        known = {t["function"]["name"] for t in tools}
        turn.content, turn.tool_calls = calls_from_text(turn.content, known)
        if turn.tool_calls:
            logger.info("Recovered %d tool call(s) written as text", len(turn.tool_calls))
    return turn
