"""Where an LLM call goes: the active model, and what to try next when it fails.

A Target is one concrete endpoint (provider + model + server/key). Nothing here
changes `settings`: the configuration in `settings` / `.env` is only read.

    primary()  the model to use now: the selector's pick when llm_auto_select is on
               (server/services/llm/selector.py), else llm_provider as configured.
    chain()    primary, then the best model on each other reachable Ollama server,
               then the cloud fallbacks. Cloud fallbacks are only ever used when
               configured: llm_fallback_chain (e.g. "openai-compatible,anthropic"),
               or llm_fallback_provider when llm_auto_select=true. Chats never leave
               the user's machines unless they asked for that.

Failover (llm/client.py, llm/tool_calling.py) walks chain(), skipping targets that
failed in the last COOLDOWN_SECONDS unless every target has.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from server.config import settings

COOLDOWN_SECONDS = 30.0

# Providers that speak the OpenAI chat-completions protocol, and their fixed endpoints.
OPENAI_STYLE = {"openai-compatible", "nvidia-nim", "groq", "mistral"}
_FIXED_URLS = {"groq": "https://api.groq.com/openai/v1", "mistral": "https://api.mistral.ai/v1"}
# Native function calling implemented in llm/tool_calling.py.
TOOL_PROVIDERS = {"ollama", "anthropic"} | OPENAI_STYLE


@dataclass(frozen=True)
class Target:
    provider: str
    model: str
    base_url: str = ""
    api_key: str = ""
    always_thinks: bool = False     # Ollama thinking-only model (selector.py)
    tools: bool = True              # the model can call tools natively

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.provider, self.base_url, self.model)

    @property
    def supports_tools(self) -> bool:
        return self.tools and self.provider in TOOL_PROVIDERS

    def label(self) -> str:
        where = f" @ {self.base_url}" if self.provider == "ollama" else ""
        return f"{self.provider}:{self.model}{where}"


def _norm(provider: str) -> str:
    return (provider or "").strip().lower()


def configured(provider: str) -> Target | None:
    """The target for a provider as configured in settings, or None if it can't be used (no key)."""
    p = _norm(provider)
    s = settings
    if p == "ollama":
        return Target("ollama", s.ollama_model, s.ollama_base_url.rstrip("/"))
    if p == "openai-compatible":
        ok = s.openai_api_key and s.openai_base_url and s.openai_model
        return Target(p, s.openai_model, s.openai_base_url.rstrip("/"), s.openai_api_key) if ok else None
    if p == "nvidia-nim":
        ok = s.nvidia_nim_api_key and s.nvidia_nim_base_url and s.nvidia_nim_model
        return Target(p, s.nvidia_nim_model, s.nvidia_nim_base_url.rstrip("/"), s.nvidia_nim_api_key) if ok else None
    if p in ("groq", "mistral"):
        key, model = getattr(s, f"{p}_api_key"), getattr(s, f"{p}_model")
        return Target(p, model, _FIXED_URLS[p], key) if key else None
    if p == "anthropic":
        return Target(p, s.anthropic_model, "https://api.anthropic.com", s.anthropic_api_key, tools=True) \
            if s.anthropic_api_key else None
    if p == "google":
        return Target(p, s.google_model, "https://generativelanguage.googleapis.com", s.google_api_key,
                      tools=False) if s.google_api_key else None
    if p == "cohere":
        return Target(p, s.cohere_model, "https://api.cohere.com", s.cohere_api_key, tools=False) \
            if s.cohere_api_key else None
    return None


def _ollama_target(server: str, model: str) -> Target:
    """An Ollama target, with what the selector learned about the model (tools, thinking-only)."""
    from server.services.llm import selector
    known = next((c for c in selector.state.candidates if c.server == server and c.model == model), None)
    if known is not None:
        return Target("ollama", model, server, always_thinks=known.always_thinks, tools=known.tools)
    return Target("ollama", model, server)


def primary() -> Target:
    from server.services.llm import selector
    if selector.enabled():
        choice = selector.current_choice()
        if choice is not None:
            return choice
    target = configured(settings.llm_provider)
    if target is None:
        # Configured provider has no key: say so in the label instead of crashing on attribute access.
        return Target(_norm(settings.llm_provider) or "ollama", "", "")
    if target.provider == "ollama":
        return _ollama_target(target.base_url, target.model)
    return target


def _fallback_providers() -> list[str]:
    from server.services.llm import selector
    chain = [_norm(p) for p in (settings.llm_fallback_chain or "").split(",") if p.strip()]
    if not chain and selector.fallback_allowed() and settings.llm_fallback_provider:
        chain = [_norm(settings.llm_fallback_provider)]
    return chain


def chain(*, tools: bool = False) -> list[Target]:
    """Targets to try in order. tools=True keeps only those that can call tools natively."""
    from server.services.llm import selector

    first = primary()
    ordered: list[Target] = [first]
    if selector.enabled():
        # The best model on each other reachable Ollama server, in ranking order.
        seen_servers = {first.base_url} if first.provider == "ollama" else set()
        for c in selector.ranked_candidates():
            if c.server not in seen_servers and c.server not in selector.state.unreachable:
                seen_servers.add(c.server)
                ordered.append(Target("ollama", c.model, c.server, always_thinks=c.always_thinks, tools=c.tools))
    for p in _fallback_providers():
        t = configured(p)
        if t is not None:
            ordered.append(t)

    unique: list[Target] = []
    for t in ordered:
        if t.model and t.key not in {u.key for u in unique} and (not tools or t.supports_tools):
            unique.append(t)
    healthy = [t for t in unique if is_healthy(t)]
    return healthy or unique


# ── the active Ollama server, for code that talks to Ollama directly ─────────

def ollama_base_url() -> str:
    """The Ollama server in use (the selector's pick), for vision, coding and other direct Ollama calls."""
    first = primary()
    if first.provider == "ollama" and first.base_url:
        return first.base_url
    return settings.ollama_base_url.rstrip("/")


def ollama_model() -> str:
    first = primary()
    return first.model if first.provider == "ollama" and first.model else settings.ollama_model


# ── health: skip a target that just failed ───────────────────────────────────

_down_until: dict[tuple[str, str, str], float] = {}


def mark_failed(target: Target) -> None:
    _down_until[target.key] = time.monotonic() + COOLDOWN_SECONDS
    if target.provider == "ollama":
        from server.services.llm import selector
        selector.on_connect_error()          # re-probe the servers soon


def mark_ok(target: Target) -> None:
    _down_until.pop(target.key, None)


def is_healthy(target: Target) -> bool:
    until = _down_until.get(target.key)
    return until is None or until <= time.monotonic()


def health() -> list[dict]:
    now = time.monotonic()
    return [{"target": f"{p}:{m}" + (f" @ {u}" if p == "ollama" else ""), "retry_in_s": round(until - now, 1)}
            for (p, u, m), until in _down_until.items() if until > now]
