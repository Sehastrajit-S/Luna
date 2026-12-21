"""How a message says its writer feels, read by Laya's feeling head (POST <laya>/feeling; server/runtime/laya/supervisor.py
runs it on this machine, or LAYA_ROUTER_URL points at another one). It reads the whole message, so "I'm not happy"
comes out right.

While Laya is still setting up, or is off, down or slow, the word rules in sentiment.py answer instead and the
reading says so.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import httpx

from server.runtime.laya import supervisor as laya
from server.services.personality.sentiment import assess_user_sentiment, feeling_words

logger = logging.getLogger(__name__)

FEELINGS = ("happy", "excited", "amused", "love", "curious", "sad", "afraid", "angry")
HEAVY = {"sad", "afraid", "angry", "low"}
LIGHT = {"happy", "excited", "amused", "love", "good"}
MAX_CHARS = 2000
TIMEOUT = httpx.Timeout(2.5, connect=0.8)      # a reply can wait on this: better the word rules than a long pause
REST_SECONDS = 60                              # when it's down, don't make each message wait for it again
SLOW_LIMIT = 3                                 # the PC's GPU is shared, so one slow answer is normal; this many in a row isn't
_resting_until = 0.0
_slow = 0


@dataclass
class Reading:
    """`feeling` is one of FEELINGS, "good"/"low" when only the word rules answered, or None (no feeling shown)."""
    feeling: str | None = None
    p: float = 0.0             # how likely the reader finds it, 0..1
    sure: bool = False
    sentiment: float = 0.0     # -1 heavy .. 1 light
    words: list[str] = field(default_factory=list)
    by: str = "words"          # model | words


def from_words(text: str) -> Reading:
    score = assess_user_sentiment(text)
    feeling = None if abs(score) < 0.2 else "good" if score > 0 else "low"
    return Reading(feeling, round(min(0.9, abs(score)), 2) if feeling else 0.0, False, score, feeling_words(text)[:8])


async def _ask(text: str) -> dict | None:
    global _resting_until, _slow
    where = laya.endpoint()
    if not where or time.monotonic() < _resting_until:
        return None
    url, token = where
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.post(f"{url}/feeling", json={"text": text},
                                  headers={"X-Router-Token": token})
        r.raise_for_status()
        got = r.json()
        _slow = 0
        return got
    except (httpx.HTTPError, ValueError) as e:
        _slow = _slow + 1 if isinstance(e, httpx.ReadTimeout) else SLOW_LIMIT
        if _slow >= SLOW_LIMIT:
            _slow, _resting_until = 0, time.monotonic() + REST_SECONDS
        logger.info("No answer from the feeling model (%s); using the word rules", type(e).__name__)
        return None


async def read(message: str) -> Reading:
    """How the writer of `message` seems to feel."""
    text = " ".join((message or "").split())[:MAX_CHARS]
    if not text:
        return Reading()
    got = await _ask(text)
    if not got or got.get("feeling") not in (*FEELINGS, "none") or not isinstance(got.get("probabilities"), dict):
        return from_words(text)
    probs = got["probabilities"]
    light, heavy = (sum(float(probs.get(f, 0)) for f in group) for group in (LIGHT, HEAVY))
    feeling = None if got["feeling"] == "none" else got["feeling"]
    return Reading(feeling, round(float(got.get("p") or 0), 2), bool(got.get("sure")), round(light - heavy, 2),
                   feeling_words(text)[:8], "model")
