"""Training-data recording for Visual intelligence.

While a session runs, the camera page sends a snapshot every ~10 s: a full-quality frame plus everything it
tracked since the last one (body keypoints, hands, head direction, tracked objects, faces, posture). The
server stores it and enriches it in the background:

  - description: the vision model describes the frame as structured data: each object with attributes
    (color, material, state), relations between objects, what the person is doing, a summary, and a few
    question/answer pairs about the frame (training data for a small room-specific vision model);
  - depth: Depth Anything V2 Small (ONNX, server CPU, ~2 s) → a 16-bit relative depth map, plus each
    tracked object's median depth;
  - context: presence, posture, Spotify, Luna's current activities, room events since the last snapshot.

Layout: data/datasets/<session>/
    session.json                 when, how long, counts
    frames/000001.jpg            the frame
    depth/000001.png             16-bit depth (larger = nearer; relative, not metres)
    audio/000001.webm            the sound since the last snapshot (when sound recording is on; never during calls)
    records/000001.json          everything else about that moment (updated as enrichments finish)

One description runs at a time; if the vision model is still busy with the last one, a snapshot is stored
without a description (marked "skipped_busy") rather than queueing up work that would never catch up.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from server.config import DATA_DIR, settings
from server.services.llm import targets as llm_targets

logger = logging.getLogger("luna.dataset")

ROOT = DATA_DIR / "datasets"
DEPTH_MODEL = DATA_DIR / "models" / "depth" / "depth_anything_v2_small.onnx"
MAX_MINUTES = 240
MAX_META_BYTES = 2 * 1024 * 1024
DEPTH_SIZE = (644, 364)          # width, height: multiples of 14 (the model's patch), 16:9
_MEAN, _STD = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)

DESCRIBE_PROMPT = (
    "Describe this photo of a room as JSON only, with these keys:\n"
    '"summary": one sentence about the scene;\n'
    '"activity": what the person in it is doing, or "" if nobody is there;\n'
    '"objects": up to 15 distinct objects (list each object once; group a pile of similar things as one item), '
    'each {"name": plain everyday name, "bbox_2d": [x1, y1, x2, y2] in pixels of this '
    'image, "color": "...", "material": "...", "state": e.g. open, closed, on, off, empty, full, folded, '
    'plugged in, or ""};\n'
    '"relations": up to 10 items, each {"subject": name, "relation": on / in / under / next to / behind / '
    'in front of / held by / leaning on, "object": name};\n'
    '"qa": 4 items, each {"q": a short question someone might ask about this room, "a": its short answer '
    "from this photo}.\n"
    "Only include what is clearly visible."
)

ACTIONS_PROMPT = (
    "These {n} images are frames from a {seconds}-second video of a room, in order from first to last. "
    "Describe what the person does across the clip as JSON only, with these keys:\n"
    '"actions": up to 6 short steps in order, each a few words, e.g. "picks up the mug", "sits on the red chair", '
    '"starts typing";\n'
    '"summary": one sentence of what happened in the clip;\n'
    '"objects_used": names of the things they touched or used.\n'
    'If nobody is there or nobody moves, "actions" is [] and the summary says so. Only what is clearly visible.'
)
CLIP_FRAMES = 6
MAX_CLIP_BYTES = 15 * 1024 * 1024

_lock = threading.Lock()
_session: dict | None = None
_describing = False
_depth_session = None
_resumed = False


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ── Sessions ─────────────────────────────────────────────────────────────────

def start(minutes: int = 60) -> dict:
    global _session
    minutes = max(1, min(int(minutes), MAX_MINUTES))
    now = _now()
    sid = now.astimezone().strftime("%Y%m%d-%H%M%S")
    folder = ROOT / sid
    for sub in ("frames", "depth", "records", "audio"):
        (folder / sub).mkdir(parents=True, exist_ok=True)
    with _lock:
        _session = {"id": sid, "started": now.isoformat(), "ends": (now + timedelta(minutes=minutes)).isoformat(),
                    "minutes": minutes, "snapshots": 0, "described": 0, "skipped_busy": 0, "depth": 0,
                    "errors": 0, "folder": str(folder)}
        _write_session()
    return status()


def stop() -> dict:
    global _session
    with _lock:
        if _session:
            _session["stopped"] = _now().isoformat()
            _write_session()
        _session = None
    return status()


def _write_session() -> None:
    if _session:
        Path(_session["folder"], "session.json").write_text(json.dumps(_session, indent=1), encoding="utf-8")


def _resume() -> None:
    """After a server restart: carry on with a session that hasn't been stopped and isn't over yet."""
    global _session, _resumed
    _resumed = True
    now = _now()
    for path in sorted(ROOT.glob("*/session.json"), reverse=True):
        try:
            s = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not s.get("stopped") and not s.get("finished") and datetime.fromisoformat(s["ends"]) > now:
            s["folder"] = str(path.parent)
            s["resumed"] = now.isoformat()
            _session = s
        return                                     # only the newest session can still be running


def active() -> dict | None:
    """The running session, or None (a session ends by itself when its time is up)."""
    global _session
    with _lock:
        if _session is None and not _resumed:
            _resume()
        if _session and _now() >= datetime.fromisoformat(_session["ends"]):
            _session["finished"] = _session["ends"]
            _write_session()
            _session = None
        return dict(_session) if _session else None


def status() -> dict:
    s = active()
    if not s:
        return {"active": False, "every_seconds": 10}
    left = (datetime.fromisoformat(s["ends"]) - _now()).total_seconds()
    return {"active": True, "every_seconds": 10, "minutes_left": round(left / 60, 1),
            **{k: s.get(k, 0) for k in ("id", "started", "ends", "snapshots", "described", "skipped_busy", "depth",
                                         "audio", "transcribed", "errors")}}


def _bump(key: str, n: int = 1) -> None:
    with _lock:
        if _session:
            _session[key] = _session.get(key, 0) + n
            _write_session()


# ── The PC's own activity (reported by scripts/pc_activity_reporter.py on the PC) ──

PC_FRESH = timedelta(seconds=30)
_pc: dict | None = None


def report_pc(state: dict) -> None:
    """Latest foreground app / window title / idle time from the PC (Luna's server can't see the PC's windows)."""
    global _pc
    _pc = {"app": str(state.get("app", ""))[:80], "title": str(state.get("title", ""))[:300],
           "idle_seconds": int(state.get("idle_seconds") or 0), "call": bool(state.get("call")),
           "call_reason": str(state.get("call_reason", ""))[:200],
           "mic_apps": [str(a)[:60] for a in (state.get("mic_apps") or [])][:10],
           "remote": str(state.get("remote") or "")[:60], "at": _now().isoformat()}
    media = state.get("media")
    if isinstance(media, list):
        _pc["media"] = [{"app": str(m.get("app") or "")[:120], "status": str(m.get("status") or "")[:20],
                         "title": str(m.get("title") or "")[:200], "artist": str(m.get("artist") or "")[:120]}
                        for m in media[:10] if isinstance(m, dict)]
    devices = state.get("devices")
    if isinstance(devices, list):
        _pc["devices"] = [{"name": str(d.get("name") or "")[:80], "os": str(d.get("os") or "")[:20],
                           "online": bool(d.get("online")), "self": bool(d.get("self"))}
                          for d in devices[:50] if isinstance(d, dict) and d.get("name")]


def pc_state() -> dict | None:
    """The PC report, if it's recent (otherwise the reporter isn't running)."""
    if _pc and _now() - datetime.fromisoformat(_pc["at"]) < PC_FRESH:
        return dict(_pc)
    return None


# ── One snapshot ─────────────────────────────────────────────────────────────

def _record_path(folder: Path, n: int) -> Path:
    return folder / "records" / f"{n:06d}.json"


def _update_record(folder: Path, index: int, **fields) -> None:
    path = _record_path(folder, index)
    with _lock:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        data.update(fields)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(path)


def save(frame: bytes, meta: dict, context: dict, audio: bytes | None = None, clip: bytes | None = None) -> dict | None:
    """Store a snapshot (frame + what the page tracked + server context, maybe its sound). Returns {"n", "folder"}."""
    s = active()
    if not s:
        return None
    folder = Path(s["folder"])
    with _lock:
        _session["snapshots"] += 1
        n = _session["snapshots"]
        _write_session()
    (folder / "frames" / f"{n:06d}.jpg").write_bytes(frame)
    sound = None
    if audio:
        (folder / "audio").mkdir(exist_ok=True)
        (folder / "audio" / f"{n:06d}.webm").write_bytes(audio)
        sound = {"file": f"audio/{n:06d}.webm", "bytes": len(audio), "level": meta.get("audio_level"), "transcript": None}
    video = None
    if clip:
        (folder / "clips").mkdir(exist_ok=True)
        (folder / "clips" / f"{n:06d}.webm").write_bytes(clip)
        video = {"file": f"clips/{n:06d}.webm", "bytes": len(clip), "seconds": meta.get("clip_seconds")}
    _update_record(folder, n, n=n, at=_now().isoformat(), frame=f"frames/{n:06d}.jpg", page=meta, context=context,
                   description=None, depth=None, audio=sound, clip=video)
    if audio:
        _bump("audio")
    return {"n": n, "folder": folder}


# ── Depth ────────────────────────────────────────────────────────────────────

def _depth_model():
    global _depth_session
    if _depth_session is None:
        import onnxruntime as ort

        _depth_session = ort.InferenceSession(str(DEPTH_MODEL), providers=["CPUExecutionProvider"])
    return _depth_session


def depth_map(frame: bytes):
    """Relative inverse depth (larger = nearer) at DEPTH_SIZE, as a float32 array."""
    import numpy as np
    from PIL import Image, ImageOps

    img = ImageOps.exif_transpose(Image.open(io.BytesIO(frame))).convert("RGB").resize(DEPTH_SIZE, Image.Resampling.BICUBIC)
    x = (np.asarray(img, dtype=np.float32) / 255.0 - np.array(_MEAN, np.float32)) / np.array(_STD, np.float32)
    x = x.transpose(2, 0, 1)[None]
    model = _depth_model()
    return model.run(None, {model.get_inputs()[0].name: x})[0][0]


def _depth_job(folder: Path, n: int, frame: bytes, boxes: list[dict]) -> None:
    import numpy as np
    from PIL import Image

    try:
        d = depth_map(frame)
        lo, hi = float(d.min()), float(d.max())
        scaled = ((d - lo) / (hi - lo or 1) * 65535).astype(np.uint16)
        Image.fromarray(scaled).save(folder / "depth" / f"{n:06d}.png")
        h, w = d.shape
        per_object = []
        for o in boxes:
            b = o.get("box") or []
            if len(b) != 4:
                continue
            x1, y1 = max(0, int(b[0] * w)), max(0, int(b[1] * h))
            x2, y2 = min(w, max(x1 + 1, int(b[2] * w))), min(h, max(y1 + 1, int(b[3] * h)))
            patch = d[y1:y2, x1:x2]
            if patch.size:
                per_object.append({"label": o.get("label"), "id": o.get("id"),
                                   "nearness": round(float((np.median(patch) - lo) / (hi - lo or 1)), 4)})
        _update_record(folder, n, depth={"map": f"depth/{n:06d}.png", "size": [w, h], "raw_min": lo, "raw_max": hi,
                                         "meaning": "relative inverse depth, 0 = farthest, 1 = nearest in this frame",
                                         "objects": per_object})
        _bump("depth")
    except Exception as e:                       # depth is an extra: a failure is recorded, the snapshot stays
        logger.warning("Dataset depth failed: %s", e)
        _update_record(folder, n, depth={"error": str(e)[:200]})
        _bump("errors")


# ── Description ──────────────────────────────────────────────────────────────

def _json_object(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


_STRING_FIELD = r'"{}"\s*:\s*"((?:[^"\\]|\\.)*)"'


def _salvage(text: str) -> dict:
    """A reply cut off by the length limit: keep the summary, the activity and every complete item."""
    data: dict = {"objects": [], "relations": [], "qa": []}
    for key in ("summary", "activity"):
        m = re.search(_STRING_FIELD.format(key), text or "")
        if m:
            try:
                data[key] = json.loads(f'"{m.group(1)}"')
            except ValueError:
                data[key] = m.group(1)
    for chunk in re.findall(r"\{[^{}]*\}", text or ""):
        try:
            item = json.loads(chunk)
        except ValueError:
            continue
        if "name" in item:
            data["objects"].append(item)
        elif "subject" in item:
            data["relations"].append(item)
        elif "q" in item:
            data["qa"].append(item)
    return data


def parse_description(text: str, width: int, height: int) -> dict:
    """The model's JSON → a clean description with boxes normalized to 0..1 and canonical names added.
    A reply cut off mid-way is salvaged item by item."""
    from server.services.perception.object_names import canonical

    data = _json_object(text) or _salvage(text)
    out = {"summary": str(data.get("summary", "") or "")[:400], "activity": str(data.get("activity", "") or "")[:200],
           "objects": [], "relations": [], "qa": []}
    for o in data.get("objects") or []:
        if not isinstance(o, dict) or not str(o.get("name", "")).strip():
            continue
        item = {"name": str(o["name"]).strip()[:60], "canonical": canonical(str(o["name"]))}
        for key in ("color", "material", "state"):
            if str(o.get(key, "") or "").strip():
                item[key] = str(o[key]).strip()[:40]
        box = o.get("bbox_2d")
        if isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) for v in box):
            x1, y1, x2, y2 = box
            item["box"] = [round(max(0.0, min(1.0, v)), 4) for v in (x1 / width, y1 / height, x2 / width, y2 / height)]
        out["objects"].append(item)
    for r in data.get("relations") or []:
        if isinstance(r, dict) and all(str(r.get(k, "")).strip() for k in ("subject", "relation", "object")):
            out["relations"].append({k: str(r[k]).strip()[:60] for k in ("subject", "relation", "object")})
    for qa in data.get("qa") or []:
        if isinstance(qa, dict) and str(qa.get("q", "")).strip() and str(qa.get("a", "")).strip():
            out["qa"].append({"q": str(qa["q"]).strip()[:200], "a": str(qa["a"]).strip()[:200]})
    return out


def clip_frames(path: Path, count: int = CLIP_FRAMES, width: int = 512) -> list[bytes]:
    """`count` frames spread evenly across a clip, as JPEGs (WebM from the browser often has no frame count,
    so every frame is read and every few kept)."""
    import cv2

    cap = cv2.VideoCapture(str(path))
    kept = []
    i = 0
    try:
        while True:
            ok, img = cap.read()
            if not ok:
                break
            if i % 3 == 0:
                h, w = img.shape[:2]
                kept.append(cv2.resize(img, (width, max(1, round(h * width / w))), interpolation=cv2.INTER_AREA))
            i += 1
    finally:
        cap.release()
    if not kept:
        return []
    picks = [kept[round(k * (len(kept) - 1) / max(1, count - 1))] for k in range(min(count, len(kept)))]
    return [cv2.imencode(".jpg", p, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes() for p in picks]


async def _describe_actions(client: httpx.AsyncClient, model: str, folder: Path, n: int) -> dict | None:
    """What the person did across the clip, from frames sampled in order."""
    record = json.loads(_record_path(folder, n).read_text(encoding="utf-8"))
    clip = record.get("clip") or {}
    if not clip.get("file"):
        return None
    frames = await asyncio.to_thread(clip_frames, folder / clip["file"])
    if len(frames) < 2:
        return {"error": "the clip couldn't be read"}
    seconds = round(float(clip.get("seconds") or 10))
    r = await client.post(f"{llm_targets.ollama_base_url()}/api/generate", json={
        "model": model, "prompt": ACTIONS_PROMPT.format(n=len(frames), seconds=seconds),
        "images": [base64.b64encode(f).decode("ascii") for f in frames],
        "stream": False, "keep_alive": "5m", "options": {"temperature": 0.1, "num_predict": 500}})
    r.raise_for_status()
    data = _json_object(r.json().get("response", ""))
    actions = [str(a).strip()[:80] for a in (data.get("actions") or []) if str(a).strip()][:6]
    return {"actions": actions, "summary": str(data.get("summary") or "").strip()[:300],
            "objects_used": [str(o).strip()[:40] for o in (data.get("objects_used") or []) if str(o).strip()][:10],
            "frames": len(frames)}


async def _describe_job(folder: Path, n: int, frame: bytes) -> None:
    global _describing
    from server.services.files.service import pick_vision_model
    from server.services.perception.vision_detect import prepare_frame

    try:
        jpeg, width, height = await asyncio.to_thread(prepare_frame, frame)
        model = await pick_vision_model()
        if model is None:
            raise RuntimeError("no vision model installed")
        started = time.monotonic()
        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=5.0)) as client:
            r = await client.post(f"{llm_targets.ollama_base_url()}/api/generate", json={
                "model": model, "prompt": DESCRIBE_PROMPT, "images": [base64.b64encode(jpeg).decode("ascii")],
                "stream": False, "keep_alive": "5m", "options": {"temperature": 0.1, "num_predict": 2200}})
            r.raise_for_status()
            text = r.json().get("response", "")
            desc = parse_description(text, width, height)
            try:
                actions = await _describe_actions(client, model, folder, n)
            except Exception as e:              # the still's description is kept either way
                actions = {"error": str(e)[:200]}
            if actions:
                desc["video"] = actions
        desc.update(model=model, elapsed_ms=round((time.monotonic() - started) * 1000))
        if not desc["objects"] and not desc["summary"]:
            desc["raw"] = text[:4000]               # unparseable: keep what came back
        await asyncio.to_thread(_update_record, folder, n, description=desc)
        _bump("described")
    except Exception as e:
        logger.warning("Dataset description failed: %s", e)
        await asyncio.to_thread(_update_record, folder, n, description={"error": str(e)[:200]})
        _bump("errors")
    finally:
        _describing = False


def _audio_job(folder: Path, n: int) -> None:
    """Sound clips aren't transcribed while recording: speech-to-text runs on the server CPU, one clip at a time,
    and a dataset clip in progress made your own "Luna, …" wait ~8 s. They're transcribed in one go afterwards
    (transcribe_session)."""
    record = json.loads(_record_path(folder, n).read_text(encoding="utf-8"))
    sound = record.get("audio") or {}
    sound["transcript"] = {"pending": True}
    _update_record(folder, n, audio=sound)


def transcribe_session(session_id: str) -> dict:
    """Transcribe every pending sound clip of a finished (or running) session. Returns counts."""
    from server.services.voice.stt import stt

    folder = ROOT / session_id
    done = failed = 0
    for path in sorted(folder.glob("records/*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        sound = record.get("audio") or {}
        if not sound or (sound.get("transcript") or {}).get("text") is not None:
            continue
        try:
            t = stt.transcribe_file(str(folder / sound["file"]))
            sound["transcript"] = {"text": t.text, "duration_s": round(t.duration_s, 2), "model": t.model}
            done += 1
        except Exception as e:
            sound["transcript"] = {"error": str(e)[:200]}
            failed += 1
        _update_record(folder, record["n"], audio=sound)
    return {"transcribed": done, "failed": failed}


def enrich(saved: dict, frame: bytes, boxes: list[dict], audio: bool = False) -> None:
    """Start the background enrichments for a stored snapshot (call from the event loop)."""
    global _describing
    folder, n = saved["folder"], saved["n"]
    loop = asyncio.get_running_loop()
    loop.run_in_executor(None, _depth_job, folder, n, frame, boxes)
    if audio:
        loop.run_in_executor(None, _audio_job, folder, n)
    from server.services.llm.gpu_priority import chatting

    if _describing or chatting():           # a conversation has the GPU: don't make it wait or reload
        _update_record(folder, n, description={"skipped_busy": True})
        _bump("skipped_busy")
    else:
        _describing = True
        loop.create_task(_describe_job(folder, n, frame))
