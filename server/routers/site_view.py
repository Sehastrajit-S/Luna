"""The panel's live connection to a page in Luna's own browser: WS /api/site-view/{id}.

Out: the page's picture (JPEG, binary) and {"url"} / {"editing"}. In: {"do": "tap" | "scroll" | "type" | "key" | "back" | "size"}.
"""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from server.services.browser import site_view

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/site-view", tags=["site-view"])
GONE = 4404


@router.websocket("/{view_id}")
async def watch(ws: WebSocket, view_id: str):
    await ws.accept()
    view = site_view.get(view_id)
    if view is None:
        await ws.close(GONE)
        return
    from playwright.async_api import Error

    queue = None

    async def show() -> None:
        while (item := await queue.get()) is not None:
            await (ws.send_bytes(item) if isinstance(item, bytes) else ws.send_text(json.dumps(item)))
        await ws.close(GONE)

    async def listen() -> None:
        while True:
            try:
                act = json.loads(await ws.receive_text())
                if isinstance(act, dict):
                    await view.do(act)
            except (ValueError, TypeError, Error) as e:        # a bad message, or a page that went away mid-tap
                logger.info("Panel action not done: %s", str(e).splitlines()[0][:120] if str(e) else type(e).__name__)

    tasks = []
    try:
        queue = await view.watch()
        tasks = [asyncio.create_task(show()), asyncio.create_task(listen())]
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except (WebSocketDisconnect, RuntimeError, Error):
        pass                                                   # the panel closed
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if queue is not None:
            await view.unwatch(queue)
