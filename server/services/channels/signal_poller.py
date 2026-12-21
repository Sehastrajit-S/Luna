"""Signal channel: polls signal-cli-rest-api for new messages and answers them.

signal-cli-rest-api (github.com/bbernhard/signal-cli-rest-api) runs next to
Luna with a registered number. Luna asks it for new messages every few seconds,
so Signal needs no public URL. Replies go through channel_bridge, which applies
the same owner, guest and pairing rules as every other channel.
"""
from __future__ import annotations

import asyncio
import logging
from urllib.parse import quote

import httpx

from server.config import settings

logger = logging.getLogger("luna.signal")

POLL_SECONDS = 3.0
_MAX_BACKOFF = 60.0


def configured() -> bool:
    return bool(settings.signal_api_url and settings.signal_number)


def parse_messages(payload) -> list[tuple[str, str, str]]:
    """(sender, display name, text) for every text message in a /v1/receive response."""
    out: list[tuple[str, str, str]] = []
    for item in payload if isinstance(payload, list) else []:
        envelope = (item or {}).get("envelope") or {}
        data = envelope.get("dataMessage") or {}
        text = (data.get("message") or "").strip()
        sender = envelope.get("sourceNumber") or envelope.get("source") or envelope.get("sourceUuid") or ""
        if not text or not sender or sender == settings.signal_number:
            continue
        out.append((str(sender), envelope.get("sourceName") or str(sender), text))
    return out


async def _answer(sender: str, display: str, text: str) -> None:
    from server.services.channels.bridge import handle_channel_message, send_signal
    try:
        reply = await handle_channel_message("signal", sender, display, text)
        await send_signal(sender, reply)
    except Exception:
        logger.exception("Signal reply failed")


async def poll_once(client: httpx.AsyncClient) -> int:
    url = f"{settings.signal_api_url.rstrip('/')}/v1/receive/{quote(settings.signal_number)}"
    r = await client.get(url)
    r.raise_for_status()
    messages = parse_messages(r.json())
    for sender, display, text in messages:
        asyncio.create_task(_answer(sender, display, text))
    return len(messages)


async def run_forever() -> None:
    backoff = POLL_SECONDS
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=5.0)) as client:
        while True:
            try:
                await poll_once(client)
                backoff = POLL_SECONDS
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning("Signal poll failed (%s); retrying in %.0f s", type(e).__name__, backoff)
                backoff = min(backoff * 2, _MAX_BACKOFF)
            await asyncio.sleep(backoff)
