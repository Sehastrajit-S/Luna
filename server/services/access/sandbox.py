"""The sandbox guest agents work in.

Guests (approved senders who aren't the owner) never reach Luna's own tools:
no desktop, files, messages, memory or accounts. They get exactly the tools in
GUEST_TOOLS, and the allowlist is enforced here, not by the prompt:

- web_search   the same search Luna uses
- read_page    fetches public pages only: private, loopback and link-local
               addresses are refused, after every redirect
- run_python   runs in a throwaway Docker container: no network, read-only
               filesystem, 256 MB, half a CPU, 64 processes, no capabilities,
               an unprivileged user, killed after sandbox_timeout_seconds
- remember     writes to that guest's own notes (channels/agents.py)
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import shutil
import socket
import uuid
from urllib.parse import urljoin, urlparse

import httpx

from server.config import settings

logger = logging.getLogger("luna.sandbox")

OUTPUT_LIMIT = 4000
_MAX_REDIRECTS = 3


def _spec(name: str, description: str, properties: dict, required: tuple[str, ...]) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": list(required)},
    }}


GUEST_TOOLS: dict[str, dict] = {
    "web_search": _spec("web_search", "Search the web.",
                        {"query": {"type": "string", "description": "Search query"}}, ("query",)),
    "read_page": _spec("read_page", "Read the text of a public web page.",
                       {"url": {"type": "string", "description": "http(s) URL"}}, ("url",)),
    "run_python": _spec("run_python", "Run Python 3 in an isolated sandbox with no internet and no files. "
                                      "Print what you need; output is cut at 4000 characters.",
                        {"code": {"type": "string", "description": "Python source"}}, ("code",)),
    "remember": _spec("remember", "Save a short note about this person or conversation for next time.",
                      {"note": {"type": "string", "description": "One short fact"}}, ("note",)),
}


class SandboxError(RuntimeError):
    pass


# ── Docker ────────────────────────────────────────────────────────────────────

_docker_ok: bool | None = None


async def docker_available() -> bool:
    """True when a Docker engine answers. Checked once per process."""
    global _docker_ok
    if _docker_ok is None:
        if not shutil.which("docker"):
            _docker_ok = False
        else:
            try:
                proc = await asyncio.create_subprocess_exec(
                    "docker", "version", "--format", "{{.Server.Version}}",
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
                out, _ = await asyncio.wait_for(proc.communicate(), timeout=10)
                _docker_ok = proc.returncode == 0 and bool(out.strip())
            except (OSError, asyncio.TimeoutError):
                _docker_ok = False
    return _docker_ok


def docker_command(image: str | None = None, name: str = "") -> list[str]:
    """The locked-down `docker run` that executes Python read from stdin."""
    return [
        "docker", "run", "--rm", "-i", "--pull", "never",
        *(["--name", name] if name else []),
        "--network", "none",
        "--memory", "256m", "--memory-swap", "256m",
        "--cpus", "0.5",
        "--pids-limit", "64",
        "--read-only", "--tmpfs", "/tmp:rw,size=16m,noexec",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--user", "65534:65534",
        image or settings.sandbox_image,
        "python", "-I", "-",
    ]


async def _docker(*args: str, timeout: float) -> int:
    proc = await asyncio.create_subprocess_exec(
        "docker", *args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    try:
        return await asyncio.wait_for(proc.wait(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return -1


async def _ensure_image(image: str) -> bool:
    """Pull the image once, outside the timed run, so its download log never reaches the guest."""
    if await _docker("image", "inspect", image, timeout=15) == 0:
        return True
    logger.info("Pulling sandbox image %s", image)
    return await _docker("pull", "--quiet", image, timeout=300) == 0


async def run_python(code: str) -> str:
    if not code.strip():
        return "No code given."
    if not await docker_available():
        return "The sandbox isn't available (Docker isn't running), so code can't be run."
    image = settings.sandbox_image
    if not await _ensure_image(image):
        return f"The sandbox image {image} couldn't be downloaded, so code can't be run."
    timeout = max(5, int(settings.sandbox_timeout_seconds or 20))
    name = f"luna-sandbox-{uuid.uuid4().hex[:12]}"
    proc = await asyncio.create_subprocess_exec(
        *docker_command(image, name), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(code.encode("utf-8")), timeout=timeout)
    except asyncio.TimeoutError:
        # Killing the docker client leaves the container running: remove it by name.
        proc.kill()
        await proc.wait()
        await _docker("rm", "-f", name, timeout=30)
        return f"Stopped: the code ran longer than {timeout} seconds."
    text = out.decode("utf-8", errors="replace").strip()
    if len(text) > OUTPUT_LIMIT:
        text = text[:OUTPUT_LIMIT] + "\n[output cut]"
    if proc.returncode == 137:
        return (text + "\n" if text else "") + "Stopped: the code used more than 256 MB of memory."
    return text or f"(no output, exit code {proc.returncode})"


# ── Public web only ───────────────────────────────────────────────────────────

def _public_host(host: str) -> bool:
    """Every address the host resolves to must be public."""
    if not host:
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:
            return False
    return True


async def read_page(url: str, max_chars: int = 3000) -> str:
    from server.services.research.web_tools import _UA, _strip_html

    current = (url or "").strip()
    async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0), follow_redirects=False) as client:
        for _ in range(_MAX_REDIRECTS + 1):
            parts = urlparse(current)
            if parts.scheme not in ("http", "https"):
                return "Only http and https pages can be read."
            if not await asyncio.to_thread(_public_host, parts.hostname or ""):
                return "That address isn't a public website, so it can't be read."
            try:
                r = await client.get(current, headers={"User-Agent": _UA})
            except httpx.HTTPError as e:
                return f"Couldn't read the page: {type(e).__name__}"
            if r.is_redirect and r.headers.get("location"):
                current = urljoin(current, r.headers["location"])
                continue
            if r.status_code >= 400:
                return f"The page returned HTTP {r.status_code}."
            text = _strip_html(r.text)[:max_chars]
            return f"Source: {current}\n\n{text}"
    return "Too many redirects."


# ── Dispatch ──────────────────────────────────────────────────────────────────

async def run_guest_tool(name: str, args: dict, *, remember) -> str:
    """Run one guest tool. `remember(note) -> str` saves to the calling guest's notes."""
    if name not in GUEST_TOOLS:
        raise SandboxError(f"{name} isn't available here.")
    if name == "web_search":
        from server.services.research.web_tools import web_search
        return (await web_search(str(args.get("query", ""))))[:OUTPUT_LIMIT]
    if name == "read_page":
        return await read_page(str(args.get("url", "")))
    if name == "run_python":
        return await run_python(str(args.get("code", "")))
    return remember(str(args.get("note", "")))
