"""Luna's own browser: a Chrome that Luna drives out of sight, with its own saved logins.

It is Playwright MCP (Microsoft, Apache-2.0) run as a stdio MCP server, with Luna as
the MCP client. The browser keeps its profile in data/luna-browser/profile, so the
user logs in to a site once ("log in to doordash" opens a visible window) and Luna
can read that site in the background from then on, without touching their own
browser or screen.

Pages are read from the accessibility tree, not screenshots. Each element Luna can
act on carries a ref (e.g. e42) that click and type take. Reading and opening pages
are safe; clicking and typing are risky tools that go through the approval flow.

The MCP session lives on its own thread and event loop, so it outlives any one
request and is shared by all of them. It closes itself after luna_browser_idle_s.
"""
from __future__ import annotations

import asyncio
import collections
import concurrent.futures
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from server.config import DATA_DIR, settings

logger = logging.getLogger("luna.luna_browser")

PACKAGE = "@playwright/mcp@0.0.86"
ROOT = DATA_DIR / "luna-browser"
PROFILE = ROOT / "profile"
RUNTIME = ROOT / "runtime"
OUTPUT = ROOT / "output"
CLI = RUNTIME / "node_modules" / "@playwright" / "mcp" / "cli.js"

MAX_PAGE_CHARS = 8000
START_TIMEOUT_S = 60
CALL_TIMEOUT_S = 90
LOGIN_IDLE_S = 1800          # a visible login window stays open at least this long

# A ref as Playwright MCP gives it: "e42", or "f3e17" for an element inside a frame.
_REF = re.compile(r"[a-z0-9]{0,8}e\d+")

# What Luna saw last and what it did, for the "Luna's view" page (routers/agent.py).
_LAST: dict[str, Any] = {"raw": "", "page": "", "at": ""}
_HISTORY: collections.deque = collections.deque(maxlen=30)
SCREENSHOT = "luna-view.png"

TOOLS = ("luna_browser_open", "luna_browser_read", "luna_browser_click", "luna_browser_type", "luna_browser_login")


class BrowserError(Exception):
    """kind: no_node, not_installed, failed, timeout, bad_request."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


# ── Setup ───────────────────────────────────────────────────────────────────

def find_node() -> str:
    candidates = [settings.luna_browser_node, shutil.which("node") or ""]
    if os.name == "nt":
        candidates += [r"C:\nvm4w\nodejs\node.exe",
                       os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "nodejs", "node.exe"),
                       os.path.join(os.environ.get("APPDATA", ""), "nvm", "nodejs", "node.exe")]
    else:
        candidates += ["/usr/local/bin/node", "/usr/bin/node", "/opt/homebrew/bin/node"]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    raise BrowserError("no_node", "Luna's browser needs Node.js, and I couldn't find node on this computer. "
                                  "Install Node.js (nodejs.org) or set LUNA_BROWSER_NODE to node's path.")


def _node_env(node: str) -> dict[str, str]:
    env = dict(os.environ)
    env["PATH"] = os.path.dirname(node) + os.pathsep + env.get("PATH", "")
    return env


def ensure_runtime(node: str) -> None:
    """Install the pinned Playwright MCP into data/luna-browser/runtime the first time."""
    if CLI.is_file():
        return
    npm = os.path.join(os.path.dirname(node), "npm.cmd" if os.name == "nt" else "npm")
    if not os.path.isfile(npm):
        npm = shutil.which("npm") or ""
    if not npm:
        raise BrowserError("not_installed", "Playwright MCP isn't installed and I couldn't find npm to install it. "
                                            f"Run: npm install --prefix \"{RUNTIME}\" {PACKAGE}")
    RUNTIME.mkdir(parents=True, exist_ok=True)
    logger.info("Installing %s into %s", PACKAGE, RUNTIME)
    try:
        done = subprocess.run([npm, "install", "--prefix", str(RUNTIME), PACKAGE, "--no-audit", "--no-fund"],
                              capture_output=True, text=True, timeout=300, env=_node_env(node))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BrowserError("not_installed", f"Installing Playwright MCP failed: {exc}") from exc
    if done.returncode != 0 or not CLI.is_file():
        tail = (done.stderr or done.stdout or "").strip().splitlines()[-3:]
        raise BrowserError("not_installed", "Installing Playwright MCP failed: " + " ".join(tail))


def server_args(headed: bool) -> list[str]:
    args = [str(CLI), "--browser", settings.luna_browser_channel or "chrome",
            "--user-data-dir", str(PROFILE), "--output-dir", str(OUTPUT),
            "--ignore-roots", "--image-responses", "omit"]
    if not headed:
        args.append("--headless")
    return args


# ── The session ─────────────────────────────────────────────────────────────

class _Session:
    """One Playwright MCP server, owned by a background thread with its own event loop."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.session: Any = None
        self.headed = False
        self.last_used = 0.0
        self._stop: Optional[asyncio.Event] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def running(self) -> bool:
        return self.session is not None and self._thread is not None and self._thread.is_alive()

    def ensure(self, headed: bool) -> None:
        """Start it, or restart it with a visible window when one is needed."""
        with self._lock:
            if self.running and (self.headed or not headed):
                return
            self._shutdown()
            node = find_node()
            ensure_runtime(node)
            for folder in (PROFILE, OUTPUT):
                folder.mkdir(parents=True, exist_ok=True)
            show = headed or not settings.luna_browser_headless
            ready: concurrent.futures.Future = concurrent.futures.Future()
            loop = asyncio.new_event_loop()
            self.loop = loop
            self._thread = threading.Thread(target=self._run, args=(loop, node, show, ready),
                                            name="luna-browser", daemon=True)
            self._thread.start()
            try:
                ready.result(timeout=START_TIMEOUT_S)
            except concurrent.futures.TimeoutError as exc:
                self._shutdown()
                raise BrowserError("timeout", "Luna's browser didn't start within a minute.") from exc
            self.headed, self.last_used = show, time.monotonic()

    def _run(self, loop, node, headed, ready) -> None:
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._main(node, headed, ready))
        finally:
            loop.close()

    async def _main(self, node: str, headed: bool, ready: concurrent.futures.Future) -> None:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(command=node, args=server_args(headed), cwd=str(OUTPUT), env=_node_env(node))
        self._stop = asyncio.Event()
        idle = max(settings.luna_browser_idle_s, LOGIN_IDLE_S if headed else 0)
        # The server's own log goes to a file: inside Luna, sys.stderr is a logging wrapper with no
        # file handle, and a subprocess can't write to that.
        errlog = open(ROOT / "server.log", "a", encoding="utf-8", errors="replace")
        try:
            async with stdio_client(params, errlog=errlog) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    self.session = session
                    self.last_used = time.monotonic()
                    ready.set_result(True)
                    while not self._stop.is_set():
                        try:
                            await asyncio.wait_for(self._stop.wait(), timeout=15)
                        except asyncio.TimeoutError:
                            if time.monotonic() - self.last_used > idle:
                                logger.info("Closing Luna's browser after %ss unused", idle)
                                break
                    try:
                        await asyncio.wait_for(session.call_tool("browser_close", {}), timeout=10)
                    except Exception:
                        pass
        except BaseException as exc:      # noqa: BLE001 - reported to whoever is waiting
            if not ready.done():
                ready.set_exception(BrowserError("failed", f"Luna's browser couldn't start: {_reason(exc)}"))
            else:
                logger.warning("Luna's browser stopped: %s", _reason(exc))
        finally:
            self.session = None
            errlog.close()

    def _shutdown(self) -> None:
        if self._thread and self._thread.is_alive() and self.loop and self._stop:
            self.loop.call_soon_threadsafe(self._stop.set)
            self._thread.join(timeout=15)
        self.session = None
        self._thread = None

    def close(self) -> None:
        with self._lock:
            self._shutdown()

    async def call(self, tool: str, args: dict, *, headed: bool = False, timeout: float = CALL_TIMEOUT_S,
                   touch: bool = True) -> str:
        """touch=False (screenshots for the viewer) doesn't count as use, so it can't keep the browser open."""
        await asyncio.to_thread(self.ensure, headed)
        session, loop = self.session, self.loop
        if session is None or loop is None:
            raise BrowserError("failed", "Luna's browser closed unexpectedly. Try again.")
        if touch:
            self.last_used = time.monotonic()
        future = asyncio.run_coroutine_threadsafe(session.call_tool(tool, args), loop)
        try:
            result = await asyncio.wait_for(asyncio.wrap_future(future), timeout)
        except asyncio.TimeoutError as exc:
            future.cancel()
            raise BrowserError("timeout", f"The page didn't respond within {int(timeout)} seconds.") from exc
        finally:
            if touch:
                self.last_used = time.monotonic()
        text = "\n".join(getattr(c, "text", "") for c in result.content if getattr(c, "type", "") == "text")
        if result.isError:
            raise BrowserError("failed", _error_text(text))
        return text


def _reason(exc: BaseException) -> str:
    inner = getattr(exc, "exceptions", None)
    while inner:                                  # ExceptionGroup from anyio: report the real one
        exc = inner[0]
        inner = getattr(exc, "exceptions", None)
    return str(exc) or type(exc).__name__


def _error_text(text: str) -> str:
    text = re.sub(r"^#+\s*Error\s*", "", text.strip(), flags=re.I).strip()
    return re.sub(r"^Error:\s*", "", text)[:400] or "the browser reported an error"


_SESSION = _Session()


def close() -> None:
    _SESSION.close()


# ── Reading pages ───────────────────────────────────────────────────────────

_PAGE_LINE = re.compile(r"^- Page (URL|Title): (.*)$", re.M)
_YAML = re.compile(r"```yaml\n(.*?)```", re.S)
# A node with no name and no text of its own: "- generic [ref=e12]:", "- row [ref=e5]", "- cell:".
_BARE = re.compile(r"^-\s+[\w-]+(?:\s+\[[^\]]*\])*\s*:?\s*$")
_NOISE_ATTR = re.compile(r"\s*\[cursor=pointer\]")
_PUNCT = re.compile(r'^-\s+text:\s*"?[^\w"]{0,3}"?\s*$')       # "- text: "|"", "- text: ("


def compact_snapshot(text: str, max_chars: int = MAX_PAGE_CHARS) -> str:
    """The page as short lines a small model can read: names, text, links and refs, without layout nodes."""
    meta = dict(_PAGE_LINE.findall(text))
    body = _YAML.search(text)
    lines: list[str] = []
    for raw in (body.group(1) if body else text).splitlines():
        line = _NOISE_ATTR.sub("", raw.strip())
        if not line or _BARE.match(line) or _PUNCT.match(line):
            continue
        if line.startswith("- /url:"):
            line = "  " + line[2:][:120]
        lines.append(line)
    head = f"Page: {meta.get('Title', '').strip() or '(no title)'} | {meta.get('URL', '').strip()}"
    out, used = [head], len(head)
    for i, line in enumerate(lines):
        if used + len(line) + 1 > max_chars:
            out.append(f"… ({len(lines) - i} more lines not shown; use find to look for something specific)")
            break
        out.append(line)
        used += len(line) + 1
    return "\n".join(out)


def find_in_page(page: str, find: str, context: int = 2) -> str:
    """Only the lines mentioning any word of `find`, with a little context around each."""
    lines = page.splitlines()
    head, rest = lines[:1], lines[1:]
    words = [w for w in re.findall(r"\w+", find.lower()) if len(w) > 1]
    keep: set[int] = set()
    for i, line in enumerate(rest):
        if any(w in line.lower() for w in words):
            keep.update(range(max(0, i - context), min(len(rest), i + context + 1)))
    if not keep:
        return "\n".join(head + [f"Nothing on this page mentions “{find}”."])
    return "\n".join(head + [rest[i] for i in sorted(keep)])


def normalise_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        raise BrowserError("bad_request", "Say which site or URL to open.")
    if re.match(r"^[a-z][a-z0-9+.-]*://", url, re.I):
        if not url.lower().startswith(("http://", "https://")):
            raise BrowserError("bad_request", "Luna's browser only opens http and https pages.")
        return url
    if " " in url or "." not in url:
        raise BrowserError("bad_request", f"“{url}” isn't a web address. Give a URL like doordash.com/orders.")
    return "https://" + url


# ── Tools ───────────────────────────────────────────────────────────────────

async def _page(find: str = "") -> str:
    raw = await _SESSION.call("browser_snapshot", {})
    page = compact_snapshot(raw, max_chars=10 ** 6 if find else MAX_PAGE_CHARS)
    shown = find_in_page(page, find)[:MAX_PAGE_CHARS] if find else page
    _LAST.update(raw=raw, page=shown, at=datetime.now().strftime("%H:%M:%S"))
    return shown


async def run_tool(name: str, args: dict) -> str:
    """Run one luna_browser_* tool. Raises BrowserError with an actionable message."""
    entry = {"at": datetime.now().strftime("%H:%M:%S"), "tool": name,
             "args": {k: (f"<{len(str(v))} chars>" if k == "text" else str(v)[:120]) for k, v in args.items()}}
    _HISTORY.appendleft(entry)
    try:
        result = await _run_tool(name, args)
    except BrowserError as exc:
        entry["result"] = f"failed: {exc.message}"
        raise
    entry["result"] = result.splitlines()[0][:160] if result else ""
    return result


def view_state() -> dict:
    """Is it running, the last page exactly as Luna read it, the raw MCP snapshot, recent actions."""
    return {"running": _SESSION.running, "headed": _SESSION.headed if _SESSION.running else False,
            "last": dict(_LAST), "history": list(_HISTORY)}


async def screenshot() -> Optional[Path]:
    """A fresh screenshot of the page open in Luna's browser, or None when it isn't running.
    Never starts the browser just to take one."""
    if not _SESSION.running:
        return None
    await _SESSION.call("browser_take_screenshot", {"type": "png", "filename": SCREENSHOT}, touch=False)
    path = OUTPUT / SCREENSHOT
    return path if path.is_file() else None


async def _run_tool(name: str, args: dict) -> str:
    if name == "luna_browser_open":
        await _SESSION.call("browser_navigate", {"url": normalise_url(args.get("url", ""))})
        return await _page(args.get("find", ""))

    if name == "luna_browser_read":
        return await _page(args.get("find", ""))

    if name in ("luna_browser_click", "luna_browser_type"):
        ref = str(args.get("ref", "")).strip()
        if not _REF.fullmatch(ref):
            raise BrowserError("bad_request", "Give the element's ref from the page, like e42. Read the page first.")
        call = {"element": str(args.get("element", "")) or ref, "target": ref}
        if name == "luna_browser_click":
            await _SESSION.call("browser_click", call)
        else:
            call.update(text=str(args.get("text", "")), submit=bool(args.get("submit", False)))
            await _SESSION.call("browser_type", call)
        return await _page()

    if name == "luna_browser_login":
        url = normalise_url(args.get("site", ""))
        await _SESSION.call("browser_navigate", {"url": url}, headed=True)
        return (f"Opened {url} in Luna's browser, in a window on this computer. Ask the user to log in there "
                "and tell you when they're done. Luna's browser keeps the login, so after that you can read "
                "the site with luna_browser_open without asking them again.")

    raise BrowserError("bad_request", f"Unknown browser tool {name}.")
