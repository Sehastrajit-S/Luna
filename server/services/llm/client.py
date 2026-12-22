"""LLMClient — streaming + completion over every provider, with per-request failover.

Each call walks targets.chain(): the active model first, then the best model on
the other Ollama servers, then any configured cloud fallback. A target that
fails before producing any output is marked unhealthy for a short cooldown and
the same request goes to the next one. Once a reply has started streaming it is
never switched mid-answer: a failure then is raised to the caller.

Every attempt is a telemetry span (server/services/diagnostics/telemetry.py): provider,
model, attempt number, latency, success, and token counts (estimated: the
streaming APIs don't all report usage).
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import aclosing
from typing import AsyncGenerator

import httpx

from server.config import settings
from server.services.llm.context_window import estimate_tokens
from server.services.llm.providers import _TIMEOUT, _openai_headers, complete_for, stream_for
from server.services.llm.targets import Target, chain, configured, mark_failed, mark_ok, ollama_base_url, primary
from server.services.diagnostics.telemetry import tracer

logger = logging.getLogger(__name__)


class NoModelAvailable(RuntimeError):
    """No configured target can take the call (nothing configured, or a cloud key is missing)."""


def _prompt_tokens(messages: list[dict], system: str) -> int:
    return estimate_tokens(system or "") + sum(estimate_tokens(str(m.get("content") or "")) for m in messages)


def _is_error(exc: BaseException) -> bool:
    """A caller that stops reading early (or is cancelled) is not a failed call."""
    return not isinstance(exc, (GeneratorExit, asyncio.CancelledError))


def describe_failure(exc: BaseException) -> str:
    """Short, secret-free reason for logs and spans: unreachable, timeout, rate limited, auth, …"""
    if isinstance(exc, httpx.ConnectError):
        return "unreachable"
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        kind = {401: "auth failed", 403: "forbidden", 404: "model not found", 429: "rate limited"}.get(code)
        return f"{kind or ('server error' if code >= 500 else 'bad request')} ({code})"
    return type(exc).__name__


def _targets() -> list[Target]:
    targets = chain()
    if not targets:
        first = primary()
        raise NoModelAvailable(f"No LLM is available: llm_provider '{first.provider}' is not configured "
                               "(missing model or API key in .env).")
    return targets


class LLMClient:
    """Unified streaming + completion client. Which model is used comes from llm/targets.py at call time."""

    def __init__(self):
        self.timeout = _TIMEOUT

    @property
    def provider(self) -> str:
        return primary().provider

    @property
    def model(self) -> str:
        return primary().model

    async def is_available(self) -> bool:
        target = primary()
        if target.provider == "ollama":
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(3.0)) as client:
                    r = await client.get(f"{target.base_url}/api/tags")
                    return r.status_code == 200
            except (httpx.HTTPError, OSError) as e:
                logger.debug("Ollama availability check failed: %s", e)
                return False
        return configured(target.provider) is not None

    # ── streaming ──────────────────────────────────────────────────────────────

    def stream_chat(
        self,
        messages: list[dict],
        system_prompt: str,
        *,
        num_ctx: int | None = None,
        num_predict: int | None = None,
        temperature: float = 0.7,
    ) -> AsyncGenerator[str, None]:
        """An async generator of reply tokens. Iterate it with `async for`; don't await it."""
        options = {"num_ctx": num_ctx, "num_predict": num_predict, "temperature": temperature}
        return self._stream(messages, system_prompt, options)

    async def _stream(self, messages: list[dict], system_prompt: str, options: dict) -> AsyncGenerator[str, None]:
        targets = _targets()
        tokens_in = _prompt_tokens(messages, system_prompt)
        for attempt, target in enumerate(targets, 1):
            span = tracer.start("llm_call", kind="stream", provider=target.provider, model=target.model,
                                attempt=attempt, tokens_in=tokens_in, tokens_estimated=True)
            parts: list[str] = []
            error: BaseException | None = None
            try:
                async with aclosing(stream_for(target, messages, system_prompt, **options)) as gen:
                    async for token in gen:
                        parts.append(token)
                        yield token
                mark_ok(target)
                return
            except BaseException as exc:
                if not _is_error(exc):
                    raise
                error = exc
                mark_failed(target)
                if parts or attempt == len(targets):
                    raise
                logger.warning("LLM %s failed (%s); trying %s", target.label(), describe_failure(exc),
                               targets[attempt].label())
            finally:
                span.record(tokens_out=estimate_tokens("".join(parts)))
                if error is not None:
                    span.record(failure=describe_failure(error))
                tracer.end(span, error)

    # ── completion ─────────────────────────────────────────────────────────────

    async def complete(self, prompt: str, system: str = "", temperature: float = 0.3) -> str:
        targets = _targets()
        tokens_in = estimate_tokens(system or "") + estimate_tokens(prompt or "")
        for attempt, target in enumerate(targets, 1):
            span = tracer.start("llm_call", kind="complete", provider=target.provider, model=target.model,
                                attempt=attempt, tokens_in=tokens_in, tokens_estimated=True)
            error: BaseException | None = None
            try:
                reply = await complete_for(target, prompt, system, temperature)
                span.record(tokens_out=estimate_tokens(reply or ""))
                mark_ok(target)
                return reply
            except BaseException as exc:
                if not _is_error(exc):
                    raise
                error = exc
                span.record(failure=describe_failure(exc))
                mark_failed(target)
                if attempt == len(targets):
                    raise
                logger.warning("LLM %s failed (%s); trying %s", target.label(), describe_failure(exc),
                               targets[attempt].label())
            finally:
                tracer.end(span, error)
        raise NoModelAvailable("No LLM is available.")       # unreachable: the loop returns or raises

    # ── embeddings ─────────────────────────────────────────────────────────────

    async def embed(self, text: str) -> list[float]:
        hosted = (settings.embedding_provider.strip().lower() == "openai-compatible" and bool(settings.openai_api_key))
        span = tracer.start("llm_embed", provider="openai-compatible" if hosted else "ollama",
                            model=settings.openai_embed_model if hosted else settings.ollama_embed_model,
                            tokens_in=estimate_tokens(text or ""), tokens_estimated=True)
        error: BaseException | None = None
        try:
            return await self._embed(text, hosted)
        except BaseException as exc:
            error = exc if _is_error(exc) else None
            raise
        finally:
            tracer.end(span, error)

    async def _embed(self, text: str, hosted: bool) -> list[float]:
        if hosted:
            try:
                async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                    r = await client.post(
                        f"{settings.openai_base_url.rstrip('/')}/embeddings",
                        headers=_openai_headers(settings.openai_api_key),
                        json={"model": settings.openai_embed_model, "input": text},
                    )
                    r.raise_for_status()
                    data = r.json()
                    return data.get("data", [{}])[0].get("embedding", [])
            except httpx.HTTPError as exc:
                # Memory is an enhancement, not a reason to lose chat.
                # Fall through to the local embedding model when the
                # hosted provider is rate-limited or unavailable.
                logger.warning("OpenAI embeddings unavailable; using local fallback: %s", exc)

        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            r = await client.post(
                f"{settings.ollama_embed_base_url or ollama_base_url()}/api/embed",
                # On the GPU PC's CPU: the embedding model is tiny, and on the GPU it was evicted by the chat
                # and vision models and reloaded every time (9 s per memory lookup).
                json={"model": settings.ollama_embed_model, "input": text, "keep_alive": "60m",
                      "options": {"num_gpu": 0}},
            )
            if r.status_code == 200:
                data = r.json()
                if "embeddings" in data:
                    return data["embeddings"][0]
                return data.get("embedding", [])
        return []


# Keep the historical import name so existing routers/services need zero churn.
ollama = LLMClient()
