"""`luna doctor`: checks the setup for broken or risky settings and says how to fix each one.

Run it with  luna doctor,  python -m server.services.diagnostics.doctor,  or GET /api/system/doctor.
It makes no model calls: it reads settings, asks Ollama for its model list,
and looks at the local machine (git, Docker, disk, node).
"""
from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass

import httpx

from server.config import BASE_DIR, DATA_DIR, settings


@dataclass
class Check:
    area: str
    status: str          # ok | warn | fail
    message: str
    fix: str = ""


def _ok(area, message):
    return Check(area, "ok", message)


def _warn(area, message, fix):
    return Check(area, "warn", message, fix)


def _fail(area, message, fix):
    return Check(area, "fail", message, fix)


# ── Secrets ───────────────────────────────────────────────────────────────────

def check_env_file() -> list[Check]:
    env = BASE_DIR / ".env"
    if not env.exists():
        return [_warn("secrets", ".env not found; Luna runs on defaults", "Run `luna setup` or copy .env.example to .env.")]
    try:
        tracked = subprocess.run(["git", "ls-files", "--error-unmatch", ".env"], cwd=BASE_DIR,
                                 capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        tracked = False
    if tracked:
        return [_fail("secrets", ".env is tracked by git, so its keys are in the repository history",
                      "Run `git rm --cached .env`, add .env to .gitignore, and rotate every key in it.")]
    return [_ok("secrets", ".env exists and isn't tracked by git")]


# ── Models ────────────────────────────────────────────────────────────────────

def _has(models: set[str], name: str) -> bool:
    name = name.strip()
    return bool(name) and (name in models or f"{name}:latest" in models)


async def check_models() -> list[Check]:
    from server.services.llm import targets

    base = targets.ollama_base_url()
    out: list[Check] = []
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(4.0)) as client:
            r = await client.get(f"{base}/api/tags")
            r.raise_for_status()
            models = {m.get("name", "") for m in r.json().get("models", [])}
    except Exception as e:
        primary = targets.primary()
        if primary.provider == "ollama":
            return [_fail("models", f"Ollama isn't reachable at {base} ({type(e).__name__})",
                          "Start Ollama (`ollama serve`) or fix ollama_base_url in .env.")]
        return [_warn("models", f"Ollama isn't reachable at {base}; chat uses {primary.provider}",
                      "Ignore this if you only use cloud models.")]
    out.append(_ok("models", f"Ollama is running at {base} with {len(models)} models"))

    wanted = [("chat model", targets.ollama_model(), "ollama_model")]
    if (settings.embedding_provider or "ollama").lower() == "ollama":
        wanted.append(("embedding model", settings.ollama_embed_model, "ollama_embed_model"))
    if (settings.coding_provider or "ollama").lower() in ("", "ollama"):
        wanted.append(("coding model", settings.coding_model, "coding_model"))
    wanted.append(("vision model", settings.vision_model, "vision_model"))
    for label, name, setting in wanted:
        if _has(models, name):
            out.append(_ok("models", f"{label} {name} is pulled"))
        else:
            out.append(_fail("models", f"{label} {name} isn't pulled, so that feature fails",
                             f"Run `ollama pull {name}` or set {setting} to one of your models."))

    for name in [p.strip() for p in (settings.llm_fallback_chain or "").split(",") if p.strip()]:
        if targets.configured(name) is None:
            out.append(_warn("models", f"fallback {name} is listed but has no key or model, so it's skipped",
                             f"Set {name}'s API key and model in .env, or remove it from llm_fallback_chain."))
    return out


# ── Channels ──────────────────────────────────────────────────────────────────

_CHANNELS = [
    # name, setting that turns it on, settings it also needs
    ("Telegram", "telegram_bot_token", ["telegram_webhook_secret"]),
    ("Discord", "discord_bot_token", ["discord_public_key"]),
    ("Slack", "slack_bot_token", ["slack_signing_secret"]),
    ("WhatsApp", "whatsapp_access_token", ["whatsapp_phone_number_id", "whatsapp_app_secret", "whatsapp_verify_token"]),
    ("Signal", "signal_api_url", ["signal_number"]),
]


async def check_channels() -> list[Check]:
    from server.services.channels import pairing as channel_pairing
    from server.services.access import sandbox
    from server.services.channels.bridge import owner_ids, stranger_mode

    out: list[Check] = []
    active = []
    for name, switch, needs in _CHANNELS:
        if not getattr(settings, switch, ""):
            continue
        missing = [n for n in needs if not getattr(settings, n, "")]
        if missing:
            out.append(_fail("channels", f"{name} is half set up: {', '.join(missing)} missing, so it's off",
                             f"Set {', '.join(missing)} in .env."))
        else:
            active.append(name)
            out.append(_ok("channels", f"{name} is on and verifies its sender"))
    if settings.github_token and not settings.github_webhook_secret:
        out.append(_warn("channels", "GitHub webhook events are off (no github_webhook_secret)",
                         "Set github_webhook_secret if you want push and PR notifications."))
    if not active:
        return out or [_ok("channels", "No messaging channels are set up")]

    if not owner_ids():
        out.append(_warn("channels", "channel_owner_ids is empty, so even you are treated as a stranger",
                         "Message the bot once, find your id in the log, and add e.g. telegram:<id>."))
    mode = stranger_mode()
    if mode == "chat" and settings.luna_variant != "business":
        out.append(_warn("channels", "Any stranger can chat with your model (channel_stranger_mode=chat)",
                         "Use channel_stranger_mode=pair so strangers need your approval."))
    else:
        out.append(_ok("channels", f"Strangers: {mode}"))
    guests = channel_pairing.status()["approved"]
    if guests and not await sandbox.docker_available():
        out.append(_warn("sandbox", f"{len(guests)} approved guests, but Docker isn't running, so run_python is off",
                         "Start Docker Desktop. Guests keep web search and notes without it."))
    return out


# ── Trackers ──────────────────────────────────────────────────────────────────

async def check_taiga() -> list[Check]:
    from server.services.work_integrations import taiga

    if not settings.taiga_base_url:
        return []
    missing = [n for n in ("taiga_username", "taiga_password") if not getattr(settings, n, "")]
    if missing:
        return [_fail("trackers", f"Taiga is half set up: {', '.join(missing)} missing",
                      f"Set {', '.join(missing)} in .env (see docs/taiga.md).")]
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(6.0)) as client:
            await taiga._login(client)
    except taiga.TaigaAuthError:
        return [_fail("trackers", "Taiga refused Luna's sign-in",
                      "Check taiga_username and taiga_password, or create the user (docs/taiga.md).")]
    except taiga.TaigaError:
        return [_warn("trackers", f"Taiga isn't reachable at {settings.taiga_base_url}",
                      "Start it: cd to your taiga-docker folder and run `docker compose up -d`.")]
    out = [_ok("trackers", "Taiga is running and Luna can sign in")]
    if not settings.taiga_project:
        out.append(_warn("trackers", "No default Taiga project, so tools must name one each time",
                         "Set taiga_project to a project slug, e.g. luna-bugs."))
    return out


# ── Access and machine ────────────────────────────────────────────────────────

def check_access() -> list[Check]:
    if settings.host in ("127.0.0.1", "localhost", "::1"):
        return [_ok("access", "The API only listens on this PC")]
    if not settings.require_token_on_lan:
        return [_warn("access", f"The API listens on {settings.host} and LAN devices need no token",
                      "Set require_token_on_lan=true, or host=127.0.0.1 and use Tailscale for remote access.")]
    return [_ok("access", f"The API listens on {settings.host} and every remote call needs the token")]


async def check_machine() -> list[Check]:
    from server.services.access import sandbox

    out: list[Check] = []
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        probe = DATA_DIR / ".doctor-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        out.append(_ok("machine", f"data folder is writable ({DATA_DIR})"))
    except OSError as e:
        out.append(_fail("machine", f"can't write to {DATA_DIR}: {e}", "Fix the folder's permissions or move DATA_DIR."))
    free_gb = shutil.disk_usage(DATA_DIR).free / 1e9
    if free_gb < 5:
        out.append(_warn("machine", f"only {free_gb:.1f} GB free on the data drive",
                         "Free some space: memory, traces and models grow over time."))
    if not shutil.which("node"):
        out.append(_warn("machine", "node isn't on PATH, so `npm` and the luna CLI won't start",
                         "Install Node 18+, or run `nvm use <version>` if you use nvm."))
    if await sandbox.docker_available():
        out.append(_ok("sandbox", "Docker is running; guest code runs in isolated containers"))
    else:
        out.append(_warn("sandbox", "Docker isn't running, so guests can't run code",
                         "Start Docker Desktop if you approve guests on your channels."))
    return out


async def run_checks() -> list[Check]:
    checks = check_env_file() + check_access()
    for group in await asyncio.gather(check_models(), check_channels(), check_taiga(), check_machine()):
        checks += group
    return checks


def as_dicts(checks: list[Check]) -> dict:
    return {
        "ok": not any(c.status == "fail" for c in checks),
        "counts": {s: sum(1 for c in checks if c.status == s) for s in ("ok", "warn", "fail")},
        "checks": [asdict(c) for c in checks],
    }


def main() -> int:
    checks = asyncio.run(run_checks())
    color = sys.stdout.isatty()
    marks = {"ok": ("32", "ok  "), "warn": ("33", "warn"), "fail": ("31", "FAIL")}
    for c in checks:
        code, word = marks[c.status]
        mark = f"\033[{code}m{word}\033[0m" if color else word
        print(f" {mark}  {c.area:<9} {c.message}")
        if c.fix:
            print(f"       {'':<9} fix: {c.fix}")
    counts = as_dicts(checks)["counts"]
    print(f"\n {counts['ok']} ok, {counts['warn']} warnings, {counts['fail']} problems")
    return 1 if counts["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
