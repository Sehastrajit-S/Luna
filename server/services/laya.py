"""Laya on this machine: Luna's fast intent router and feeling reader, set up and run by Luna itself.

Laya (Convai Innovations, Apache-2.0) reads a message through a 0.8B model and answers a typed question about it
in a fraction of a second, with a calibrated confidence. Luna's trained heads for it (router, feeling, moment) are
published at settings.laya_models_repo on Hugging Face.

Laya needs torch and transformers, which Luna's own environment doesn't carry, so it gets its own:

    data/laya/env      its Python environment (CPU torch unless laya_device is "cuda"; Apple's default on macOS)
    data/laya/models   the trained heads, downloaded by the service the first time
    data/laya/hf       the 0.8B reader Laya downloads (unless HF_HOME is already set)
    data/laya/token    the shared secret the service checks on every request

start() does all of that on a background thread, so the server never waits for it; until the service says it is
ready, endpoint() is None and the callers (personality/feeling.py, router_shadow.py) use their word rules.

LAYA_ROUTER_URL (with LAYA_ROUTER_TOKEN) instead points at a Laya service on another computer, e.g. a GPU PC;
then nothing is set up here.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

import httpx

from server.config import DATA_DIR, settings

logger = logging.getLogger("luna.laya")

ROOT = DATA_DIR / "laya"
ENV = ROOT / "env"
MODELS = ROOT / "models"
TOKEN_FILE = ROOT / "token"
LOG = ROOT / "service.log"
STAMP = ENV / ".luna-stamp.json"
SERVICE_DIR = Path(__file__).resolve().parents[1] / "laya_service"
SERVE = SERVICE_DIR / "serve.py"
REQUIREMENTS = SERVICE_DIR / "requirements.txt"

TORCH = "torch==2.11.0"
TORCH_INDEX = "https://download.pytorch.org/whl/{}"
MIN_MEMORY_GB = 6                # the reader needs about 2 GB; below this it would crowd out everything else
INSTALL_TIMEOUT_S = 1800
LOAD_TIMEOUT_S = 2700            # the first start downloads about 1.8 GB of weights
RESTARTS = (30, 120, 600)        # seconds to wait before each restart after a crash; then it stays down
LOG_MAX_BYTES = 5_000_000


class LayaError(Exception):
    """kind: no_python, install_failed, start_failed, load_failed."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


# ── Where Luna asks ─────────────────────────────────────────────────────────

def remote() -> Optional[tuple[str, str]]:
    url = os.environ.get("LAYA_ROUTER_URL", "").strip().rstrip("/")
    return (url, os.environ.get("LAYA_ROUTER_TOKEN", "")) if url else None


def endpoint() -> Optional[tuple[str, str]]:
    """(base URL, token) of a Laya service that is ready, or None."""
    far = remote()
    if far:
        return far
    return (_service.url, _service.token) if _service.ready else None


def status() -> dict[str, Any]:
    """For the status page: where Laya runs and how far along it is."""
    far = remote()
    if far:
        return {"state": "remote", "where": far[0], "detail": "a Laya service on another computer"}
    if not settings.laya_enabled:
        return {"state": "off", "where": "", "detail": "turned off in Settings"}
    return {"state": _service.state, "where": _service.url if _service.ready else "", "detail": _service.detail,
            "device": _service.device}


# ── Setup ───────────────────────────────────────────────────────────────────

def env_python() -> Path:
    return ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def torch_args(system: str, device: str) -> list[str]:
    """pip arguments for torch: Apple's default build on macOS, else the CPU (or CUDA) build from PyTorch's index.
    The CPU build is ~200 MB against ~2.5 GB for CUDA, and the 0.8B reader runs fine on a CPU."""
    if system == "Darwin":
        return ["install", TORCH]
    return ["install", TORCH, "--index-url", TORCH_INDEX.format("cu128" if device == "cuda" else "cpu")]


def wanted_stamp(device: str) -> dict[str, str]:
    digest = hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()[:16]
    return {"requirements": digest, "torch": TORCH, "build": "cuda" if device == "cuda" else "default"}


def _run(args: list[str], what: str) -> None:
    logger.info("Laya setup: %s", what)
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=INSTALL_TIMEOUT_S, **_quiet())
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise LayaError("install_failed", f"{what} failed: {exc}") from exc
    if done.returncode != 0:
        tail = " ".join((done.stderr or done.stdout or "").strip().splitlines()[-3:])
        raise LayaError("install_failed", f"{what} failed: {tail[-400:]}")


def ensure_env(on_step=lambda detail: None) -> Path:
    """Laya's own Python environment, built the first time and again when its requirements change."""
    python = env_python()
    want = wanted_stamp(settings.laya_device)
    try:
        if python.is_file() and json.loads(STAMP.read_text(encoding="utf-8")) == want:
            return python
    except (OSError, ValueError):
        pass
    base = settings.laya_python or sys.executable
    if not base or not Path(base).exists():
        raise LayaError("no_python", "Laya needs Python 3.11 or newer to set up its environment. "
                                     "Set LAYA_PYTHON to a python executable.")
    ROOT.mkdir(parents=True, exist_ok=True)
    if not python.is_file():
        on_step("creating its Python environment")
        _run([base, "-m", "venv", str(ENV)], "Creating Laya's Python environment")
    on_step("installing torch (one time, about 200 MB)")
    _run([str(python), "-m", "pip", "install", "--upgrade", "pip"], "Updating pip")
    _run([str(python), "-m", "pip", *torch_args(platform.system(), settings.laya_device)], "Installing torch")
    on_step("installing Laya")
    _run([str(python), "-m", "pip", "install", "-r", str(REQUIREMENTS)], "Installing Laya")
    STAMP.write_text(json.dumps(want), encoding="utf-8")
    return python


def enough_memory() -> bool:
    try:
        import psutil

        return psutil.virtual_memory().total / 2**30 >= MIN_MEMORY_GB
    except Exception:       # noqa: BLE001 — can't tell: try anyway
        return True


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def token() -> str:
    ROOT.mkdir(parents=True, exist_ok=True)
    if not TOKEN_FILE.is_file():
        TOKEN_FILE.write_text(secrets.token_urlsafe(32), encoding="utf-8")
    return TOKEN_FILE.read_text(encoding="utf-8").strip()


def service_args(python: Path, port: int) -> list[str]:
    return [str(python), "-I", str(SERVE), "--host", "127.0.0.1", "--port", str(port),
            "--device", settings.laya_device if settings.laya_device in ("cpu", "cuda") else "auto",
            "--models", str(MODELS), "--repo", settings.laya_models_repo,
            "--revision", settings.laya_models_revision, "--token-file", str(TOKEN_FILE)]


def service_env() -> dict[str, str]:
    env = dict(os.environ)
    env.setdefault("HF_HOME", str(ROOT / "hf"))
    env.update(HF_HUB_DISABLE_TELEMETRY="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",
               # torch's Intel Fortran runtime ends the process on a console close event (seen on Windows).
               FOR_DISABLE_CONSOLE_CTRL_HANDLER="1")
    for key in ("LAYA_ROUTER_TOKEN", "LUNA_API_TOKEN", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        env.pop(key, None)                  # it needs none of Luna's secrets
    return env


def _quiet() -> dict[str, Any]:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


# ── The service ─────────────────────────────────────────────────────────────

class _Service:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stopping = threading.Event()
        self.proc: Optional[subprocess.Popen] = None
        self.state = "off"           # off | installing | starting | ready | failed
        self.detail = ""
        self.device = ""
        self.url = ""
        self.token = ""

    @property
    def ready(self) -> bool:
        return self.state == "ready" and self.proc is not None and self.proc.poll() is None

    def _set(self, state: str, detail: str) -> None:
        self.state, self.detail = state, detail
        logger.info("Laya: %s — %s", state, detail)

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stopping.clear()
            self._thread = threading.Thread(target=self._run, name="laya", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stopping.set()
        proc, self.proc = self.proc, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        if self.state != "failed":
            self._set("off", "stopped")

    def _run(self) -> None:
        for attempt, wait in enumerate((0, *RESTARTS)):
            if self._stopping.wait(wait):
                return
            try:
                self._once()
            except LayaError as e:
                self._set("failed", e.message)
                if e.kind in ("no_python", "install_failed"):
                    return                  # trying again won't help until something changes
            if self._stopping.is_set():
                return
            logger.warning("Laya stopped (attempt %d); %s", attempt + 1, self.detail)
        self._set("failed", f"stopped {len(RESTARTS) + 1} times; see {LOG}")

    def _once(self) -> None:
        self._set("installing", "checking its Python environment")
        python = ensure_env(lambda d: self._set("installing", d))
        port, self.token = free_port(), token()
        self.url = f"http://127.0.0.1:{port}"
        if LOG.exists() and LOG.stat().st_size > LOG_MAX_BYTES:
            LOG.replace(LOG.with_suffix(".old.log"))
        self._set("starting", "starting the service")
        with LOG.open("a", encoding="utf-8") as log:
            log.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} starting on port {port}\n")
            log.flush()
            try:
                self.proc = subprocess.Popen(service_args(python, port), stdout=log, stderr=subprocess.STDOUT,
                                             stdin=subprocess.DEVNULL, env=service_env(), cwd=str(ROOT), **_quiet())
            except OSError as exc:
                raise LayaError("start_failed", f"Couldn't start Laya: {exc}") from exc
        self._wait_ready()
        proc = self.proc
        if proc is None or self._stopping.is_set():
            return
        proc.wait()                         # until it exits; stop() makes that happen on purpose
        if not self._stopping.is_set():
            self._set("failed", f"the service exited (code {proc.returncode})")

    def _kill(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

    def _wait_ready(self) -> None:
        began = time.monotonic()
        while time.monotonic() - began < LOAD_TIMEOUT_S:
            if self._stopping.wait(2):
                return
            if self.proc is None or self.proc.poll() is not None:
                raise LayaError("start_failed", f"Laya exited while starting; see {LOG}")
            try:
                health = httpx.get(f"{self.url}/health", timeout=3).json()
            except (httpx.HTTPError, ValueError):
                continue
            if health.get("state") == "ready":
                self.device = str(health.get("device") or "")
                self._set("ready", health.get("detail") or "ready")
                return
            if health.get("state") == "failed":
                self._kill()
                raise LayaError("load_failed", f"Laya couldn't load: {health.get('detail')}")
            self._set("starting", health.get("detail") or "loading")
        self._kill()
        raise LayaError("load_failed", f"Laya wasn't ready after {LOAD_TIMEOUT_S // 60} minutes; see {LOG}")


_service = _Service()


def start() -> None:
    """Set up and run Laya in the background, when it's wanted here."""
    if remote() or not settings.laya_enabled:
        return
    if not enough_memory():
        _service._set("off", f"this computer has less than {MIN_MEMORY_GB} GB of memory")
        return
    _service.start()


def stop() -> None:
    _service.stop()
