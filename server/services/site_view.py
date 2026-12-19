"""Luna's own browser for the page panel: a website open on the server, shown live beside the conversation.

"Open the Python website": most sites refuse to be shown inside another page, so a Chromium on the server opens it,
its picture is streamed to the panel (routers/site_view.py), and taps, scrolling and typing go back to it.

Everything the browser loads goes through the small proxy below, which connects to public addresses only: the
container shares the server's network, and a web page must not reach the services on it. Each page gets its own
private window with nothing signed in, forgotten when it closes. The browser says what it is; a site that turns it
away stays closed (SiteError) and the user gets a link instead.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import ipaddress
import logging
import re
import secrets
import socket
import time
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 1024, 1200
LOAD_S = 15
MAX_VIEWS = 3                # the server is small: the page used longest ago closes first
IDLE_S = 300                 # nobody watching for this long: the page closes
UNWATCHED_S = 60             # opened but the panel never connected
KEYS = {"Enter", "Backspace", "Delete", "Tab", "Escape", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "PageUp", "PageDown", "Home", "End"}
EDITING_JS = """() => { const e = document.activeElement; return !!e && (e.isContentEditable || e.tagName === 'TEXTAREA' ||
  (e.tagName === 'INPUT' && !['button','submit','checkbox','radio','range','file','color','image','reset'].includes(e.type))) }"""


class SiteError(Exception):
    """The site couldn't be opened."""


def _public_address(host: str, port: int) -> str | None:
    """One checked address to connect to (the same one, so a second lookup can't answer differently)."""
    try:
        found = {i[4][0].split("%")[0] for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        return None
    ips = [ipaddress.ip_address(a) for a in found]
    if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
        return None
    return str(min(ips, key=lambda ip: ip.version))


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    with contextlib.suppress(OSError, asyncio.IncompleteReadError):
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    with contextlib.suppress(OSError, RuntimeError):
        writer.close()


async def _proxy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """One browser connection: web ports on public addresses, nothing else."""
    out = None
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
        method, target, version = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ", 2)
        parts = urlsplit(f"//{target}" if method == "CONNECT" else target)
        host, port = parts.hostname or "", parts.port or (443 if method == "CONNECT" else 80)
        address = await asyncio.to_thread(_public_address, host, port) if port in (80, 443) else None
        if not address:
            writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
            return
        back, out = await asyncio.wait_for(asyncio.open_connection(address, port), 10)
        if method == "CONNECT":
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        else:                                 # plain http: one request per connection, so each one is checked
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            rest = re.sub(rb"(?im)^(?:proxy-connection|connection):.*\r\n", b"", head.split(b"\r\n", 1)[1])
            out.write(f"{method} {path} {version}\r\nConnection: close\r\n".encode("latin-1") + rest)
        await asyncio.gather(_pipe(reader, out), _pipe(back, writer))
    except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        pass
    finally:
        for w in (writer, out):
            if w:
                with contextlib.suppress(OSError, RuntimeError):
                    w.close()


class View:
    """One open page."""

    def __init__(self, context, page, conversation_id: int | None):
        self.id = secrets.token_urlsafe(18)          # knowing it is what lets a panel watch and steer
        self.context, self.page, self.conversation_id = context, page, conversation_id
        self.watchers: set[asyncio.Queue] = set()
        self.cdp = None
        self.ever_watched = False
        self.used = time.monotonic()

    def _send(self, item) -> None:
        for queue in self.watchers:
            if queue.full():                         # a slow connection skips frames, never falls behind
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            queue.put_nowait(item)

    async def start(self) -> None:
        self.cdp = await self.context.new_cdp_session(self.page)
        self.cdp.on("Page.screencastFrame", lambda e: asyncio.ensure_future(self._frame(e)))
        self.page.on("framenavigated", lambda f: self._send({"url": self.page.url}) if f == self.page.main_frame else None)
        self.page.on("popup", lambda p: asyncio.ensure_future(self._popup(p)))
        self.page.on("close", lambda _: self._send(None))

    async def _frame(self, event: dict) -> None:
        from playwright.async_api import Error
        self._send(base64.b64decode(event["data"]))
        with contextlib.suppress(Error):
            await self.cdp.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})

    async def _popup(self, popup) -> None:
        """A link that opens a new tab opens here instead: the panel shows one page."""
        from playwright.async_api import Error
        with contextlib.suppress(Error):
            await popup.wait_for_load_state("commit", timeout=8000)
            url = popup.url
            await popup.close()
            if url.startswith(("http://", "https://")):
                await self.page.goto(url, wait_until="commit", timeout=LOAD_S * 1000)

    async def watch(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=3)
        self.watchers.add(queue)
        self.ever_watched, self.used = True, time.monotonic()
        queue.put_nowait({"url": self.page.url})
        queue.put_nowait(await self.page.screenshot(type="jpeg", quality=70))   # frames only come when something changes
        if len(self.watchers) == 1:
            await self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 65, "everyNthFrame": 2})
        return queue

    async def unwatch(self, queue: asyncio.Queue) -> None:
        from playwright.async_api import Error
        self.watchers.discard(queue)
        self.used = time.monotonic()
        if not self.watchers:
            with contextlib.suppress(Error):
                await self.cdp.send("Page.stopScreencast")

    async def do(self, act: dict) -> None:
        """One thing the user did in the panel. Places are fractions of the picture, 0 to 1."""
        self.used = time.monotonic()
        kind, size = act.get("do"), self.page.viewport_size or {"width": WIDTH, "height": HEIGHT}
        at = [min(1.0, max(0.0, float(act.get(k) or 0))) * size[side] for k, side in (("x", "width"), ("y", "height"))]
        if kind == "tap":
            await self.page.mouse.click(*at)
            await asyncio.sleep(0.15)
            self._send({"editing": bool(await self.page.evaluate(EDITING_JS))})
        elif kind == "scroll":
            await self.page.mouse.move(*at)
            await self.page.mouse.wheel(0, max(-4000.0, min(4000.0, float(act.get("dy") or 0))))
        elif kind == "type":
            await self.page.keyboard.insert_text(str(act.get("text") or "")[:2000])
        elif kind == "key" and act.get("key") in KEYS:
            await self.page.keyboard.press(act["key"])
        elif kind == "back":
            await self.page.go_back(wait_until="commit", timeout=LOAD_S * 1000)
        elif kind == "size":
            await self.page.set_viewport_size({"width": int(min(1600, max(320, float(act.get("w") or WIDTH)))),
                                               "height": int(min(1600, max(320, float(act.get("h") or HEIGHT))))})
            await asyncio.sleep(0.2)                 # laid out again
            self._send(await self.page.screenshot(type="jpeg", quality=70))


class _Browser:
    """The shared Chromium: started for the first page, stopped after the last one."""

    def __init__(self) -> None:
        self.views: dict[str, View] = {}
        self.lock = asyncio.Lock()
        self.playwright = self.browser = self.proxy = self.sweeper = None

    async def _start(self) -> None:
        if self.browser and self.browser.is_connected():
            return
        await self._stop()
        from playwright.async_api import async_playwright
        self.proxy = await asyncio.start_server(_proxy, "127.0.0.1", 0)
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(
            proxy={"server": f"http://127.0.0.1:{self.proxy.sockets[0].getsockname()[1]}", "bypass": "<-loopback>"},
            args=["--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--disable-quic", "--disable-dev-shm-usage"])
        self.sweeper = asyncio.create_task(self._sweep())

    async def _stop(self) -> None:
        for view in self.views.values():
            view._send(None)
        self.views.clear()
        for closing in (self.browser and self.browser.close, self.playwright and self.playwright.stop):
            if closing:
                with contextlib.suppress(Exception):     # already gone
                    await asyncio.wait_for(closing(), 10)
        if self.proxy:
            self.proxy.close()
        self.playwright = self.browser = self.proxy = None

    async def open(self, url: str, conversation_id: int | None) -> tuple[View, str]:
        try:
            from playwright.async_api import Error
        except ImportError as e:
            raise SiteError("No browser is installed on the server.") from e
        async with self.lock:
            context = None
            try:
                await self._start()
                for old in [v for v in self.views.values() if v.conversation_id == conversation_id]:
                    await self.close(old)
                while len(self.views) >= MAX_VIEWS:
                    await self.close(min(self.views.values(), key=lambda v: v.used))
                context = await self.browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, accept_downloads=False,
                                                         device_scale_factor=1.5, service_workers="block")
                page = await context.new_page()
                answer = await page.goto(url, wait_until="domcontentloaded", timeout=LOAD_S * 1000)
                if answer is None or answer.status >= 400:
                    raise SiteError(f"The site answered {answer.status if answer else 'nothing'}.")
                with contextlib.suppress(Error):
                    await page.wait_for_load_state("load", timeout=2500)
                view = View(context, page, conversation_id)
                await view.start()
                html = await page.content()
                self.views[view.id] = view
                return view, html
            except (Error, OSError, SiteError) as e:
                if context:
                    with contextlib.suppress(Error):
                        await context.close()
                raise e if isinstance(e, SiteError) else SiteError(str(e).splitlines()[0][:200]) from e

    async def close(self, view: View) -> None:
        from playwright.async_api import Error
        self.views.pop(view.id, None)
        view._send(None)
        with contextlib.suppress(Error):
            await view.context.close()

    async def _sweep(self) -> None:
        empty_since = time.monotonic()
        while True:
            await asyncio.sleep(15)
            now = time.monotonic()
            async with self.lock:
                for view in list(self.views.values()):
                    if not view.watchers and now - view.used > (IDLE_S if view.ever_watched else UNWATCHED_S):
                        await self.close(view)
                if self.views:
                    empty_since = now
                elif now - empty_since > 60:
                    await self._stop()
                    return


_browser = _Browser()


async def open_site(url: str, conversation_id: int | None = None) -> tuple[str, str, str]:
    """(view id, address it ended on, page html). Raises SiteError."""
    started = time.perf_counter()
    view, html = await _browser.open(url, conversation_id)
    logger.info("Opened %s in %.1fs", urlsplit(view.page.url).hostname, time.perf_counter() - started)
    return view.id, view.page.url, html


def get(view_id: str) -> View | None:
    return _browser.views.get(view_id)


async def showing(conversation_id: int) -> tuple[str, str] | None:
    """(address, html) of the page this conversation's panel shows now: the user may have followed a link since."""
    view = next((v for v in _browser.views.values() if v.conversation_id == conversation_id and v.watchers), None)
    if not view:
        return None
    from playwright.async_api import Error
    try:
        return view.page.url, await asyncio.wait_for(view.page.content(), 3)
    except (Error, asyncio.TimeoutError):
        return None


async def shutdown() -> None:
    async with _browser.lock:
        if _browser.sweeper:
            _browser.sweeper.cancel()
        await _browser._stop()
