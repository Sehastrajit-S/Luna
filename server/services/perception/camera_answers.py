"""Questions asked on the camera page, answered quickly.

Every question there comes with a photo. Describing the photo in full first, then giving that description to the chat
model, meant two models taking turns on one GPU: minutes for "what am I holding". Now the words decide:

- about what's in view ("what am I holding", "read this")  → the vision model answers from the photo, in one step
- do something with what's in view ("add this to my list")  → a short description of that thing, then the usual agent
- anything else ("what's the weather")                      → the photo is left out
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import re
import time

import httpx

from server.config import settings
from server.services.chat_pipeline.app_context import own_words
from server.services.llm import targets as llm_targets

logger = logging.getLogger(__name__)

CAMERA_MARK = "\n\n[Background from the live camera"
FRAME_PREFIX = "vision-"          # what the camera page names its photos
SIDE = 896                        # enough for things and people
SIDE_READING = 1280               # small print
NUM_CTX = 4096                    # the same in every camera call: another size makes Ollama load the model again
KEEP_ALIVE = "10m"
TIMEOUT = httpx.Timeout(60.0, connect=5.0)
FOLLOW_UP_S = 120.0               # "and what colour is it?" still means what the camera saw

_answered: dict[int, float] = {}  # conversation → when the camera last answered

# "this week", "that song", "my emails": pointing words and "see" that have nothing to do with the picture.
_ELSEWHERE = re.compile(
    r"\b(?:this|that|these|those)\s+(?:week(?:end)?|month|year|morning|afternoon|evening|night|time|song|track|album|playlist|"
    r"reminder|task|event|meeting|e-?mail|message|news|story|article|chat|conversation|way|much|case)s?\b", re.I)
_OTHER_SUBJECT = re.compile(
    r"\b(?:e-?mails?|inbox|calendar|devices?|messages?|weather|forecast|news|headlines|schedule|tasks?|reminders?|timers?|alarms?)\b", re.I)
_LOOK = re.compile(
    r"\b(?:(?:can|do|could|did)\s+(?:you|u)\s+see|what\s+(?:do|can)\s+(?:you|u)\s+see|look(?:ing)?\s+at|looks?\s+like|(?:do|does)\s+\w+(?:\s+\w+)?\s+look|"
    r"holding|wearing|in\s+(?:front\s+of\s+(?:me|you)|my\s+hands?|view|the\s+(?:frame|picture|photo|background))|behind\s+me|"
    r"what\s+colou?r|describe\s+(?:this|that|the|what|me|my)|identify|recogni[sz]e|read\s+(?:this|that|it|the\s+(?:label|sign|text|screen|page|box))|"
    r"what\s+does\s+(?:this|that|it|the\s+\w+)\s+say|fingers?\s+am\s+i|on\s+my\s+(?:face|shirt|desk|table|head|wall))\b", re.I)
_POINTS = re.compile(r"\b(?:this|that|these|those)\b", re.I)
_QUESTION = re.compile(r"^\W*(?:(?:ok|okay|so|and|hey|luna|please|now)\W+)*(?:what|who|which|whose|how|where|is|are|does|do|can|could|will|would|should|why|"
                       r"tell\s+me|translate|explain|describe)\b", re.I)
_MEANS_LAST_REPLY = re.compile(r"\bwhat\s+(?:does\s+(?:this|that)\s+mean|about\s+(?:this|that))\b|\b(?:said|told\s+me)\b", re.I)
_DO = re.compile(r"\b(?:add|buy|order|search|find|look\s+up|google|save|send|text|email|remind|create|make\s+(?:a|me)|put|note|remember|log|track|"
                 r"compare|price|prices|cost|costs|cheap(?:er|est)?|store|stores|open|play|scan)\b", re.I)
_FOLLOW_UP = re.compile(r"^\W*(?:and|what\s+about|how\s+about|what\s+else|anything\s+else|which\s+one|is\s+it|are\s+they|what\s+is\s+it|"
                        r"what'?s\s+it|does\s+it|the\s+other|are\s+you\s+sure|look\s+again)\b", re.I)
_READING = re.compile(r"\b(?:read|says?|written|text|label|sign|page|title|numbers?|expir\w+|ingredients|translate|screen)\b", re.I)


def is_camera_turn(message: str) -> bool:
    return CAMERA_MARK in (message or "")


def kind(message: str, conversation_id: int | None = None) -> str:
    """"answer", "act" or "none" (see the top of this file) for a message from the camera page."""
    words = _ELSEWHERE.sub(" ", own_words(message or ""))
    if _OTHER_SUBJECT.search(words):
        return "none"
    looks, points = bool(_LOOK.search(words)), bool(_POINTS.search(words))
    recent = time.monotonic() - _answered.get(conversation_id or 0, -1e9) < FOLLOW_UP_S
    if points and not recent and _MEANS_LAST_REPLY.search(words):
        return "none"
    if (looks or points) and _DO.search(words):
        return "act"
    if looks or (points and _QUESTION.search(words)):
        return "answer"
    return "answer" if recent and _FOLLOW_UP.search(words) and not _DO.search(words) else "none"


def uses_vision(message: str, attachment_ids: list[str] | None, conversation_id: int | None = None) -> bool:
    """Will this turn ask the vision model (so it should stay loaded)?"""
    return bool(attachment_ids) and is_camera_turn(message) and kind(message, conversation_id) != "none"


def _jpeg(data: bytes, side: int) -> bytes:
    from PIL import Image, ImageOps

    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    img.thumbnail((side, side))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=88)
    return out.getvalue()


async def _ask(photo: bytes, prompt: str, tokens: int, side: int) -> str:
    from server.services.files.service import pick_vision_model

    model = await pick_vision_model()
    if model is None:
        raise RuntimeError(f"no vision model is installed (ollama pull {settings.vision_model})")
    image = base64.b64encode(await asyncio.to_thread(_jpeg, photo, side)).decode("ascii")
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.post(f"{llm_targets.ollama_base_url()}/api/generate", json={
            "model": model, "prompt": prompt, "images": [image], "stream": False, "keep_alive": KEEP_ALIVE,
            "options": {"temperature": 0.1, "num_predict": tokens, "num_ctx": NUM_CTX}})
        r.raise_for_status()
        return " ".join(r.json().get("response", "").split())


def _people(message: str) -> str:
    m = re.search(r"\(People recognized by face in view: ([^)]*(?:\([^)]*\)[^)]*)*)\.\)", message)
    return f"People in the photo, recognized by face: {m[1]}. " if m else ""


def _before(ctx) -> str:
    """The last exchange, for "and what colour is it?"."""
    from server.models.database import Message

    rows = (ctx.db.query(Message).filter(Message.conversation_id == ctx.conv.id, Message.id < ctx.user_msg_obj.id)
            .order_by(Message.id.desc()).limit(2).all())
    said = [f"{'Luna' if m.role == 'assistant' else 'User'}: {own_words(m.content or '')[:300]}" for m in reversed(rows)]
    return "Just before this:\n" + "\n".join(said) + "\n\n" if said else ""


async def handle(ctx) -> bool:
    """Runs right after the message is saved. True when the question has been answered here."""
    if not ctx.attachment_ids or not is_camera_turn(ctx.user_message):
        return False
    what = kind(ctx.user_message, ctx.conv.id)
    if what == "none":
        ctx.attachment_ids = []           # the photo has nothing to do with it: shortcuts and the agent work as usual
        return False
    from server.services.perception.scan_tasks import image_bytes, reads_photo_itself

    words = own_words(ctx.user_message)
    if reads_photo_itself(words):
        return False                      # "scan this and fill the form" has its own way
    photo = image_bytes(ctx.db, ctx.attachment_ids)
    if not photo:
        return False
    side = SIDE_READING if _READING.search(words) else SIDE
    started = time.monotonic()
    if what == "act":
        try:
            seen = await _ask(photo, f"{_people(ctx.user_message)}The user is showing this to the camera and says: \"{words}\". Name exactly what they "
                              "mean (brand, product name, any text on it) and describe it in one or two sentences. Don't answer the request.", 120, side)
        except (httpx.HTTPError, ValueError, OSError, RuntimeError) as e:
            seen = ""
            logger.warning("Camera description failed: %s: %s", type(e).__name__, e)
        await asyncio.to_thread(_attach, ctx.attachment_ids[0], seen or "The photo couldn't be read this time: ask the user what it is.")
        return False
    prompt = (f"You are Luna, the user's assistant, looking through their live camera. {_people(ctx.user_message)}"
              f"{_before(ctx) if time.monotonic() - _answered.get(ctx.conv.id, -1e9) < FOLLOW_UP_S else ''}"
              f"The user, usually the person in the picture, asks: \"{words}\"\n"
              "Answer them directly in one short spoken sentence, two at most, as \"you\". Say only what you can really see; if you "
              "can't tell, say so. No lists, no markdown, no offers.")
    try:
        reply = await _ask(photo, prompt, 160, side)
    except (httpx.HTTPError, ValueError, OSError, RuntimeError) as e:
        logger.warning("Camera question failed: %s: %s", type(e).__name__, e)
        reply = ""
    ctx.tool_succeeded = bool(reply)
    if reply:
        _answered[ctx.conv.id] = time.monotonic()
        for old in sorted(_answered, key=_answered.get)[:-200]:
            _answered.pop(old, None)
    ctx.small_talk = True                 # nothing to learn from what was in view: no second model call afterwards
    ctx.dispatched = True
    ctx.direct_command_type = "camera"
    ctx.full_response = reply or "I couldn't look just now, the vision model isn't answering. Ask me again in a moment."
    ctx.full_response_parts = [ctx.full_response]
    logger.info("Camera question answered in %.1f s", time.monotonic() - started)
    return True


def _attach(attachment_id: str, text: str) -> None:
    """Put a description with the photo, where the agent reads its documents."""
    from server.services.files.extract import Section
    from server.services.files.service import folder_for, load_extracted

    doc = load_extracted(attachment_id)
    if doc is None:
        return
    doc.sections.insert(0, Section("What the user is showing", text))
    (folder_for(attachment_id) / "extracted.json").write_text(json.dumps(doc.to_json(), ensure_ascii=False), encoding="utf-8")
