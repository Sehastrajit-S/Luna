"""Laya service: Luna's fast router, feeling reader and moment model, on this machine's CPU or GPU.

Runs in its own Python environment (server/runtime/laya/supervisor.py sets it up and starts it) because Laya needs torch
and transformers, which Luna's own environment doesn't carry. It imports nothing from Luna.

  GET  /health            → {"ok", "state": loading|ready|failed, "detail", "models", "device"} (no token)
  POST /route   {"text"}  → the group a message wants (server/runtime/laya/router_shadow.py)
  POST /feeling {"text"}  → how its writer feels (server/services/personality/feeling.py)
  POST /decide  {"text"}  → what the user is doing and what Luna should do, from a moment's text
  POST /reload            → load the heads in --models again (after a retrain or a new download)

Every POST needs the X-Router-Token header (the token in --token-file). The trained heads come from the Hugging
Face repo given by --repo (router/, feeling/, moment/), downloaded into --models the first time. Laya fetches its
own reader (Qwen3.5-0.8B through vega-U, about 1.8 GB) on first use. The HTTP server answers /health while all of
that happens, so Luna can show progress.

    python serve.py --models DIR --token-file FILE [--repo OWNER/NAME] [--port 8890] [--device auto|cpu|cuda]
"""
from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MAX_TEXT = 2000
MAX_BODY = 64_000
PARTS = ("router", "feeling", "moment")
# Laya checks each head folder against its manifest.json and refuses extra files, so the questions the router and
# moment heads were fitted on live in one questions.json next to the folders: {"router": {...}, "moment": {...}}.
QUESTIONS = "questions.json"
NEEDED = {"router": ("calibration.json", "heads.npz", "manifest.json"),
          "feeling": ("layer.npz", "meta.json"),
          "moment": ("calibration.json", "heads.npz", "manifest.json")}
# "Hey Luna," at the start or ", Luna" at the end says nothing about how someone feels.
_NAME = re.compile(r"^\s*(?:(?:hey|hi|ok|okay)\s+)?luna\s*[,.!:]\s*|,\s*luna(?=[.!?]*\s*$)", re.I)


# ── Files ───────────────────────────────────────────────────────────────────

def have(models: Path, part: str) -> bool:
    if part != "feeling" and not (models / QUESTIONS).is_file():
        return False
    return all((models / part / f).is_file() for f in NEEDED[part])


def download(repo: str, revision: str, models: Path) -> None:
    """The trained heads from the Hub: JSON and .npz data files only, nothing that runs."""
    from huggingface_hub import snapshot_download

    models.mkdir(parents=True, exist_ok=True)
    snapshot_download(repo, revision=revision or None, local_dir=str(models),
                      allow_patterns=[QUESTIONS] + [f"{p}/*.json" for p in PARTS] + [f"{p}/*.npz" for p in PARTS])


def answer(a: dict) -> dict:
    probs = a.get("probabilities") or {}
    return {"choice": a.get("choice"), "p": round(max(probs.values(), default=0.0), 4),
            "abstain": bool(a.get("abstain")), "route": a.get("route")}


def read_text(raw: bytes) -> str:
    """The "text" of a JSON body, trimmed; ValueError when there is none."""
    body = json.loads(raw or b"{}")
    if not isinstance(body, dict):
        raise ValueError("send JSON {\"text\": ...}")
    text = str(body.get("text", ""))[:MAX_TEXT].strip()
    if not text:
        raise ValueError("empty text")
    return text


# ── The feeling layer: a small network on Laya's features ───────────────────

class FeelingLayer:
    def __init__(self, folder: Path):
        import numpy as np

        self.np = np
        self.meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        z = np.load(folder / "layer.npz", allow_pickle=False)
        self.mu, self.sd = z["mu"], z["sd"]
        self.nets = [[z[f"{i}.{k}"] for k in ("1.weight", "1.bias", "4.weight", "4.bias")]
                     for i in range(8) if f"{i}.1.weight" in z]
        if not self.nets:
            raise ValueError("layer.npz holds no networks")

    def read(self, agent, text: str) -> dict:
        """Call it under the lock that guards `agent`."""
        import torch

        np = self.np
        x = agent.vega.features(_NAME.sub("", text) or text, self.meta["question"]).astype(np.float32)
        x = (x - self.mu) / self.sd
        p = np.zeros(len(self.meta["labels"]))
        for w1, b1, w2, b2 in self.nets:
            h = w2 @ torch.nn.functional.gelu(torch.from_numpy((w1 @ x + b1).astype(np.float32))).numpy() + b2
            e = np.exp(h - h.max())
            p += e / e.sum() / len(self.nets)
        i = int(p.argmax())
        return {"feeling": self.meta["labels"][i], "p": round(float(p[i]), 4), "sure": bool(p[i] >= self.meta["sure"]),
                "probabilities": {k: round(float(v), 4) for k, v in zip(self.meta["labels"], p)}}


# ── One reader, one caller at a time ────────────────────────────────────────

class Turns:
    """Most urgent first: a message's feeling (a reply waits on it), then its route, then a moment decision."""
    FEELING, ROUTE, MOMENT = 0, 1, 2

    def __init__(self):
        self._free = threading.Condition()
        self._busy = False
        self._waiting = [0, 0, 0]

    @contextmanager
    def take(self, rank: int):
        with self._free:
            self._waiting[rank] += 1
            try:
                while self._busy or any(self._waiting[:rank]):
                    self._free.wait()
                self._busy = True
            finally:
                self._waiting[rank] -= 1
        try:
            yield
        finally:
            with self._free:
                self._busy = False
                self._free.notify_all()


class Brains:
    """One Laya reader for all three heads. Only the router/moment calibration differs per head: each is kept
    aside and swapped in, under the turn lock, before that head's questions are asked."""

    GPU_NEEDS_MB = 2500

    def __init__(self, models: Path, device: str):
        self.models, self.wanted = models, device
        self.turns = Turns()
        self.agent = None
        self.cal: dict = {}
        self.questions: dict = {}
        self.feeling = None
        self.names: dict = {}
        self.device = "cpu"

    def _pick_device(self) -> str:
        if self.wanted == "cpu":
            return "cpu"
        try:
            import torch

            if not torch.cuda.is_available():
                return "cpu"
            free, _ = torch.cuda.mem_get_info()
            if free / 2**20 >= self.GPU_NEEDS_MB:
                return "cuda"
            print(f"GPU has {free / 2**20:.0f} MB free (< {self.GPU_NEEDS_MB}); using the CPU", flush=True)
        except Exception as e:      # noqa: BLE001 — any GPU trouble means the CPU
            print(f"GPU check failed ({e}); using the CPU", flush=True)
        return "cpu"

    def load(self) -> dict:
        import laya

        device = self._pick_device()
        agent = laya.Agent(vegaml=True, device=device)
        cal, questions, names = {}, {}, {}
        asked = json.loads((self.models / QUESTIONS).read_text(encoding="utf-8")) \
            if (self.models / QUESTIONS).is_file() else {}
        for part in ("router", "moment"):
            if have(self.models, part) and part in asked:
                agent.load_calibration(str(self.models / part))     # adds this head; replaces only the calibration
                cal[part] = (agent.calibration, getattr(agent, "_novelty", None))
                questions[part] = asked[part]
                names[part] = part
        feeling = FeelingLayer(self.models / "feeling") if have(self.models, "feeling") else None
        if feeling:
            names["feeling"] = "feeling"
        with self.turns.take(Turns.FEELING):
            self.agent, self.cal, self.questions, self.feeling, self.device, self.names = \
                agent, cal, questions, feeling, device, names
        if "router" in cal:
            self.route("warm up")
        if feeling:
            self.feel("warm up")
        return {**names, "device": device}

    def _ask(self, part: str, rank: int, **kw) -> dict:
        with self.turns.take(rank):
            self.agent.calibration, self.agent._novelty = self.cal[part]
            return self.agent.predict(**kw)["answers"]

    def route(self, text: str) -> dict | None:
        if "router" not in self.cal:
            return None
        return answer(self._ask("router", Turns.ROUTE, state=text, questions=self.questions["router"])["group"])

    def feel(self, text: str) -> dict | None:
        if not self.feeling:
            return None
        with self.turns.take(Turns.FEELING):
            return self.feeling.read(self.agent, text)

    def decide(self, text: str) -> dict | None:
        if "moment" not in self.cal:
            return None
        out = {}
        for q, spec in self.questions["moment"].items():        # one at a time, so a message never waits long
            out.update(self._ask("moment", Turns.MOMENT, state=text, questions={q: spec}))
        return {q: answer(out[q]) for q in self.questions["moment"]}


class Status:
    def __init__(self):
        self.state, self.detail = "loading", "starting"

    def set(self, state: str, detail: str) -> None:
        self.state, self.detail = state, detail
        print(f"[{state}] {detail}", flush=True)


def prepare(brains: Brains, status: Status, repo: str, revision: str) -> None:
    """Download what's missing, then load. Runs on its own thread while /health answers."""
    try:
        missing = [p for p in PARTS if not have(brains.models, p)]
        if missing and repo:
            status.set("loading", f"downloading the trained heads from {repo}")
            download(repo, revision, brains.models)
        if not have(brains.models, "router") and not have(brains.models, "feeling"):
            raise FileNotFoundError(f"no trained heads in {brains.models}")
        status.set("loading", "loading the Laya reader (the first time downloads about 1.8 GB)")
        t = time.perf_counter()
        loaded = brains.load()
        status.set("ready", f"loaded {', '.join(brains.names)} on the {loaded['device']} "
                            f"in {time.perf_counter() - t:.0f} s")
    except Exception as e:          # noqa: BLE001 — reported on /health; Luna falls back to its word rules
        status.set("failed", f"{type(e).__name__}: {e}"[:400])


# ── Windows: don't get parked on the slow cores ─────────────────────────────

def full_speed() -> None:
    """Windows runs a program without a window on the efficiency cores, where a 0.5 s read takes 3-4 s."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    class PowerThrottling(ctypes.Structure):
        _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    state = PowerThrottling(1, 1, 0)            # version 1; control EXECUTION_SPEED; not throttled
    kernel.SetProcessInformation(kernel.GetCurrentProcess(), 4, ctypes.byref(state), ctypes.sizeof(state))


# ── HTTP ────────────────────────────────────────────────────────────────────

def make_handler(brains: Brains, status: Status, token: str, reload_lock: threading.Lock):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"ok": status.state == "ready", "state": status.state,
                                        "detail": status.detail, "models": brains.names, "device": brains.device})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if self.path not in ("/route", "/feeling", "/decide", "/reload"):
                return self._send(404, {"error": "not found"})
            if not secrets.compare_digest(self.headers.get("X-Router-Token", ""), token):
                return self._send(401, {"error": "bad token"})
            if self.path == "/reload":
                if not reload_lock.acquire(blocking=False):
                    return self._send(409, {"error": "already loading"})
                try:
                    return self._send(200, {"ok": True, "models": brains.load()})
                except Exception as e:      # noqa: BLE001
                    return self._send(500, {"error": f"{type(e).__name__}: {e}"[:300]})
                finally:
                    reload_lock.release()
            if status.state != "ready":
                return self._send(503, {"error": status.detail, "state": status.state})
            try:
                length = min(int(self.headers.get("Content-Length", 0)), MAX_BODY)
                text = read_text(self.rfile.read(length))
            except (ValueError, TypeError) as e:
                return self._send(400, {"error": str(e) or "send JSON {\"text\": ...}"})
            t = time.perf_counter()
            if self.path == "/feeling":
                got = brains.feel(text)
            elif self.path == "/decide":
                got = brains.decide(text)
            else:
                a = brains.route(text)
                got = a and {"group": a["choice"], "p": a["p"], "abstain": a["abstain"], "route": a["route"],
                             "model": brains.names.get("router")}
            if got is None:
                return self._send(503, {"error": f"no {self.path[1:]} model"})
            self._send(200, {**got, "ms": round((time.perf_counter() - t) * 1000, 1)})

        def log_message(self, fmt, *a):
            sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % a))

    return Handler


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8890)
    ap.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"])
    ap.add_argument("--models", required=True, help="folder holding router/, feeling/, moment/")
    ap.add_argument("--repo", default="", help="Hugging Face repo to download missing heads from")
    ap.add_argument("--revision", default="")
    ap.add_argument("--token-file", required=True)
    args = ap.parse_args(argv)

    full_speed()
    token_file = Path(args.token_file)
    if not token_file.exists():
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(secrets.token_urlsafe(32), encoding="utf-8")
    token = token_file.read_text(encoding="utf-8").strip()

    brains, status = Brains(Path(args.models), args.device), Status()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(brains, status, token, threading.Lock()))
    print(f"listening on {args.host}:{server.server_port}", flush=True)
    threading.Thread(target=prepare, args=(brains, status, args.repo, args.revision), daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
