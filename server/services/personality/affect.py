"""Luna's mood, worked out from causes. Nothing here is random: the same inputs give the same mood.

What is known about the user (message, how they've been lately, hour, sleep, workload, music) says how much a
heavy message weighs; what is known about Luna (the user's feeling, how her work went, corrections and thanks, her
own errors, the hour, the mood she was in) each pushes toward a mood, and the strongest wins. Luna answers a
feeling, she doesn't copy it: an angry message makes her concerned. The mood colours her tone and nothing else.

Inputs that can't be sensed are None and shown as unknown, never guessed.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from server.services.personality.feeling import HEAVY, Reading

ANSWER = {"happy": "happy", "good": "happy", "excited": "excited", "amused": "playful", "love": "warm", "curious": "curious",
          "sad": "concerned", "afraid": "concerned", "angry": "concerned", "low": "concerned"}
VOICE = {"excited": "excited", "happy": "happy", "sad": "concerned", "angry": "concerned"}
HALF_LIFE_MIN = 30
SHORT_NIGHT_MIN = 6 * 60
BUSY = 5
# How much heavier a heavy message weighs under each condition, until there is enough of the user's own data.
START = {"short_night": 1.15, "late": 1.1, "busy": 1.1, "music": 1.0}

_CORRECTION = re.compile(
    r"^\W*(?:no+[,.! ]+(?:that(?!'?s? (?:is )?(?:fine|ok|okay|all|good|great|it)\b)|not\b|i (?:said|meant|asked))|wrong\b|that(?:'?s| is| was)(?: just)? (?:wrong|not (?:right|what|it))|"
    r"not what i|i (?:said|meant|already (?:said|told))|you(?:'re| are) wrong|you misunderstood|incorrect)", re.I)
_THANKS = re.compile(r"\b(?:thank(?:s| you)|thx|good job|well done|you(?:'re| are) (?:the best|a lifesaver)|appreciate (?:it|you|that))\b", re.I)


@dataclass
class Known:
    """What was known when the message arrived. None = not known."""
    hour: int = 12
    time_mood: str = "neutral"
    last_mood: str | None = None
    last_intensity: float = 0.0
    last_minutes: float | None = None
    lately: float | None = None          # share of heavy feelings in the user's last few messages
    sleep_min: int | None = None
    todo: int | None = None              # tasks due and events today
    music: str | None = None             # "" = known to be silent
    work_ok: int = 0                     # tools and tasks finished since the last half hour
    work_failed: int = 0
    own_errors: int = 0                  # model calls that failed in the last half hour
    learned: dict = field(default_factory=dict)      # condition → multiplier from the user's own history


@dataclass
class Outcome:
    mood: str
    intensity: float
    cause: str
    inputs: dict


def conditions(k: Known) -> dict[str, bool | None]:
    return {"short_night": None if k.sleep_min is None else k.sleep_min < SHORT_NIGHT_MIN,
            "late": k.hour >= 23 or k.hour < 5,
            "busy": None if k.todo is None else k.todo >= BUSY,
            "music": None if k.music is None else bool(k.music)}


def weigh(message: str, reading: Reading, k: Known, voice: str | None = None) -> Outcome:
    on = conditions(k)
    push: dict[str, dict[str, float]] = {}

    def add(source: str, mood: str, amount: float) -> None:
        if amount >= 0.01:
            push.setdefault(mood, {})[source] = push.get(mood, {}).get(source, 0) + amount

    heavy = reading.feeling in HEAVY
    heavier = {c: k.learned.get(c, START[c]) for c, yes in on.items() if yes}
    if reading.feeling:
        # An unsure reading counts for half; the hour or the mood she was in can then outweigh it.
        add("words", ANSWER[reading.feeling], reading.p * (1 if reading.sure or reading.by == "words" else 0.5)
            * (math.prod(heavier.values()) if heavy else 1))
    if voice in VOICE:
        add("voice", VOICE[voice], 0.35)
    corrected, thanked = bool(_CORRECTION.search(message)), bool(_THANKS.search(message))
    # What came before gives way to something new: to another feeling as far as it shows, to a correction by half.
    new = ANSWER[reading.feeling] if reading.feeling else None
    def before(mood: str) -> float:
        return 1 - reading.p if new and new != mood else 0.5 if corrected else 1.0
    if k.lately and k.lately >= 0.5:
        add("lately", "concerned", 0.25 * k.lately * before("concerned"))
    if k.last_mood and k.last_minutes is not None:
        add("held", k.last_mood, 0.6 * k.last_intensity * 0.5 ** (max(0.0, k.last_minutes) / HALF_LIFE_MIN) * before(k.last_mood))
    if corrected:
        add("correction", "thoughtful", 0.6)
    elif thanked:
        add("thanks", "warm", 0.35)
    if k.work_failed:
        add("work", "thoughtful", min(0.4, 0.2 * k.work_failed))
    elif k.work_ok:
        add("work", "happy", min(0.3, 0.12 * k.work_ok))
    if k.own_errors >= 3:
        add("health", "thoughtful", 0.25)
    add("time", k.time_mood, 0.22)

    mood = max(push, key=lambda m: (round(sum(push[m].values()), 4), m == k.last_mood))
    parts = push[mood]
    return Outcome(
        mood=mood, intensity=round(max(0.15, min(1.0, 1 - math.exp(-1.7 * sum(parts.values())))), 2),
        cause=max(parts, key=parts.get),
        inputs={
            "push": {s: {"mood": m, "by": round(a, 2)} for m, p in push.items() for s, a in p.items()},
            "hour": k.hour, "sleep_min": k.sleep_min, "todo": k.todo, "music": k.music, "lately": k.lately,
            "work_ok": k.work_ok, "work_failed": k.work_failed, "own_errors": k.own_errors,
            "corrected": corrected, "thanked": thanked,
            "on": on, "heavier": {c: round(v, 2) for c, v in heavier.items() if heavy and v != 1},
            "learned": sorted(k.learned),
        })


def learn(rows: list[tuple[bool, dict]]) -> dict[str, float]:
    """From the user's own messages: (was it heavy, conditions then) → how much likelier heavy is under each.
    A condition needs 20 messages with it and 20 without; until then START holds."""
    out = {}
    for c in START:
        yes, no = [h for h, on in rows if on.get(c) is True], [h for h, on in rows if on.get(c) is False]
        if len(yes) < 20 or len(no) < 20:
            continue
        a, b = (sum(yes) + 1) / (len(yes) + 4), (sum(no) + 1) / (len(no) + 4)
        out[c] = round(max(0.8, min(1.4, math.sqrt(a / b))), 2)
    return out
