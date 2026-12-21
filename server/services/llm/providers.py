"""Per-provider streaming and completion calls. Each takes the Target to call (llm/targets.py).

No function here reads which provider or model is active: the caller passes the
target, so failover (llm/client.py) can try the next one with the same request.
"""
from __future__ import annotations

import json
from typing import AsyncGenerator

import httpx

from server.config import settings
from server.services.llm.context_window import _clip_middle, estimate_tokens, fit_context
from server.services.llm.targets import Target

_TIMEOUT = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=5.0)
ANTHROPIC_VERSION = "2023-06-01"


def _openai_headers(api_key: str) -> dict[str, str]:
    h = {"Content-Type": "application/json"}
    if api_key:
        h["Authorization"] = f"Bearer {api_key}"
    return h


def _anthropic_headers(api_key: str) -> dict[str, str]:
    return {"x-api-key": api_key, "anthropic-version": ANTHROPIC_VERSION, "content-type": "application/json"}


def _provider() -> str:
    """The active provider (kept for callers that only need the name)."""
    from server.services.llm.targets import primary
    return primary().provider


def _plain(messages: list[dict]) -> list[dict]:
    """role + text only: what every provider accepts."""
    return [{"role": m.get("role", "user"), "content": str(m.get("content") or "")} for m in messages]


# ── streaming ─────────────────────────────────────────────────────────────────

async def stream_ollama(
    target: Target,
    messages: list[dict],
    system_prompt: str,
    *,
    num_ctx: int | None = None,
    num_predict: int | None = None,
    temperature: float = 0.7,
) -> AsyncGenerator[str, None]:
    # Fixed window (Ollama reloads the model when num_ctx changes) and an
    # explicit fit so Ollama never truncates the prompt on its own. Callers that
    # already fitted (the chat pipeline) pass through unchanged.
    from server.services.llm import selector

    ctx = num_ctx or settings.llm_context_window
    max_output = num_predict or settings.llm_max_output_tokens
    think, predict = selector.think_options(target.always_thinks, max_output)
    fitted = fit_context(system_prompt, messages, context_window=ctx, max_output_tokens=max_output)
    full_messages = [{"role": "system", "content": fitted.system_prompt}] + fitted.messages
    options = {
        "temperature": temperature,
        "top_p": 0.9,
        "repeat_penalty": 1.1,
        "num_ctx": ctx,
        "num_predict": predict,
    }
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        async with client.stream(
            "POST",
            f"{target.base_url}/api/chat",
            json={"model": target.model, "messages": full_messages, "stream": True, "think": think,
                  "options": options},
        ) as response:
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
                content = data.get("message", {}).get("content", "")
                if content:
                    yield content
                if data.get("done"):
                    break


async def stream_openai(
    target: Target,
    messages: list[dict],
    system_prompt: str,
    *,
    temperature: float = 0.7,
    **_ignored,
) -> AsyncGenerator[str, None]:
    """OpenAI chat completions protocol: OpenAI/OpenRouter, NVIDIA NIM, Groq, Mistral."""
    payload = {
        "model": target.model,
        "messages": [{"role": "system", "content": system_prompt}] + _plain(messages),
        "stream": True,
        "temperature": temperature,
    }
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        async with client.stream(
            "POST", f"{target.base_url}/chat/completions", headers=_openai_headers(target.api_key), json=payload,
        ) as response:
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
                choices = data.get("choices") or [{}]
                content = (choices[0].get("delta") or {}).get("content") or ""
                if content:
                    yield content


async def stream_anthropic(
    target: Target,
    messages: list[dict],
    system_prompt: str,
    *,
    temperature: float = 0.7,
    **_ignored,
) -> AsyncGenerator[str, None]:
    """Anthropic Messages API with server-sent events streaming."""
    payload = {
        "model": target.model,
        "system": system_prompt,
        "messages": [m for m in _plain(messages) if m["role"] in ("user", "assistant")],
        "max_tokens": 8192,
        "stream": True,
        "temperature": temperature,
    }
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        async with client.stream(
            "POST", "https://api.anthropic.com/v1/messages", headers=_anthropic_headers(target.api_key), json=payload,
        ) as response:
            if response.status_code >= 400:
                await response.aread()
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                chunk = line[6:].strip()
                if not chunk:
                    continue
                try:
                    data = json.loads(chunk)
                except json.JSONDecodeError:
                    continue
                if data.get("type") == "content_block_delta":
                    text = data.get("delta", {}).get("text", "")
                    if text:
                        yield text
                elif data.get("type") == "error":
                    raise RuntimeError(f"Anthropic error: {data.get('error')}")
                elif data.get("type") == "message_stop":
                    break


async def stream_google(
    target: Target,
    messages: list[dict],
    system_prompt: str,
    *,
    temperature: float = 0.7,
    num_predict: int | None = None,
    **_ignored,
) -> AsyncGenerator[str, None]:
    """Google Gemini REST API with streaming."""
    contents = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                for m in _plain(messages) if m["role"] != "system"]
    payload = {
        "contents": contents,
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "generationConfig": {"temperature": temperature, "maxOutputTokens": max(1024, num_predict or 0)},
    }
    url = f"{target.base_url}/v1beta/models/{target.model}:streamGenerateContent?alt=sse"
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        async with client.stream("POST", url, json=payload, headers={"x-goog-api-key": target.api_key}) as response:
            if response.status_code >= 400:
                await response.aread()
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                chunk = line[6:].strip()
                if not chunk:
                    continue
                try:
                    data = json.loads(chunk)
                except json.JSONDecodeError:
                    continue
                for candidate in data.get("candidates", []):
                    for part in candidate.get("content", {}).get("parts", []):
                        text = part.get("text", "")
                        if text:
                            yield text


async def stream_cohere(
    target: Target,
    messages: list[dict],
    system_prompt: str,
    *,
    temperature: float = 0.7,
    **_ignored,
) -> AsyncGenerator[str, None]:
    """Cohere Chat API v2 with streaming."""
    cohere_messages = [{"role": "system", "content": system_prompt}] + [
        {"role": "assistant" if m["role"] == "assistant" else "user", "content": m["content"]}
        for m in _plain(messages) if m["role"] != "system"]
    payload = {"model": target.model, "messages": cohere_messages, "stream": True, "temperature": temperature}
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        async with client.stream(
            "POST", f"{target.base_url}/v2/chat", headers=_openai_headers(target.api_key), json=payload,
        ) as response:
            if response.status_code >= 400:
                await response.aread()
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if not chunk:
                    continue
                try:
                    data = json.loads(chunk)
                except json.JSONDecodeError:
                    continue
                event_type = data.get("type", "")
                if event_type == "content-delta":
                    text = data.get("delta", {}).get("message", {}).get("content", {}).get("text", "")
                    if text:
                        yield text
                elif event_type == "message-end":
                    break


def stream_for(target: Target, messages: list[dict], system_prompt: str, **options) -> AsyncGenerator[str, None]:
    if target.provider == "ollama":
        return stream_ollama(target, messages, system_prompt, **options)
    if target.provider == "anthropic":
        return stream_anthropic(target, messages, system_prompt, **options)
    if target.provider == "google":
        return stream_google(target, messages, system_prompt, **options)
    if target.provider == "cohere":
        return stream_cohere(target, messages, system_prompt, **options)
    return stream_openai(target, messages, system_prompt, **options)


# ── non-streaming completions ─────────────────────────────────────────────────

async def complete_ollama(target: Target, prompt: str, system: str, temperature: float) -> str:
    from server.services.llm import selector

    ctx = settings.llm_context_window
    max_output = settings.llm_max_output_tokens
    room = ctx - max_output - 256 - estimate_tokens(system)
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": _clip_middle(prompt, max(512, room))})
    think, predict = selector.think_options(target.always_thinks, max_output)
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        r = await client.post(
            f"{target.base_url}/api/chat",
            json={"model": target.model, "messages": messages, "stream": False, "think": think,
                  "options": {"temperature": temperature, "num_ctx": ctx, "num_predict": predict}},
        )
        r.raise_for_status()
        return r.json().get("message", {}).get("content", "")


async def complete_openai(target: Target, prompt: str, system: str, temperature: float) -> str:
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        r = await client.post(
            f"{target.base_url}/chat/completions",
            headers=_openai_headers(target.api_key),
            json={"model": target.model, "messages": messages, "stream": False, "temperature": temperature},
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"].get("content") or ""


async def complete_anthropic(target: Target, prompt: str, system: str, temperature: float) -> str:
    payload = {
        "model": target.model,
        "system": system or "You are a helpful assistant.",
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 4096,
        "temperature": temperature,
    }
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        r = await client.post("https://api.anthropic.com/v1/messages",
                              headers=_anthropic_headers(target.api_key), json=payload)
        r.raise_for_status()
        return "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")


async def complete_google(target: Target, prompt: str, system: str, temperature: float) -> str:
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "systemInstruction": {"parts": [{"text": system}]},
        "generationConfig": {"temperature": temperature, "maxOutputTokens": 512},
    }
    url = f"{target.base_url}/v1beta/models/{target.model}:generateContent"
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        r = await client.post(url, json=payload, headers={"x-goog-api-key": target.api_key})
        r.raise_for_status()
        candidates = r.json().get("candidates", [])
        if candidates:
            return "".join(p.get("text", "") for p in candidates[0].get("content", {}).get("parts", []))
        return ""


async def complete_cohere(target: Target, prompt: str, system: str, temperature: float) -> str:
    """Cohere has no OpenAI-style /chat/completions at its v2 address: use its own chat API."""
    return "".join([t async for t in stream_cohere(target, [{"role": "user", "content": prompt}], system,
                                                   temperature=temperature)])


async def complete_for(target: Target, prompt: str, system: str, temperature: float) -> str:
    if target.provider == "ollama":
        return await complete_ollama(target, prompt, system, temperature)
    if target.provider == "anthropic":
        return await complete_anthropic(target, prompt, system, temperature)
    if target.provider == "google":
        return await complete_google(target, prompt, system, temperature)
    if target.provider == "cohere":
        return await complete_cohere(target, prompt, system, temperature)
    return await complete_openai(target, prompt, system, temperature)
