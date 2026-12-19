"""Local text-to-speech (Kokoro-82M) and speech-to-text (faster-whisper) on this PC's GPU for Luna.

    POST /speak       {"text": "...", "voice": "af_heart", "speed": 1.0}  → audio/wav (24 kHz mono)
    POST /transcribe  multipart audio=<file>  → {"text", "duration_s", "elapsed_ms", "model", "device"}
    GET  /health      → {"ok": true, "device": "cuda", "voices": [...], "stt": {...}}

Speech-to-text runs on this PC's CPU (distil-small.en, ~1.3 s a sentence) so the GPU stays free for the chat and camera
models. LUNA_STT_DEVICE=cuda uses the GPU instead (distil-large-v3.5, ~1 GB; LUNA_STT_MODEL to change).

Runs next to Ollama: Luna's server sends the sentence, this returns the audio. The model (~330 MB) downloads
from Hugging Face (hexgrad/Kokoro-82M) on first start and is cached after that. Uses under 1 GB of VRAM.

    python scripts/tts_server.py --host 0.0.0.0 --port 8880
"""
from __future__ import annotations

import argparse
import io
import os
import sys
import threading
import time
import warnings

if sys.stdout is None or sys.stderr is None:       # pythonw (autostart): no console, and writing to one crashes
    _log = open(os.path.join(os.environ.get("LOCALAPPDATA", "."), "LunaTTS", "tts_server.log"), "a", buffering=1, encoding="utf-8")
    sys.stdout = sys.stdout or _log
    sys.stderr = sys.stderr or _log
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
warnings.filterwarnings("ignore")

import numpy as np
import soundfile as sf
import torch
import uvicorn
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

VOICES = ["af_heart", "af_bella", "af_nicole", "af_sky", "bf_emma", "bf_isabella", "am_michael", "am_fenrir", "bm_george"]
DEFAULT_VOICE = "af_heart"
RATE = 24000

app = FastAPI()
_pipelines: dict = {}
_lock = threading.Lock()          # one sentence at a time: the GPU is shared with Ollama
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


def pipeline(voice: str):
    from kokoro import KPipeline

    lang = voice[0]               # a = American English, b = British
    if lang not in _pipelines:
        _pipelines[lang] = KPipeline(lang_code=lang, repo_id="hexgrad/Kokoro-82M", device=DEVICE)
    return _pipelines[lang]


def synthesize(text: str, voice: str = DEFAULT_VOICE, speed: float = 1.0) -> bytes:
    voice = voice if voice in VOICES else DEFAULT_VOICE
    with _lock, torch.inference_mode():
        parts = [audio.cpu().numpy() if hasattr(audio, "cpu") else np.asarray(audio)
                 for _, _, audio in pipeline(voice)(text, voice=voice, speed=speed) if audio is not None]
    buf = io.BytesIO()
    sf.write(buf, np.concatenate(parts) if parts else np.zeros(1, dtype=np.float32), RATE, format="WAV", subtype="PCM_16")
    return buf.getvalue()


class SpeakIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=3000)
    voice: str = Field(DEFAULT_VOICE, max_length=30)
    speed: float = Field(1.0, ge=0.5, le=2.0)


@app.post("/speak")
def speak(body: SpeakIn):
    t0 = time.perf_counter()
    try:
        wav = synthesize(body.text, body.voice, body.speed)
    except Exception as e:          # noqa: BLE001 — report it; Luna falls back to another engine
        return JSONResponse({"error": f"synthesis failed: {e}"}, status_code=500)
    return Response(wav, media_type="audio/wav", headers={"X-Synth-Ms": str(round((time.perf_counter() - t0) * 1000))})


# ── Speech-to-text on this GPU (Luna's server has no NVIDIA GPU; its CPU model took ~6 s a sentence) ──────────
STT_MODEL = os.environ.get("LUNA_STT_MODEL", "distil-large-v3.5")
STT_CPU_MODEL = os.environ.get("LUNA_STT_CPU_MODEL", "distil-small.en")
STT_DEVICE = os.environ.get("LUNA_STT_DEVICE", "cpu")      # "cuda" needs ~1 GB of the GPU the chat and camera models share
STT_THREADS = 8
_stt = {"model": None, "name": "", "device": ""}
_stt_lock = threading.Lock()      # one transcription at a time (separate from speech, so neither waits on the other)


def _cuda12_dlls() -> None:
    """NVIDIA's pip CUDA 12 runtime (nvidia-cublas-cu12 / nvidia-cudnn-cu12) on the DLL path for CTranslate2."""
    try:
        import nvidia
    except ImportError:
        return
    from pathlib import Path
    for base in getattr(nvidia, "__path__", []):
        for bin_dir in Path(base).glob("*/bin"):
            try:
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"
            except OSError:
                pass


def stt_model():
    if _stt["model"] is None:
        from faster_whisper import WhisperModel
        if STT_DEVICE == "cpu":     # ~1.3 s for a sentence, and the GPU stays free
            _stt.update(model=WhisperModel(STT_CPU_MODEL, device="cpu", compute_type="int8", cpu_threads=STT_THREADS), name=STT_CPU_MODEL, device="cpu")
            return _stt["model"]
        try:
            _cuda12_dlls()
            m = WhisperModel(STT_MODEL, device="cuda", compute_type="int8_float16")
            list(m.transcribe(np.zeros(16000, dtype=np.float32), language="en", beam_size=1)[0])   # proves the GPU path
            _stt.update(model=m, name=STT_MODEL, device="cuda")
        except Exception as e:      # noqa: BLE001 — no CUDA libs / no VRAM: the small CPU model still works
            print(f"STT GPU unavailable ({e}); using {STT_CPU_MODEL} on CPU", flush=True)
            _stt.update(model=WhisperModel(STT_CPU_MODEL, device="cpu", compute_type="int8"), name=STT_CPU_MODEL, device="cpu")
    return _stt["model"]


def warm_stt() -> None:
    with _stt_lock:
        stt_model()


@app.post("/transcribe")
def transcribe(audio: UploadFile = File(...), language: str = Form("en"), hotwords: str = Form("Luna")):
    """Speech → text for Luna's server: the audio file (wav / webm / m4a …) → {"text", "duration_s", …}."""
    import tempfile
    t0 = time.perf_counter()
    data = audio.file.read(25 * 2**20 + 1)
    if not data or len(data) > 25 * 2**20:
        return JSONResponse({"error": "send one audio file up to 25 MB"}, status_code=400)
    suffix = os.path.splitext(audio.filename or "")[1] or ".webm"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        f.write(data)
        path = f.name
    try:
        with _stt_lock:
            segments, info = stt_model().transcribe(
                path, language=language or None, hotwords=hotwords or None, beam_size=5, vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 500}, condition_on_previous_text=False)
            text = " ".join(s.text.strip() for s in segments).strip()
    except Exception as e:          # noqa: BLE001 — Luna's server falls back to its own model
        return JSONResponse({"error": f"transcription failed: {e}"}, status_code=500)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    return {"text": text, "duration_s": float(getattr(info, "duration", 0.0) or 0.0),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000), "model": _stt["name"], "device": _stt["device"]}


@app.get("/health")
def health():
    return {"ok": True, "device": DEVICE, "voices": VOICES, "default": DEFAULT_VOICE,
            "stt": {"model": _stt["name"] or STT_MODEL, "device": _stt["device"] or "not loaded"}}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8880)
    args = ap.parse_args()
    synthesize("Ready.")             # load the model and warm the GPU before taking requests
    threading.Thread(target=warm_stt, daemon=True).start()     # so the first sentence heard is not the slow one
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
