"""The AI-engine dashboard on the server's own screen (server/services/diagnostics/engine_status.py)."""
import logging
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from server.services.diagnostics import engine_status

router = APIRouter(prefix="/api/engine", tags=["engine"])
client_log = logging.getLogger("luna.client")

# Things that go wrong in the app itself, where the server would otherwise see nothing.
_CLIENT_EVENTS = {
    "mic_reopened": "The microphone had stopped; opened again",
    "mic_silent": "The microphone is on but gives no sound",
    "mic_blocked": "The browser did not give Luna the microphone",
    "mic_waiting": "The browser has not answered about the microphone for 12 seconds",
    "sound_restarted": "The page's sound engine was stuck; a tap started a new one",
    "mic_failed": "The microphone had stopped and could not be opened again",
}


@router.get("/status")
async def status():
    return await engine_status.status()


@router.get("/screen")
async def screen(showing: str = Query("", max_length=16)):
    return engine_status.screen(showing)


class ClientEvent(BaseModel):
    kind: Literal["mic_reopened", "mic_failed", "mic_silent", "mic_blocked", "mic_waiting", "sound_restarted"]
    detail: str = Field("", max_length=80, pattern=r"^[\w ,.-]*$")


@router.post("/client-event")
async def client_event(event: ClientEvent):
    client_log.warning(_CLIENT_EVENTS[event.kind] + (f" ({event.detail})" if event.detail else ""))
    return {"ok": True}
