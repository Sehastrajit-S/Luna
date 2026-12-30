from pydantic_settings import BaseSettings
from pydantic import field_validator
import os
from pathlib import Path

MANAGED_OLLAMA_URL = "http://127.0.0.1:11437"
BASE_DIR = Path(__file__).parent.parent
DATA_DIR = Path(os.getenv("LUNA_DATA_DIR", str(BASE_DIR / "data")))
DATA_DIR.mkdir(exist_ok=True)
(DATA_DIR / "backups").mkdir(exist_ok=True)

# Model downloads (faster-whisper via Hugging Face; anything using torch
# hub) default to the user's home on C:. Keep them next to Luna's data unless
# the machine already points them somewhere.
os.environ.setdefault("HF_HOME", str(DATA_DIR / "models" / "huggingface"))
os.environ.setdefault("TORCH_HOME", str(DATA_DIR / "models" / "torch"))


def _read_env_value(path: Path, key: str) -> str | None:
    if not path.exists():
        return None

    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        if name.strip().lower() == key:
            return value.strip().strip("\"'")
    return None


def _selected_variant() -> str:
    return (
        os.getenv("LUNA_VARIANT")
        or os.getenv("luna_variant")
        or _read_env_value(BASE_DIR / ".env", "luna_variant")
        or "personal"
    ).strip().lower()


def _env_files() -> tuple[str, ...] | str:
    explicit = os.getenv("LUNA_ENV_FILE")
    if explicit:
        return explicit

    files = [str(BASE_DIR / ".env")]
    variant = _selected_variant()
    if variant in {"personal", "business"}:
        variant_file = BASE_DIR / f".env.{variant}"
        if variant_file.exists():
            files.append(str(variant_file))
    return tuple(files)


class Settings(BaseSettings):
    app_name: str = "Luna"
    host: str = "127.0.0.1"
    port: int = 8899
    # Theme of the app and web UI: "light", "dark" (charcoal, serif titles) or "system".
    ui_theme: str = "light"
    # How Luna is used: "local" (this device only) or "tailscale" (all your devices over Tailscale).
    # Applies to everything Luna links to: with "tailscale", add-ons she reaches on this machine
    # (SearXNG, Langfuse, …) are linked at the same port on public_url's host. See link_for().
    access_mode: str = "local"
    # Where your other devices reach this server, e.g. https://my-server.tailnet.ts.net:8899. Empty = this computer only.
    public_url: str = ""
    debug: bool = False

    # ── Logging ───────────────────────────────────────────────────────────────
    log_level: str = "INFO"     # DEBUG | INFO | WARNING | ERROR
    log_format: str = "text"    # text | json (json for log aggregation)

    # ── LLM — provider selection ──────────────────────────────────────────────
    # Values: ollama | openai-compatible | nvidia-nim | anthropic | google | groq | cohere | mistral
    llm_provider: str = "ollama"

    # Ollama (local, default)
    ollama_base_url: str = (MANAGED_OLLAMA_URL if os.getenv("LUNA_MANAGE_LOCAL_MODELS") == "1"
                            else "http://127.0.0.1:11434")
    ollama_model: str = "qwen2.5:7b"
    ollama_embed_model: str = "nomic-embed-text"
    # Kiwix serving the Library's reference collections (Wikipedia, WikiMed, iFixit, …); see docs/library.md.
    kiwix_url: str = "http://127.0.0.1:8098"
    # Eval scripts (tests/evals) tag requests with X-Luna-Eval. Only the throwaway eval backend that
    # tests/evals/run.py starts accepts them: an eval run against the live Luna once saved its test
    # sentences ("my dog is Quillon", "I'm allergic to cashews") as real memories.
    accept_eval_traffic: bool = False
    # Ollama server for embeddings when it differs from the chat server (blank = ollama_base_url).
    ollama_embed_base_url: str = ""

    # Priority-based model selection (services/llm/selector.py): probe
    # llm_ollama_servers and use the best chat model any of them serves.
    # Unset (default): on when llm_provider is ollama, local models only; an
    #   ollama_model you set still wins while it is installed.
    # true: also switch to llm_fallback_provider when no Ollama model is available.
    # false: always use ollama_model as configured.
    llm_auto_select: bool | None = None
    llm_ollama_servers: str = ""        # comma-separated base URLs; earlier wins ties (blank = ollama_base_url)
    llm_model_preference: str = ""      # comma-separated Ollama model names, best first (unlisted: by size)
    llm_fallback_provider: str = "openai-compatible"
    # Cloud providers to try, in order, when the local model fails mid-request, e.g.
    # "openai-compatible,anthropic". Empty = only llm_fallback_provider, and only with
    # llm_auto_select on. Chats are never sent to a provider that isn't listed here.
    llm_fallback_chain: str = ""
    llm_select_interval: int = 60       # seconds between probes
    llm_thinking_budget: int = 4096     # extra output tokens for thinking-only models (their reasoning counts too)

    # Context window (tokens) for chat requests. Requests are fitted to it
    # explicitly (services/llm/context_window.py) instead of letting the model
    # server truncate silently. Sent to Ollama as a fixed num_ctx — Ollama
    # reloads the model whenever num_ctx changes between requests.
    llm_context_window: int = 16384
    llm_max_output_tokens: int = 1024
    # Agent loop: native tool calling, repeated model → tools → model steps.
    # Off falls back to the single-shot pipeline (tool JSON parsed from text).
    agent_loop_enabled: bool = True
    # Scheduler + lifecycle processes (reminders, check-ins). Off for test instances.
    background_jobs_enabled: bool = True
    agent_max_steps: int = 10
    agent_tool_result_chars: int = 6000      # per tool result sent back to the model
    agent_confirm_timeout_s: int = 120       # how long a risky tool waits for approval

    # Vision model for attached images (Ollama). If it isn't pulled, the next
    # installed one of qwen2.5vl → llama3.2-vision → gemma3 → moondream is used.
    vision_model: str = "qwen2.5vl:7b"

    # OpenAI / OpenAI-compatible (LM Studio, Jan.ai, llama.cpp, OpenRouter, etc.)
    openai_base_url: str = "https://api.openai.com/v1"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_embed_model: str = "text-embedding-3-small"

    # NVIDIA NIM (OpenAI-compatible /v1/chat/completions)
    nvidia_nim_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_nim_api_key: str = ""
    nvidia_nim_model: str = "meta/llama-3.1-8b-instruct"

    # Anthropic Claude (native)
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-5"

    # Google Gemini (native)
    google_api_key: str = ""
    google_model: str = "gemini-2.0-flash"

    # Groq (ultra-fast cloud inference, native)
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    # Cohere (native)
    cohere_api_key: str = ""
    cohere_model: str = "command-r-plus"

    # Mistral AI (native)
    mistral_api_key: str = ""
    mistral_model: str = "mistral-large-latest"

    # Embedding provider: ollama | openai-compatible
    embedding_provider: str = "ollama"

    # ── Voice: STT & TTS ──────────────────────────────────────────────────────
    # tts_provider: local (Kokoro on the GPU node, free) | edge (free, Microsoft's online voices)
    #               | elevenlabs (cloud, paid) | pyttsx3
    tts_provider: str = "edge"
    # Local TTS: scripts/tts_server.py on the GPU PC (Kokoro-82M). Voices: af_heart, af_bella, bf_emma, am_michael…
    tts_local_url: str = "http://127.0.0.1:8880"
    tts_local_voice: str = "af_heart"
    # stt_provider: whisper (free, local, default) | elevenlabs (cloud Scribe model)
    stt_provider: str = "whisper"
    # Local STT (faster-whisper). distil-large-v3.5: best English accuracy in the
    # Whisper family at ~0.8 GB VRAM; distil-small.en is the CPU fallback.
    stt_model: str = "distil-large-v3.5"
    stt_cpu_model: str = "distil-small.en"
    stt_language: str = "en"
    # Speech-to-text on the GPU PC (scripts/tts_server.py POST /transcribe), tried first; the local model is the
    # fallback. Empty = local only. This server has no NVIDIA GPU, so local means the slow CPU model.
    stt_remote_url: str = ""
    # elevenlabs.io → Profile → API keys
    elevenlabs_api_key: str = ""
    # elevenlabs.io → Voices → pick a voice → copy its Voice ID (default = "Rachel")
    elevenlabs_voice_id: str = "21m00Tcm4TlvDq8ikWAM"
    elevenlabs_tts_model: str = "eleven_turbo_v2_5"
    elevenlabs_stt_model: str = "scribe_v1"

    # ── Coding agent ───────────────────────────────────────────────────────────
    # coding_provider: which LLM provider to use for the coding agent.
    #   Empty string (default) → same as llm_provider.
    #   Set explicitly to use a different provider just for coding, e.g. "groq".
    coding_provider: str = ""
    # coding_model: Ollama model name (used when coding_provider resolves to "ollama").
    #   Examples: qwen2.5-coder:7b  deepseek-coder-v2:16b  codellama:7b
    coding_model: str = "qwen2.5-coder:7b"
    coding_max_iterations: int = 20
    coding_shell_timeout: int = 120  # seconds before a shell command is killed

    # ── Database ──────────────────────────────────────────────────────────────
    # Default: SQLite (local, zero-config). Set db_url to switch backends.
    #
    # SQLite (default — leave db_url blank):
    #   stored at db_path, no extra packages required
    #
    # PostgreSQL / Supabase:
    #   db_url=postgresql+psycopg2://user:pass@host:5432/luna
    #   pip install psycopg2-binary
    #
    # MySQL / MariaDB:
    #   db_url=mysql+pymysql://user:pass@host:3306/luna
    #   pip install pymysql
    #
    # MS SQL Server:
    #   db_url=mssql+pyodbc://user:pass@server/db?driver=ODBC+Driver+17+for+SQL+Server
    #   pip install pyodbc
    #
    # After changing db_url, run:  alembic upgrade head
    db_url: str = ""                         # empty = use SQLite at db_path
    db_path: str = str(DATA_DIR / "luna.db") # SQLite file (ignored when db_url is set)
    db_pool_size: int = 10                   # max persistent connections (not used for SQLite)
    db_max_overflow: int = 20                # extra connections above pool_size
    db_pool_timeout: int = 30               # seconds to wait for a connection
    db_pool_recycle: int = 1800             # recycle connections after 30 min (prevents stale TCP)
    db_echo: bool = False                   # log every SQL statement (use only for debugging)

    # ── Paths ─────────────────────────────────────────────────────────────────
    chroma_path: str = str(DATA_DIR / "chroma")
    frontend_dist: str = str(BASE_DIR / "interfaces" / "web" / "dist")
    # Browser UI: the same renderer the desktop app loads, served at "/".
    web_ui_dir: str = str(BASE_DIR / "interfaces" / "desktop" / "src" / "renderer")
    web_ui_resources: str = str(BASE_DIR / "interfaces" / "desktop" / "resources")

    # ── Memory ────────────────────────────────────────────────────────────────
    max_conversation_history: int = 30
    memory_retrieval_count: int = 6
    fact_extraction_interval: int = 5
    # Most active facts kept. Nightly upkeep retires the least important, stalest ones above
    # this (who you are and who is in your life are never retired). 0 = no limit.
    memory_max_facts: int = 1500

    # ── Auth & access ─────────────────────────────────────────────────────────
    # Production: set to a long random string; used to sign per-user JWT tokens.
    jwt_secret: str = ""
    jwt_expiry_hours: int = 720  # 30 days
    # One-time secret for bootstrapping the first admin JWT (see /api/admin/bootstrap).
    # Generate with: python -c "import secrets; print(secrets.token_urlsafe(32))"
    # Remove from .env after first admin token is created.
    admin_bootstrap_secret: str = ""

    # ── Rate limiting (production) ────────────────────────────────────────────
    rate_limit_enabled: bool = False
    rate_limit_per_minute: int = 60        # requests per user per minute
    rate_limit_burst: int = 20             # additional burst allowance

    # ── External data APIs ────────────────────────────────────────────────────
    the_news_api: str = ""
    open_weather: str = ""
    alpha_vantage: str = ""
    weather_lat: float = 40.7128
    weather_lon: float = -74.0060
    weather_city: str = "New York"
    weather_timezone: str = "America/New_York"

    # ── Messaging channels (OpenClaw-style) ───────────────────────────────────
    # Telegram: set bot token + run  /setwebhook  to point at /api/channels/telegram
    telegram_bot_token: str = ""
    # Discord: set bot token + configure interactions endpoint /api/channels/discord
    discord_bot_token: str = ""
    discord_public_key: str = ""           # for signature verification
    # Slack: set bot token + signing secret; Events API → /api/channels/slack
    slack_bot_token: str = ""
    slack_user_token: str = ""              # xoxp-…: only Slack search; search.messages refuses bot tokens
    slack_signing_secret: str = ""
    slack_default_channel: str = ""         # Optional channel ID for history lookup
    # You, on each channel: "telegram:<your user id>,discord:<your user id>". These senders get the
    # full Luna (memory, tools, personality, a saved conversation); everyone else gets plain chat only.
    channel_owner_ids: str = ""
    # Other senders: "pair" = a pairing code the owner approves, no model call until then;
    # "chat" = plain chat (no memory or tools); "ignore" = a fixed one-line reply, no model call.
    # "auto" = chat in the business variant (a team bot), pair otherwise. Approved senders each get
    # their own guest agent (own history and notes, sandboxed tools, none of the owner's memory).
    channel_stranger_mode: str = "auto"
    # Guest agents' sandbox: Python runs in this Docker image with no network, capped memory and CPU.
    sandbox_image: str = "python:3.12-alpine"
    sandbox_timeout_seconds: int = 20
    # WhatsApp Cloud API (Meta): webhook /api/channels/whatsapp
    whatsapp_access_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_app_secret: str = ""           # verifies X-Hub-Signature-256 on every webhook
    whatsapp_verify_token: str = ""         # any string; Meta echoes it when you register the webhook
    # Signal through signal-cli-rest-api (github.com/bbernhard/signal-cli-rest-api), polled by Luna
    signal_api_url: str = ""                # e.g. http://127.0.0.1:8080
    signal_number: str = ""                 # the bot's registered number, e.g. +15551234567
    # Telegram: the secret_token given to setWebhook; Telegram sends it back on every update.
    telegram_webhook_secret: str = ""
    # Generic /api/channels/webhook: callers send it in the X-Luna-Webhook-Secret header.
    channel_webhook_secret: str = ""
    # GitHub: PAT for API calls, webhook secret for event signature verification
    github_token: str = ""                  # Personal Access Token (repo scope)
    github_webhook_secret: str = ""         # Secret set in GitHub webhook settings
    github_default_repo: str = ""           # e.g. "owner/repo" — default for tool calls
    github_notify_slack_channel: str = ""   # Slack channel ID for event notifications
    github_notify_telegram_chat_id: str = "" # Telegram chat ID for event notifications

    # Jira Cloud: used by enterprise bugfix workflows
    jira_base_url: str = ""                  # e.g. https://company.atlassian.net
    jira_email: str = ""
    jira_api_token: str = ""

    # Taiga (open source, self-hosted): Luna's local issue tracker. See docs/taiga.md.
    taiga_base_url: str = ""                 # e.g. http://127.0.0.1:9000
    taiga_username: str = ""                 # a Taiga user for Luna; its token stays in memory
    taiga_password: str = ""
    taiga_project: str = ""                  # default project slug, e.g. luna-bugs
    taiga_public_url: str = ""               # address for links people open, when the API one is local-only
    # Self-health: Luna files her own failures on Taiga; code bugs go to the server's Claude Code fixer.
    self_health_enabled: bool = True
    self_health_project: str = "luna-self-health"

    # Enterprise workflow defaults
    enterprise_workflow_workspace_root: str = str(BASE_DIR)
    # Your code project folders (";"-separated). Luna may read files in them (never write),
    # and start Claude Code there after you confirm. See server/services/workspaces/projects.py.
    project_roots: str = ""
    # Browser profile Luna opens websites in (name, account or email domain, e.g. "Work" or "acme").
    # Empty: the profile the browser used last. See server/services/browser/browser_open.py.
    browser_profile: str = ""
    # Luna's own browser (Playwright MCP, its own saved profile in data/luna-browser/profile).
    # See server/services/browser/luna_browser.py.
    luna_browser_channel: str = "chrome"        # chrome, msedge, or chromium (Playwright's own build)
    luna_browser_headless: bool = True          # runs out of sight; "log in to <site>" opens a window
    luna_browser_idle_s: int = 600              # close it after this long unused
    luna_browser_node: str = ""                 # node.exe; empty finds it on PATH or in common folders

    # ── Laya: fast intent router and feeling reader (server/runtime/laya/supervisor.py) ──
    # Luna sets Laya up in its own Python environment (data/laya) and runs it on this machine. The first start
    # downloads about 2.5 GB (torch, the 0.8B reader, the trained heads). LAYA_ROUTER_URL instead uses a Laya
    # service on another computer.
    laya_enabled: bool = True
    laya_models_repo: str = "Sehastrajit/luna-laya"     # Hugging Face repo with router/, feeling/, moment/
    laya_models_revision: str = "main"
    laya_device: str = "auto"                   # auto (GPU when free, else CPU) | cpu | cuda (installs CUDA torch)
    laya_python: str = ""                       # Python 3.11+ to build its environment from; empty = Luna's own
    enterprise_workflow_base_branch: str = "main"
    enterprise_workflow_test_command: str = "python -W ignore -m unittest discover -s tests/tools -p \"test_*.py\" -v"

    # Google Workspace / Microsoft 365 (OAuth access tokens; opt-in)
    google_workspace_client_id: str = ""
    google_workspace_client_secret: str = ""
    google_workspace_refresh_token: str = ""
    google_workspace_access_token: str = ""
    microsoft_workspace_client_id: str = ""
    microsoft_workspace_client_secret: str = ""
    microsoft_workspace_tenant_id: str = "common"
    microsoft_workspace_refresh_token: str = ""
    microsoft_workspace_access_token: str = ""

    # ── Spotify (personal variant — opt-in) ──────────────────────────────────
    spotify_client_id: str = ""
    spotify_client_secret: str = ""

    # ── Monitoring: Langfuse (opt-in) ─────────────────────────────────────────
    # Sends Luna's spans (model calls with model and token counts, memory lookups, tool calls;
    # no message text) to a Langfuse server. All three set = on. deploy/langfuse, docs/addons.md.
    langfuse_url: str = ""          # e.g. http://127.0.0.1:3100
    langfuse_public_key: str = ""   # pk-lf-…
    langfuse_secret_key: str = ""   # sk-lf-…

    # ── Web search ──────────────────────────────────────────────────────────
    # A SearXNG instance (self-hosted meta-search) for every web search, e.g.
    # http://127.0.0.1:8888. Its JSON format must be enabled. Empty: DuckDuckGo.
    # DuckDuckGo stays the fallback when SearXNG fails or finds nothing.
    searxng_url: str = ""

    # ── Store price comparison (Google Shopping via SerpApi, opt-in) ─────────
    # Compares one product's price at Walmart, Costco, Target, Sam's Club and
    # Safeway. Free key at serpapi.com (100 searches/month).
    serpapi_api_key: str = ""
    # Where prices are looked up, as SerpApi expects it: "Austin, Texas, United States".
    shopping_location: str = ""
    # Part of the Windows audio output name of the speaker in your bathroom ("Bathroom", "JBL").
    # When set, going for a shower with music on, Luna offers to move the music there.
    bathroom_speaker: str = ""
    # Searches one comparison may use: 1 general + follow-ups for stores it missed.
    shopping_max_searches: int = 3

    # ── Health Platforms (opt-in) ────────────────────────────────────────────
    # Fitbit (OAuth2) — app.fitbit.com/oauth2/applications
    fitbit_client_id: str = ""
    fitbit_client_secret: str = ""
    fitbit_access_token: str = ""
    fitbit_refresh_token: str = ""

    # Google Fit (OAuth2) — separate from Workspace; Google Cloud Console
    google_fit_client_id: str = ""
    google_fit_client_secret: str = ""
    google_fit_access_token: str = ""
    google_fit_refresh_token: str = ""

    # Oura Ring (Personal Access Token) — cloud.ouraring.com/user/api-tokens
    oura_api_key: str = ""

    # Withings (OAuth2) — developer.withings.com
    withings_client_id: str = ""
    withings_client_secret: str = ""
    withings_access_token: str = ""
    withings_refresh_token: str = ""

    # Garmin Connect (credentials for garth library)
    garmin_email: str = ""
    garmin_password: str = ""

    # Apple Health / Samsung Health — these platforms have no public REST API.
    # Use the "Health Auto Export" iOS app or a compatible Android exporter
    # to push data to Luna's webhook endpoint: POST /api/health/webhook/apple
    # or POST /api/health/webhook/samsung
    # Set a shared secret to authenticate inbound webhooks.
    health_webhook_secret: str = ""

    # ── Budget (double-entry ledger, server/services/ledger.py) ───────────────
    # ISO 4217 code the Budget app and Luna's money tools show amounts in (INR, EUR, ...).
    budget_currency: str = "USD"
    # Where spending comes from and income goes when the user doesn't say ("Assets:Cash", "Assets:HDFC Savings").
    budget_default_account: str = "Assets:Cash"
    # Entries above this amount need the user's yes before Luna saves them from chat. 0 = never ask.
    budget_confirm_above: float = 1000

    # ── CORS ──────────────────────────────────────────────────────────────────
    # Comma-separated list of allowed origins. Empty = localhost defaults.
    # Example: "http://localhost:5173,https://luna.example.com"
    cors_origins: str = ""

    # ── Remote access ─────────────────────────────────────────────────────────
    # Requests through a reverse proxy (e.g. `tailscale serve`) always need the
    # access token in data/local_api_token. Turn this on to also require it for
    # direct connections from other devices (host=0.0.0.0 / LAN / Docker).
    require_token_on_lan: bool = False
    # Through `tailscale serve`, your own devices (same Tailscale login as this
    # machine) are let in without the token. Add other tailnet logins here
    # (comma-separated) to trust them too; everyone else needs the token.
    tailscale_trust_owner: bool = True
    tailscale_trusted_logins: str = ""

    # ── Skills marketplace ────────────────────────────────────────────────────
    # URL of the curated registry index. Override with a self-hosted JSON file
    # to run a private/team marketplace.
    skill_registry_url: str = ""

    # ── Variant ───────────────────────────────────────────────────────────────
    # personal  — casual companion, voice, desktop automation, single user
    # business  — professional team assistant, multi-user JWT, rate limiting on
    luna_variant: str = "personal"

    # ── Luna persona ──────────────────────────────────────────────────────────
    luna_name: str = "L.U.N.A."
    user_name: str = "friend"
    # Show Luna's mood, energy and learned style in the sidebar (Settings → Appearance).
    show_personality_panel: bool = True

    # Business variant config
    business_name: str = ""        # e.g. "Acme Corp"
    business_description: str = "" # e.g. "a SaaS company building developer tools"
    business_tone: str = "professional"  # professional | friendly | technical | concise

    # ── RL ────────────────────────────────────────────────────────────────────
    rl_learning_rate: float = 0.08
    rl_decay: float = 0.995

    def link_for(self, url: str) -> str:
        """The address to show a person for a service Luna reaches at `url`.

        With access_mode "tailscale", a service on this machine (127.0.0.1/localhost) is linked at
        the same port on public_url's host over HTTPS: what `tailscale serve --https=<port>
        http://127.0.0.1:<port>` provides. Anything else is returned unchanged.
        """
        from urllib.parse import urlsplit, urlunsplit

        url = (url or "").strip()
        if self.access_mode != "tailscale" or not url or not self.public_url:
            return url
        parts, public = urlsplit(url), urlsplit(self.public_url.strip())
        if parts.hostname not in ("127.0.0.1", "localhost", "::1") or not public.hostname:
            return url
        port = f":{parts.port}" if parts.port else ""
        return urlunsplit(("https", f"{public.hostname}{port}", parts.path, parts.query, parts.fragment))

    def public_base_url(self) -> str:
        """The address for links opened on another device, without a trailing slash."""
        return (self.public_url or "").strip().rstrip("/") or f"http://127.0.0.1:{self.port}"

    @field_validator("debug", mode="before")
    @classmethod
    def parse_debug_mode(cls, value):
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"release", "prod", "production", "false", "0", "no", "off"}:
                return False
            if normalized in {"debug", "dev", "development", "true", "1", "yes", "on"}:
                return True
        return value

    class Config:
        env_file = _env_files()
        env_file_encoding = "utf-8"
        extra = "ignore"


# Tokens Luna gets at runtime from an OAuth sign-in. They live on the data volume and are
# applied over the environment: in Docker, compose's env_file passes the *old* token as an
# environment variable, which beats .env and would also be lost when the image is rebuilt,
# so a fresh sign-in never stuck. Only these machine-managed keys are kept here.
RUNTIME_SECRETS_PATH = DATA_DIR / "runtime_secrets.json"
RUNTIME_SECRET_KEYS = frozenset({
    "google_workspace_refresh_token", "google_workspace_access_token",
    "microsoft_workspace_refresh_token", "microsoft_workspace_access_token",
})


def _runtime_secrets() -> dict[str, str]:
    import json

    try:
        data = json.loads(RUNTIME_SECRETS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: str(v) for k, v in data.items() if k in RUNTIME_SECRET_KEYS and isinstance(v, str) and v}


def _apply_runtime_secrets(target: "Settings") -> None:
    for key, value in _runtime_secrets().items():
        setattr(target, key, value)


def save_runtime_secret(key: str, value: str) -> None:
    """Persist an OAuth token on the data volume and use it now."""
    import json

    if key not in RUNTIME_SECRET_KEYS:
        raise ValueError(f"{key} isn't a runtime secret")
    data = _runtime_secrets()
    data[key] = value
    tmp = RUNTIME_SECRETS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, RUNTIME_SECRETS_PATH)
    setattr(settings, key, value)


def _saved_over_environment() -> dict[str, str]:
    """What Settings saved, for keys the environment also sets: those win.

    In Docker the image points LUNA_ENV_FILE at a file on the data volume, which only the
    Settings page writes, while compose's env_file passes the server's .env as environment
    variables. Environment variables beat env files, so a change made in Settings (the theme,
    a model, a URL) to a key the .env also sets never took effect. Only with LUNA_ENV_FILE
    (Luna's own settings file); a hand-edited .env without it keeps the usual precedence.
    """
    path = os.getenv("LUNA_ENV_FILE")
    if not path or not Path(path).is_file():
        return {}
    try:
        from dotenv import dotenv_values
        saved = dotenv_values(path)
    except Exception:  # noqa: BLE001 — a broken file shouldn't stop Luna starting
        return {}
    fields = {name.lower() for name in Settings.model_fields}
    in_env = {name.lower() for name in os.environ}
    return {k.lower(): v for k, v in saved.items()
            if v is not None and k.lower() in fields and k.lower() in in_env}


settings = Settings(**_saved_over_environment())
_apply_runtime_secrets(settings)


def reload_settings() -> None:
    """Re-read the env file(s) and update the global settings object in-place."""
    fresh = Settings(**_saved_over_environment())
    for field in Settings.model_fields:
        try:
            setattr(settings, field, getattr(fresh, field))
        except Exception:
            pass
    # setattr marks every field as set; keep only what the env actually sets, so
    # "did the user choose this?" checks (llm/selector.py) stay right after a reload.
    object.__setattr__(settings, "__pydantic_fields_set__", set(fresh.model_fields_set))
    _apply_runtime_secrets(settings)


def write_env_value(key: str, value: str) -> None:
    """Update or append KEY=value in the primary .env file (BASE_DIR/.env)."""
    env_path = BASE_DIR / ".env"
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    key_upper = key.upper()
    found = False
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        name, _, _ = stripped.partition("=")
        if name.strip().upper() == key_upper:
            lines[i] = f"{key_upper}={value}"
            found = True
            break
    if not found:
        lines.append(f"{key_upper}={value}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
