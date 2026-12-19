"""Luna LLM layer.

    client.py         LLMClient (`ollama`): stream_chat / complete / embed, with per-request failover
    targets.py        which model a call goes to (primary) and what to try next (chain), target health
    selector.py       probes the Ollama servers and picks the best model (llm_auto_select)
    providers.py      one streaming + completion call per provider, given a Target
    tool_calling.py   one native tool-calling step (agent loop): Ollama, OpenAI-style APIs, Anthropic
    context_window.py token estimates and fitting history into the context window
    gpu_priority.py   chat gets the GPU before the vision model
"""
from server.services.llm.providers import _TIMEOUT, _provider
from server.services.llm.client import LLMClient, ollama

__all__ = ["LLMClient", "ollama", "_TIMEOUT", "_provider"]
