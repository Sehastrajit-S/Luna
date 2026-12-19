"""Live object labels for the Visual Intelligence app.

One camera frame in, a few labelled boxes out, from the vision model
(qwen2.5vl grounding). Boxes come back normalized to 0..1 so the client can
draw them over the video at any size.

qwen2.5vl reports pixel coordinates of the image it actually saw. Ollama
rescales small images up to its minimum pixel budget, which would put the
boxes in a coordinate space the caller doesn't know. Frames are therefore
sent at about 0.9 MP with sides that are multiples of 28 (the model's patch
size), where no rescaling happens and the pixel coordinates are our own.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import math
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass

import httpx

from server.config import settings
from server.services.files.service import pick_vision_model
from server.services.llm import targets as llm_targets

logger = logging.getLogger("luna.vision")

PATCH = 28
TARGET_PIXELS = 940_000     # above Ollama's qwen2.5vl minimum, so frames are not rescaled
MAX_OBJECTS = 8
MAX_LABEL = 40
NUM_CTX = 4096              # the same in every camera call: another size makes Ollama load the model again
LEAD_S = 15.0               # a camera that stops sending frames gives up the lead after this long

DETECT_PROMPT = (
    f"Detect the main objects in this image (at most {MAX_OBJECTS}). Reply with only a JSON array, each item "
    '{"bbox_2d": [x1, y1, x2, y2], "label": "..."} using pixel coordinates of this image, for example '
    '{"bbox_2d": [120, 340, 260, 470], "label": "coffee mug"}. Label each object with its plain everyday name. '
    "If nothing stands out, reply []."
)


# Labels the model sometimes copies from the prompt instead of naming the object.
_PLACEHOLDERS = {"short name", "label", "object", "...", "name", "item"}


class VisionError(Exception):
    """A detection failure with a kind the router maps to an HTTP status."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind   # bad_image | not_configured | upstream


@dataclass
class Detection:
    label: str
    box: tuple[float, float, float, float]   # x1, y1, x2, y2 in 0..1


def prepare_frame(data: bytes) -> tuple[bytes, int, int]:
    """Decode a camera frame and resize it to ~0.9 MP, sides a multiple of 28. Returns (jpeg, w, h)."""
    from PIL import Image, ImageOps

    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img).convert("RGB")
    except Exception as e:
        raise VisionError("bad_image", f"The camera frame couldn't be read ({e}).") from e
    if img.width < 8 or img.height < 8:
        raise VisionError("bad_image", "The camera frame is too small.")
    scale = math.sqrt(TARGET_PIXELS / (img.width * img.height))
    width = max(PATCH, round(img.width * scale / PATCH) * PATCH)
    height = max(PATCH, round(img.height * scale / PATCH) * PATCH)
    img = img.resize((width, height), Image.Resampling.BILINEAR)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82)
    return out.getvalue(), width, height


def _json_array(text: str) -> list:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end <= start:
        return []
    try:
        value = json.loads(text[start:end + 1])
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def parse_detections(text: str, width: int, height: int) -> list[Detection]:
    """The model's JSON reply → normalized, clamped boxes. Malformed items are skipped."""
    found: list[Detection] = []
    for item in _json_array(text):
        if not isinstance(item, dict):
            continue
        box = item.get("bbox_2d", item.get("bbox"))
        label = str(item.get("label", "")).strip()[:MAX_LABEL]
        if not label or label.lower() in _PLACEHOLDERS or not isinstance(box, list) or len(box) != 4:
            continue
        try:
            x1, y1, x2, y2 = (float(v) for v in box)
        except (TypeError, ValueError):
            continue
        x1, x2 = sorted((x1, x2))
        y1, y2 = sorted((y1, y2))
        norm = (
            min(max(x1 / width, 0.0), 1.0), min(max(y1 / height, 0.0), 1.0),
            min(max(x2 / width, 0.0), 1.0), min(max(y2 / height, 0.0), 1.0),
        )
        if norm[2] - norm[0] < 0.01 or norm[3] - norm[1] < 0.01:
            continue
        found.append(Detection(label, tuple(round(v, 4) for v in norm)))
        if len(found) >= MAX_OBJECTS:
            break
    return found


def detect_prompt(known: list[str] | None = None) -> str:
    """The detection prompt; `known` = names of things already remembered in this view. The model is asked to
    reuse them, so the same thing keeps the same name from round to round ("mug", not "cup" then "mug")."""
    if not known:
        return DETECT_PROMPT
    names = ", ".join(n for n in known[:40] if n)
    return (DETECT_PROMPT + f" Things already known in this room: {names}. When an object is one of these, use "
            "exactly that name; name anything else in the same plain way.")


_looking = False
_lead = {"camera": "", "until": 0.0}


def leads(camera: str, claim: bool = False) -> bool:
    """With cameras open on several devices, one leads: the one last talked to (claim), else the first. Labels and
    the room's memory come from that one only: two rooms mixed together would make things "move" back and forth."""
    now = time.monotonic()
    if claim or camera == _lead["camera"] or now > _lead["until"]:
        _lead.update(camera=camera, until=now + LEAD_S)
        return True
    return False


def busy() -> bool:
    """One live look at a time for all open cameras, and none while someone is talking with the chat model."""
    from server.services.llm.gpu_priority import camera_may_run
    return _looking or not camera_may_run()


@contextmanager
def looking():
    global _looking
    _looking = True
    try:
        yield
    finally:
        _looking = False


async def detect(data: bytes, known: list[str] | None = None) -> dict:
    """Run one frame through the vision model. `known`: names to reuse (see detect_prompt)."""
    jpeg, width, height = await asyncio.to_thread(prepare_frame, data)
    model = await pick_vision_model()
    if model is None:
        raise VisionError("not_configured", f"No vision model is installed. Run `ollama pull {settings.vision_model}`.")
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=5.0)) as client:
            r = await client.post(
                f"{llm_targets.ollama_base_url()}/api/generate",
                json={
                    "model": model, "prompt": detect_prompt(known), "images": [base64.b64encode(jpeg).decode("ascii")],
                    "stream": False, "keep_alive": "2m",
                    "options": {"temperature": 0, "num_predict": 400, "num_ctx": NUM_CTX},
                },
            )
            r.raise_for_status()
            text = r.json().get("response", "")
    except httpx.HTTPStatusError as e:
        logger.warning("Vision detect: %s returned %s", model, e.response.status_code)
        raise VisionError("upstream", f"The vision model ({model}) returned an error ({e.response.status_code}).") from e
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("Vision detect: %s unreachable: %s", model, e)
        raise VisionError("upstream", f"The vision model ({model}) couldn't be reached.") from e
    objects = parse_detections(text, width, height)
    return {
        "model": model,
        "width": width,
        "height": height,
        "elapsed_ms": round((time.monotonic() - started) * 1000),
        "objects": [{"label": d.label, "box": list(d.box)} for d in objects],
    }


# ── Verification: is the remembered thing really there? ──

VERIFY_PAD = 0.35       # context around the remembered box (share of its size on each side)
VERIFY_MIN = 0.14       # a crop covers at least this share of the frame, so tiny boxes still show something
VERIFY_SIDE = 448


def crop_for_verify(data: bytes, box: list[float]) -> bytes:
    """The remembered spot, with some context around it, as a small JPEG."""
    from PIL import Image, ImageOps

    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    except Exception as e:
        raise VisionError("bad_image", f"The camera frame couldn't be read ({e}).") from e
    x1, y1, x2, y2 = box
    w = max(x2 - x1, VERIFY_MIN) * (1 + 2 * VERIFY_PAD)
    h = max(y2 - y1, VERIFY_MIN) * (1 + 2 * VERIFY_PAD)
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    left, top = max(0.0, cx - w / 2), max(0.0, cy - h / 2)
    right, bottom = min(1.0, cx + w / 2), min(1.0, cy + h / 2)
    crop = img.crop((round(left * img.width), round(top * img.height), round(right * img.width), round(bottom * img.height)))
    crop.thumbnail((VERIFY_SIDE, VERIFY_SIDE))
    out = io.BytesIO()
    crop.save(out, "JPEG", quality=85)
    return out.getvalue()


def parse_verdict(text: str) -> tuple[str, str]:
    """Model reply -> ("yes" | "no" | "unsure", what it says the thing actually is)."""
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    present = str(data.get("present", "")).strip().lower()
    if present not in ("yes", "no", "hidden", "unsure"):
        low = (text or "").strip().lower()
        present = "yes" if low.startswith("yes") else "no" if low.startswith("no") else "unsure"
    actually = " ".join(str(data.get("is_actually", "") or "").split())[:MAX_LABEL]
    if present != "no" or actually.lower() in _PLACEHOLDERS | {"nothing", "none", "n/a", "unknown", "empty"}:
        actually = ""
    return present, actually


async def verify(data: bytes, label: str, box: list[float]) -> dict:
    """Ask the vision model whether `label` is at its remembered spot in this frame."""
    jpeg = await asyncio.to_thread(crop_for_verify, data, box)
    model = await pick_vision_model()
    if model is None:
        raise VisionError("not_configured", f"No vision model is installed. Run `ollama pull {settings.vision_model}`.")
    prompt = (f"Is there a {label} in this photo? Look carefully; it may be partly hidden. "
              'If a person, hand, arm or anything else is in front of the middle of the photo, answer "hidden": '
              "it may be behind them. Only answer no if the middle is clearly visible and it isn't there. "
              'Reply with JSON only: {"present": "yes" or "no" or "hidden" or "unsure", '
              '"is_actually": "if no: the main object in the middle, 1-3 words; else empty"}')
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0)) as client:
            r = await client.post(
                f"{llm_targets.ollama_base_url()}/api/generate",
                json={"model": model, "prompt": prompt, "images": [base64.b64encode(jpeg).decode("ascii")],
                      "stream": False, "keep_alive": "2m", "options": {"temperature": 0, "num_predict": 60, "num_ctx": NUM_CTX}},
            )
            r.raise_for_status()
            text = r.json().get("response", "")
    except httpx.HTTPStatusError as e:
        raise VisionError("upstream", f"The vision model ({model}) returned an error ({e.response.status_code}).") from e
    except (httpx.HTTPError, ValueError) as e:
        raise VisionError("upstream", f"The vision model ({model}) couldn't be reached.") from e
    present, actually = parse_verdict(text)
    return {"label": label, "box": box, "verdict": present, "is_actually": actually,
            "elapsed_ms": round((time.monotonic() - started) * 1000)}
