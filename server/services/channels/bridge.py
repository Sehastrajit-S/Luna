"""
Channel bridge — routes messages from Telegram / Discord / Slack / generic
webhooks into Luna's chat engine and returns a plain-text reply.

Each channel user gets a persistent conversation keyed by  {channel}:{user_id}.
Widgets, map commands, Spotify commands, and [LAUNCH:…] tags are stripped from
channel replies since those depend on the Electron / browser UI.
"""
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from server.config import DATA_DIR, settings
from server.services.llm import ollama as llm

logger = logging.getLogger(__name__)


# ── per-user session (no DB dependency for lightweight channel use) ───────────

@dataclass
class ChannelSession:
    channel: str
    user_id: str
    history: list[dict] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.utcnow)
    last_active: datetime = field(default_factory=datetime.utcnow)

    def add(self, role: str, content: str):
        self.history.append({"role": role, "content": content})
        # Keep last 20 turns to avoid blowing the context window
        if len(self.history) > 40:
            self.history = self.history[-40:]
        self.last_active = datetime.utcnow()


_sessions: dict[str, ChannelSession] = {}

def _get_session(channel: str, user_id: str) -> ChannelSession:
    key = f"{channel}:{user_id}"
    if key not in _sessions:
        _sessions[key] = ChannelSession(channel=channel, user_id=user_id)
    return _sessions[key]


# ── command stripping ─────────────────────────────────────────────────────────

_UI_CMD_RE = re.compile(
    r"\[(?:LAUNCH|TASK|EVENT|SPOTIFY|BROWSE|MAP|WIDGET|WEB_SEARCH|WEB_RESEARCH|WEB_FETCH|AWAY):[^\]]*\]",
    re.IGNORECASE,
)
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


def _clean_for_channel(text: str) -> str:
    from server.services.conversation.response_formatter import strip_cards
    text = strip_cards(_THINK_RE.sub("", text))
    text = _UI_CMD_RE.sub("", text)
    # Collapse excess whitespace/newlines
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


# ── system prompt for channel context ────────────────────────────────────────

def _channel_system_prompt(channel: str, user_display: str) -> str:
    now = datetime.now()
    is_business = settings.luna_variant == "business"

    if is_business:
        biz = settings.business_name or "the team"
        desc = f"\nOrganization: {settings.business_description}" if settings.business_description else ""
        tone_map = {
            "professional": "formal and professional",
            "friendly":     "professional but friendly",
            "technical":    "technical and detailed",
            "concise":      "extremely brief and direct",
        }
        tone = tone_map.get(settings.business_tone, "professional")
        return (
            f"You are an AI assistant for {biz}.{desc}\n"
            f"Current time: {now.strftime('%A, %B %d, %Y at %I:%M %p')}.\n"
            f"You are speaking with {user_display} via {channel}.\n\n"
            f"Your tone is {tone}. "
            "Reply concisely — this is a messaging channel. "
            "No greetings, filler, or personal chat. "
            "Focus on answering the question or completing the task. "
            "Do not mention desktop features, widgets, maps, or app launchers."
        )

    try:
        from server.services.skill_runtime.skill_manager import get_skills_prompt
        skills_block = get_skills_prompt(ui="channel")
        skills_section = f"\n## Skills\n{skills_block}\n" if skills_block and "No local" not in skills_block else ""
    except Exception:
        skills_section = ""

    return (
        f"You are Luna, an AI assistant talking to {user_display} via {channel}.\n"
        f"Current time: {now.strftime('%A, %B %d, %Y at %I:%M %p')}.\n"
        f"{skills_section}\n"
        "Reply concisely — this is a messaging channel, not a desktop UI. "
        "Keep responses under 3 short paragraphs. "
        "Do not mention widgets, maps, app launchers, or desktop features. "
        "Never say you're an AI or mention your underlying model."
    )


# ── main entry point ──────────────────────────────────────────────────────────

ChannelName = Literal["telegram", "discord", "slack", "webhook", "github", "whatsapp", "signal"]


async def handle_channel_message(
    channel: ChannelName,
    user_id: str,
    user_display: str,
    text: str,
) -> str:
    """
    Process an inbound channel message and return Luna's plain-text reply.

    Args:
        channel:      Source channel ("telegram", "discord", "slack", "webhook")
        user_id:      Stable user identifier (Telegram chat_id, Discord user snowflake, etc.)
        user_display: Human-readable name for the system prompt (e.g. "@alice")
        text:         The user's message

    Returns:
        Plain-text reply string ready to send back via the channel API.

    The owner (settings.channel_owner_ids) gets the full Luna: memory, tools,
    personality, and a conversation kept in the database. "approve CODE" /
    "deny CODE" from the owner answers a pairing request. A sender the owner
    approved gets their own guest agent (agents.py). Everyone else gets,
    per channel_stranger_mode, a pairing code, a plain chat with no access to
    memory or tools, or a fixed reply; neither the code nor the fixed reply calls a model.
    """
    from server.services.channels import agents as channel_agents, pairing as channel_pairing

    if is_owner(channel, user_id):
        if (answer := channel_pairing.owner_command(text)) is not None:
            return answer
        return await _owner_reply(channel, str(user_id), text)
    if channel_pairing.is_approved(channel, user_id):
        return await channel_agents.reply(channel, str(user_id), user_display, text)
    mode = stranger_mode()
    if mode == "pair":
        code = channel_pairing.request_code(channel, user_id, user_display)
        await _tell_owner_about(code, channel, user_display)
        return channel_pairing.code_reply(code)
    if mode == "ignore":
        # No model call: a stranger can't spend the GPU. The log line is how the owner finds their own id.
        logger.info("Channel message from %s:%s not answered (add it to channel_owner_ids to allow)",
                    channel, user_id)
        return PRIVATE_REPLY

    session = _get_session(channel, str(user_id))
    session.add("user", text)

    system = _channel_system_prompt(channel, user_display)

    full = ""
    try:
        async for token in llm.stream_chat(
            session.history[:-1] + [{"role": "user", "content": text}],
            system,
            num_ctx=2048,
            num_predict=256,
            temperature=0.65,
        ):
            full += token
    except Exception:
        # Details go to the log, not to whoever is messaging the bot.
        logger.exception("Channel reply failed (%s)", channel)
        session.history.pop()                      # don't keep a question that was never answered
        return "Sorry, I couldn't answer that right now. Try again in a moment."

    reply = _clean_for_channel(full) or "I didn't catch that — could you rephrase?"
    session.add("assistant", reply)
    return reply


# ── the owner: the full chat pipeline ─────────────────────────────────────────

CONVERSATIONS_FILE = DATA_DIR / "channel_conversations.json"
_OWNER_READ_TIMEOUT = 300.0     # agent turns with several tools can take minutes


PRIVATE_REPLY = "This is a private assistant."


def stranger_mode() -> str:
    mode = (settings.channel_stranger_mode or "auto").strip().lower()
    if mode in ("pair", "chat", "ignore"):
        return mode
    return "chat" if settings.luna_variant == "business" else "pair"


_told_owner: set[str] = set()


async def _tell_owner_about(code: str, channel: str, display: str) -> None:
    """Message the owner once per code, on the first owner account a reply can go to."""
    if code in _told_owner:
        return
    _told_owner.add(code)
    note = f"{display} on {channel} asks to talk to Luna. Reply \"approve {code}\" or \"deny {code}\"."
    senders = {"telegram": send_telegram, "whatsapp": send_whatsapp, "signal": send_signal}
    for owner in sorted(owner_ids()):
        owner_channel, _, owner_id = owner.partition(":")
        if owner_channel in senders:
            try:
                if await senders[owner_channel](owner_id, note):
                    return
            except Exception as e:
                logger.warning("Could not notify the owner on %s: %s", owner_channel, e)
    logger.info("Pairing request: %s", note)


def owner_ids() -> set[str]:
    """"telegram:123,discord:456" → {"telegram:123", "discord:456"}."""
    return {p.strip().lower() for p in (settings.channel_owner_ids or "").split(",") if ":" in p and p.strip()}


def is_owner(channel: str, user_id: str | int) -> bool:
    return f"{channel}:{user_id}".lower() in owner_ids()


def _load_conversations() -> dict[str, int]:
    try:
        data = json.loads(CONVERSATIONS_FILE.read_text(encoding="utf-8"))
        return {str(k): int(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _save_conversation(key: str, conversation_id: int) -> None:
    data = _load_conversations()
    if data.get(key) == conversation_id:
        return
    data[key] = conversation_id
    try:
        CONVERSATIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
        CONVERSATIONS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError as e:
        logger.warning("Could not save the channel conversation id: %s", e)


async def _owner_reply(channel: str, user_id: str, text: str) -> str:
    """Run the message through Luna's own chat pipeline, as the desktop app does, and return the text reply.

    Risky actions are turned down at once: nobody is at the desktop to approve
    them, and the reply says what was skipped.
    """
    import httpx

    key = f"{channel}:{user_id}"
    payload: dict = {"message": text, "standalone": True}
    if conversation_id := _load_conversations().get(key):
        payload["conversation_id"] = conversation_id
    base = f"http://127.0.0.1:{settings.port}/api/chat"
    parts: list[str] = []
    skipped: list[str] = []
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(connect=10.0, read=_OWNER_READ_TIMEOUT,
                                                           write=30.0, pool=5.0)) as client:
            async with client.stream("POST", f"{base}/stream?cli=true", json=payload) as resp:
                if resp.status_code != 200:
                    raise RuntimeError(f"chat stream returned {resp.status_code}")
                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    try:
                        event = json.loads(line[6:])
                    except ValueError:
                        continue
                    if event.get("conversation_id"):
                        _save_conversation(key, int(event["conversation_id"]))
                    kind = event.get("type")
                    if kind == "message_part":
                        parts.append(str(event.get("content") or ""))
                    elif kind == "confirmation_required" and event.get("confirm_id"):
                        skipped.append(str(event.get("message") or "a risky action"))
                        await client.post(f"{base}/confirm/{event['confirm_id']}", json={"approved": False})
    except Exception:
        logger.exception("Channel owner reply failed (%s)", channel)
        return "Sorry, I couldn't finish that right now. Try again in a moment."

    reply = _clean_for_channel("\n\n".join(p.strip() for p in parts if p.strip()))
    if skipped:
        reply = (reply + "\n\n" if reply else "") + "Skipped (needs approval in the Luna app): " + "; ".join(skipped)
    return reply or "Done."


# ── outbound helpers (used by channel routers to send replies) ────────────────

async def send_telegram(chat_id: str | int, text: str) -> bool:
    """Send a message to a Telegram chat via Bot API."""
    if not settings.telegram_bot_token:
        return False
    import httpx
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(url, json={"chat_id": chat_id, "text": text, "parse_mode": "Markdown"})
            return r.status_code == 200
    except Exception:
        return False


async def send_discord(channel_id: str, text: str) -> bool:
    """Send a message to a Discord channel via Bot API."""
    if not settings.discord_bot_token:
        return False
    import httpx
    url = f"https://discord.com/api/v10/channels/{channel_id}/messages"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(
                url,
                headers={"Authorization": f"Bot {settings.discord_bot_token}"},
                json={"content": text[:2000]},
            )
            return r.status_code in (200, 201)
    except Exception:
        return False


async def send_slack(channel_id: str, text: str) -> bool:
    """Post a message to a Slack channel via Web API."""
    if not settings.slack_bot_token:
        return False
    import httpx
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(
                "https://slack.com/api/chat.postMessage",
                headers={
                    "Authorization": f"Bearer {settings.slack_bot_token}",
                    "Content-Type": "application/json",
                },
                json={"channel": channel_id, "text": text},
            )
            return r.json().get("ok", False)
    except Exception:
        return False


async def send_whatsapp(to: str, text: str) -> bool:
    """Send a text through the WhatsApp Cloud API."""
    if not (settings.whatsapp_access_token and settings.whatsapp_phone_number_id):
        return False
    import httpx
    url = f"https://graph.facebook.com/v21.0/{settings.whatsapp_phone_number_id}/messages"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(
                url,
                headers={"Authorization": f"Bearer {settings.whatsapp_access_token}"},
                json={"messaging_product": "whatsapp", "to": str(to), "type": "text",
                      "text": {"body": text[:4096]}},
            )
            return r.status_code == 200
    except Exception:
        return False


async def send_signal(recipient: str, text: str) -> bool:
    """Send a message through signal-cli-rest-api."""
    if not (settings.signal_api_url and settings.signal_number):
        return False
    import httpx
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(
                f"{settings.signal_api_url.rstrip('/')}/v2/send",
                json={"message": text, "number": settings.signal_number, "recipients": [str(recipient)]},
            )
            return r.status_code in (200, 201)
    except Exception:
        return False
