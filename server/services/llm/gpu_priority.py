"""Who gets the GPU: a conversation first, background camera work second.

The GPU PC holds one big model at a time (the chat model and the camera's vision model don't both fit in
12 GB). The camera page's training-data recorder used to describe a frame every ~10 s, so a chat message
waited for that description to finish, then for the chat model to load back in: 25–80 s for "Paris".

Now a chat turn marks the GPU as taken: the recorder skips its descriptions while you're talking (and for a
short while after, since a reply is often followed by another question), and the camera's object detection
skips its turn instead of evicting the chat model in the middle of it.
"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager

logger = logging.getLogger(__name__)

AFTER_CHAT = 90.0          # seconds after a reply during which background vision stays off the GPU
HOLD_MODEL = 15.0          # seconds the chat model stays after a reply (a follow-up often comes) before camera labels resume

_active = 0
_last_end = 0.0
_last_model_end = 0.0       # the last turn that used the chat model
_idle = asyncio.Event()
_idle.set()


def _now() -> float:
    return time.monotonic()


async def _free_vision() -> None:
    """Unload the camera's vision model while a reply is written. Both fit in 12 GB only with nothing else on
    the GPU; with Chrome and the 240 Hz desktop on it too, Windows pages GPU memory and a 3 s reply took 30–60 s.
    When the chat model is already loaded next to it there is room for both, and nothing is unloaded.
    The 3B vision model reloads in ~2 s once the reply is done (camera detection stays off meanwhile)."""
    import httpx
    from server.config import settings

    from server.services.llm.targets import ollama_base_url, ollama_model
    base = ollama_base_url()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(5.0, connect=2.0)) as client:
            loaded = (await client.get(f"{base}/api/ps")).json().get("models") or []
            names = {(m.get("name") or m.get("model") or "").split(":")[0] for m in loaded}
            if ollama_model().split(":")[0] in names:
                return                  # both are loaded already: they fit, and unloading one would only cost a reload
            for m in loaded:
                name = m.get("name") or m.get("model") or ""
                if name.split(":")[0] == settings.vision_model.split(":")[0]:
                    await client.post(f"{base}/api/generate", json={"model": name, "keep_alive": 0})
    except Exception as e:          # noqa: BLE001 — freeing memory is an optimisation, never a reason to fail a chat
        logger.debug("Couldn't unload the vision model: %s", e)


@asynccontextmanager
async def chat_turn(keep_vision: bool = False):
    """Wrap one chat turn (the whole streamed reply). keep_vision: the vision model answers this one."""
    global _active, _last_end, _last_model_end
    _active += 1
    _idle.clear()
    if _active == 1 and not keep_vision:
        asyncio.create_task(_free_vision())
    try:
        yield
    finally:
        _active -= 1
        _last_end = _now()
        if not keep_vision:
            _last_model_end = _last_end
        if _active <= 0:
            _active = 0
            _idle.set()


def pc_in_game() -> bool:
    """A game or film fills the GPU PC's screen. Luna's own unasked-for work waits: a check-in loaded the 6 GB chat
    model in the middle of a match and the game stuttered. What the user asks for still runs."""
    from server.services.training import dataset_recorder

    return bool((dataset_recorder.pc_state() or {}).get("full_screen"))


def chatting(window: float = AFTER_CHAT) -> bool:
    """A chat turn is running, or ended less than `window` seconds ago."""
    return _active > 0 or (_last_end and _now() - _last_end < window)


def camera_may_run() -> bool:
    """Live camera labels may use the GPU: nobody is mid-conversation with the chat model. They never wait for it
    (several open cameras used to line up here, each adding to the next one's wait): they skip and try again."""
    return _active == 0 and not (_last_model_end and _now() - _last_model_end < HOLD_MODEL)
