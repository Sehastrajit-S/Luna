"""User-editable settings: schema, masked reads, validated writes to .env.

One service for every UI (desktop, web). The schema says what can be changed,
how (text / number / select / secret / toggle) and what's allowed; secrets are
never returned in full; writes merge into the env file that actually defines
each key (so .env.personal overrides keep working) and reload settings live.
"""
from __future__ import annotations

import logging
import re
import secrets
from pathlib import Path

import httpx

from server.config import BASE_DIR, DATA_DIR, _env_files, reload_settings, settings
from server.services.llm import targets as llm_targets

logger = logging.getLogger(__name__)

_LLM_PROVIDERS = ["ollama", "openai-compatible", "nvidia-nim", "anthropic", "google", "groq", "cohere", "mistral"]
_STT_MODELS = ["distil-large-v3.5", "large-v3-turbo", "distil-medium.en", "small.en", "base.en"]

# key, label, section, type, extra
SCHEMA: list[dict] = [
    {"key": "user_name", "label": "Your name", "section": "General", "type": "text",
     "help": "What Luna calls you."},
    {"key": "weather_city", "label": "Home city", "section": "General", "type": "text",
     "help": "Used for weather and “near me” searches."},
    {"key": "weather_timezone", "label": "Time zone", "section": "General", "type": "text",
     "help": "IANA name, e.g. America/Phoenix."},

    {"key": "access_mode", "label": "Use Luna on", "section": "General", "type": "select",
     "options": ["local", "tailscale"],
     "option_labels": {"local": "This device only", "tailscale": "All my devices (Tailscale)"},
     "help": "With Tailscale, links to Luna and her add-ons (SearXNG, Langfuse) use your tailnet address, "
             "so they open on your phone and other computers too."},
    {"key": "public_url", "label": "Tailscale address", "section": "General", "type": "text",
     "show_when": {"access_mode": "tailscale"},
     "help": "Where your devices reach Luna, e.g. https://my-server.my-tailnet.ts.net:8899 "
             "(printed by `luna serve --tailscale`)."},
    {"key": "browser_profile", "label": "Browser profile", "section": "General", "type": "text",
     "help": "Chrome profile Luna opens websites in, so it skips Chrome's “Who's using Chrome?” screen. A profile name, "
             "account name or email domain (e.g. Work, acme). Empty: the profile you used last."},

    {"key": "ui_theme", "label": "Theme", "section": "Appearance", "type": "select",
     "options": ["light", "dark", "system"],
     "option_labels": {"light": "Light", "dark": "Dark", "system": "Match this device"},
     "help": "Dark is calm charcoal with serif titles. “Match this device” follows your system setting."},
    {"key": "show_personality_panel", "label": "Luna's mood", "section": "Appearance", "type": "toggle",
     "help": "Show Luna's mood at the bottom of the side bar. It opens the mood page."},

    {"key": "llm_provider", "label": "AI provider", "section": "AI model", "type": "select", "options": _LLM_PROVIDERS},
    {"key": "ollama_model", "label": "Chat model (Ollama)", "section": "AI model", "type": "select",
     "options_from": "ollama_models"},
    {"key": "laya_enabled", "label": "Laya (fast intent and feeling reader)", "section": "AI model", "type": "toggle",
     "restart": True, "help": "Runs a small 0.8B model on this computer to read how you feel and what you want. "
                              "The first start downloads about 2.5 GB; it uses about 2 GB of memory."},
    {"key": "vision_model", "label": "Image model (Ollama)", "section": "AI model", "type": "select",
     "options_from": "ollama_models", "help": "Reads attached images."},
    {"key": "ollama_base_url", "label": "Ollama URL", "section": "AI model", "type": "text"},
    {"key": "ollama_embed_model", "label": "Memory model (Ollama)", "section": "AI model", "type": "text"},
    {"key": "llm_context_window", "label": "Context window (tokens)", "section": "AI model", "type": "number",
     "min": 2048, "max": 131072, "step": 1024, "help": "Bigger remembers more of long chats but uses more GPU memory."},
    {"key": "openai_api_key", "label": "OpenAI-compatible API key", "section": "AI model", "type": "secret"},
    {"key": "openai_model", "label": "OpenAI-compatible model", "section": "AI model", "type": "text"},
    {"key": "openai_base_url", "label": "OpenAI-compatible server URL", "section": "AI model", "type": "text"},
    {"key": "anthropic_api_key", "label": "Anthropic API key", "section": "AI model", "type": "secret"},
    {"key": "anthropic_model", "label": "Anthropic model", "section": "AI model", "type": "text"},
    {"key": "google_api_key", "label": "Google API key", "section": "AI model", "type": "secret"},
    {"key": "google_model", "label": "Google model", "section": "AI model", "type": "text"},
    {"key": "groq_api_key", "label": "Groq API key", "section": "AI model", "type": "secret"},
    {"key": "groq_model", "label": "Groq model", "section": "AI model", "type": "text"},
    {"key": "mistral_api_key", "label": "Mistral API key", "section": "AI model", "type": "secret"},
    {"key": "mistral_model", "label": "Mistral model", "section": "AI model", "type": "text"},
    {"key": "cohere_api_key", "label": "Cohere API key", "section": "AI model", "type": "secret"},
    {"key": "cohere_model", "label": "Cohere model", "section": "AI model", "type": "text"},
    {"key": "nvidia_nim_api_key", "label": "NVIDIA NIM API key", "section": "AI model", "type": "secret"},
    {"key": "nvidia_nim_model", "label": "NVIDIA NIM model", "section": "AI model", "type": "text"},
    {"key": "nvidia_nim_base_url", "label": "NVIDIA NIM server URL", "section": "AI model", "type": "text"},

    {"key": "stt_provider", "label": "Speech-to-text", "section": "Voice", "type": "select",
     "options": ["whisper", "elevenlabs"], "help": "whisper = local and free; elevenlabs = cloud."},
    {"key": "stt_model", "label": "Whisper model", "section": "Voice", "type": "select", "options": _STT_MODELS,
     "restart": True, "help": "distil-large-v3.5 is the most accurate for English."},
    {"key": "tts_provider", "label": "Text-to-speech", "section": "Voice", "type": "select",
     "options": ["local", "edge", "elevenlabs", "pyttsx3"],
     "help": "local = Kokoro on your GPU PC (free, fastest); edge = free online; elevenlabs = cloud, paid."},
    {"key": "tts_local_voice", "label": "Local voice", "section": "Voice", "type": "select",
     "options": ["af_heart", "af_bella", "af_nicole", "af_sky", "bf_emma", "bf_isabella", "am_michael", "am_fenrir", "bm_george"]},
    {"key": "elevenlabs_api_key", "label": "ElevenLabs API key", "section": "Voice", "type": "secret"},
    {"key": "elevenlabs_voice_id", "label": "ElevenLabs voice ID", "section": "Voice", "type": "text"},

    {"key": "project_roots", "label": "Project folders", "section": "Coding", "type": "text",
     "help": "Folders holding your code projects, separated by ; (e.g. E:\\Projects). Luna can read files in them, "
             "never change them, and open Claude Code there after you say yes."},

    {"key": "github_token", "label": "GitHub token", "section": "Integrations", "type": "secret",
     "help": "Repository read access (and PR write access for PR features)."},
    {"key": "github_default_repo", "label": "Default GitHub repo", "section": "Integrations", "type": "text",
     "pattern": r"^$|^[\w.-]+/[\w.-]+$", "help": "owner/name"},
    {"key": "spotify_client_id", "label": "Spotify client ID", "section": "Integrations", "type": "text"},
    {"key": "spotify_client_secret", "label": "Spotify client secret", "section": "Integrations", "type": "secret"},
    {"key": "google_workspace_client_id", "label": "Google Workspace OAuth client ID", "section": "Integrations", "type": "text"},
    {"key": "google_workspace_client_secret", "label": "Google Workspace OAuth client secret", "section": "Integrations", "type": "secret"},
    {"key": "searxng_url", "label": "SearXNG URL", "section": "Integrations", "type": "text", "open_link": True,
     "help": "Your own SearXNG for every web search, as Luna reaches it, e.g. http://127.0.0.1:8888. "
             "Empty: DuckDuckGo (also the fallback). Set up: deploy/searxng."},
    {"key": "serpapi_api_key", "label": "SerpApi key (store prices)", "section": "Integrations", "type": "secret",
     "help": "Compares prices at Walmart, Costco, Target, Sam's Club and Safeway. Free key at serpapi.com (100 searches a month)."},
    {"key": "shopping_location", "label": "Shopping location", "section": "Integrations", "type": "text",
     "help": "City for local prices, e.g. Phoenix, Colorado, United States. Leave empty for online prices."},
    {"key": "langfuse_url", "label": "Langfuse URL", "section": "Monitoring", "type": "text", "open_link": True,
     "help": "Your Langfuse server as Luna reaches it, e.g. http://127.0.0.1:3100. Set up: deploy/langfuse. "
             "Luna sends model, memory and tool timings and token counts, never message text."},
    {"key": "langfuse_public_key", "label": "Langfuse public key", "section": "Monitoring", "type": "text",
     "pattern": r"^$|^pk-lf-\S+$", "help": "pk-lf-…"},
    {"key": "langfuse_secret_key", "label": "Langfuse secret key", "section": "Monitoring", "type": "secret"},
]
_BY_KEY = {field["key"]: field for field in SCHEMA}
TOKEN_PATH = DATA_DIR / "local_api_token"


class SettingsError(ValueError):
    pass


# ── Local access token (guards writes against web pages hitting localhost) ────

def local_api_token() -> str:
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not TOKEN_PATH.exists():
        TOKEN_PATH.write_text(secrets.token_urlsafe(32), encoding="utf-8")
    return TOKEN_PATH.read_text(encoding="utf-8").strip()


def token_ok(candidate: str | None) -> bool:
    return bool(candidate) and secrets.compare_digest(candidate.strip(), local_api_token())


# ── Reading ──────────────────────────────────────────────────────────────────

def _mask(value: str) -> str:
    return f"••••{value[-4:]}" if len(value) > 8 else ("••••" if value else "")


async def _ollama_models() -> list[str]:
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            r = await client.get(f"{llm_targets.ollama_base_url()}/api/tags")
            r.raise_for_status()
            return sorted(m.get("name", "") for m in r.json().get("models", []) if m.get("name"))
    except (httpx.HTTPError, ValueError):
        return []


async def read_settings() -> dict:
    dynamic = {"ollama_models": await _ollama_models()}
    fields = []
    for spec in SCHEMA:
        value = getattr(settings, spec["key"], "")
        field = {k: v for k, v in spec.items() if k not in ("options_from", "pattern")}
        if spec["type"] == "secret":
            field["value"] = ""
            field["masked"] = _mask(str(value or ""))
            field["is_set"] = bool(value)
        else:
            field["value"] = value
        if spec.get("open_link"):
            # Where a person opens it: the tailnet address when Luna is used over Tailscale.
            field["link"] = settings.link_for(str(value or ""))
        if spec.get("options_from"):
            options = list(dynamic.get(spec["options_from"], []))
            if value and value not in options:
                options.insert(0, str(value))     # keep the current choice visible
            field["options"] = options
        fields.append(field)
    return {"fields": fields}


# ── Writing ──────────────────────────────────────────────────────────────────

def _validate(key: str, raw) -> str:
    spec = _BY_KEY.get(key)
    if spec is None:
        raise SettingsError(f"“{key}” can't be changed here.")
    value = "" if raw is None else str(raw).strip()
    if "\n" in value or "\r" in value:
        raise SettingsError(f"{spec['label']}: line breaks aren't allowed.")
    if spec["type"] == "number":
        try:
            number = int(float(value))
        except ValueError as e:
            raise SettingsError(f"{spec['label']} must be a number.") from e
        if not spec.get("min", number) <= number <= spec.get("max", number):
            raise SettingsError(f"{spec['label']} must be between {spec['min']} and {spec['max']}.")
        value = str(number)
    elif spec["type"] == "toggle":
        lowered = value.lower()
        if lowered not in ("true", "false"):
            raise SettingsError(f"{spec['label']} must be on or off.")
        value = lowered
    elif spec["type"] == "select" and spec.get("options") and value not in spec["options"]:
        raise SettingsError(f"{spec['label']}: choose one of {', '.join(spec['options'])}.")
    elif spec["type"] == "text" and key.endswith("_url") and value and not re.match(r"^https?://", value):
        raise SettingsError(f"{spec['label']} must start with http:// or https://.")
    if spec.get("pattern") and not re.match(spec["pattern"], value):
        raise SettingsError(f"{spec['label']}: {spec.get('help', 'invalid format')}.")
    return value


def _env_value(value: str) -> str:
    return f'"{value}"' if re.search(r"[\s#'\"]", value) else value


def _defining_file(key: str) -> Path:
    """The last env file that sets the key wins at load time, so edit that one."""
    files = _env_files()
    files = [files] if isinstance(files, str) else list(files)
    chosen = Path(files[0]) if files else BASE_DIR / ".env"
    for name in files:
        path = Path(name)
        if path.exists() and re.search(rf"(?im)^\s*{re.escape(key)}\s*=", path.read_text(encoding="utf-8")):
            chosen = path
    return chosen


def _write_env(path: Path, updates: dict[str, str]) -> None:
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    pending = dict(updates)
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        name = stripped.split("=", 1)[0].strip()
        match = next((k for k in pending if k.lower() == name.lower()), None)
        if match:
            lines[i] = f"{name}={_env_value(pending.pop(match))}"   # keep the file's own key casing
    lines.extend(f"{k}={_env_value(v)}" for k, v in pending.items())
    path.write_text(newline.join(lines) + newline, encoding="utf-8")


def update_settings(changes: dict) -> dict:
    """Validate everything first, then write; nothing is written if any value is invalid."""
    clean: dict[str, str] = {}
    for key, raw in (changes or {}).items():
        spec = _BY_KEY.get(key)
        if spec and spec["type"] == "secret" and not str(raw or "").strip():
            continue      # blank secret field = keep the current value
        clean[key] = _validate(key, raw)
    by_file: dict[Path, dict[str, str]] = {}
    for key, value in clean.items():
        by_file.setdefault(_defining_file(key), {})[key] = value
    for path, updates in by_file.items():
        _write_env(path, updates)
    if clean:
        reload_settings()
        logger.info("Settings updated: %s", ", ".join(sorted(clean)))
    return {
        "updated": sorted(clean),
        "restart_required": sorted(k for k in clean if _BY_KEY[k].get("restart")),
    }
