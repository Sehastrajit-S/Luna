"""The user's own words, without context an app appended to the message.

The Visual intelligence app sends each spoken question with camera background
appended ("[Background from the live camera …] (Objects detected …) … [rule]").
That background is for the language model only. Keyword routing (GitHub, Gmail,
Spotify shortcuts, tool selection) must look at what the user actually said:
otherwise "Anything changed?" plus a note mentioning "the user" was routed to
GitHub.
"""
from __future__ import annotations

import re

MARKERS = ("\n\n[Background from the live camera", "\n\n[Asked through the live camera", "\n\n[Live camera mode",
           "\n\n[On screen in voice mode")


def own_words(message: str) -> str:
    """The message up to the first appended app context."""
    if not message:
        return message
    cut = min((i for i in (message.find(m) for m in MARKERS) if i >= 0), default=-1)
    return message[:cut].rstrip() if cut >= 0 else message


# People don't speak in commands: "By the way, what devices can you see?", "Okay, so that's fine. Can you open Chrome?",
# "Wait, do you have, okay, just pull up the live news". Never a yes or a no: those can be an answer.
_ACK_RE = re.compile(r"^\W*(?:(?:ok(?:ay)?|so|alright|that'?s|it'?s|pretty|very|all|really)\b[\s,]*)*(?:fine|good|great|cool|nice|perfect|awesome|thanks?(?:\s+you)?)\s*[.!]+\s+(?=\w)", re.I)
_LEAD_RE = re.compile(r"^\W*(?:(?:by\s+the\s+way|btw|wait|oh|ok(?:ay)?|hey|so|well|um+|uh+|actually|alright|also|anyways?|yo|just)\b[\s,.!]+|(?:listen|now)\s*[,.!]+\s*)+", re.I)
_RESTART_RE = re.compile(r"^[^.?!]{0,40}?,\s*(?:ok(?:ay)?|wait|sorry|i\s+mean[t]?|actually)[\s,]+(?:just\s+)?"
                         r"(?=(?:pull|bring|open|show|play|put|turn|switch|start|stop|close|tell|read|find|search|set|add|remind)\b)", re.I)


_AGAIN_RE = re.compile(r"^\W*(?:(?:yes|yeah|please|luna|and|do|say|show|play)\W+)*(?:(?:it|that|this|me)\s+)?(?:again|one\s+more\s+time|once\s+more|repeat(?:\s+(?:it|that))?)"
                       r"(?:\s+(?:please|luna|for\s+me))*\W*$", re.I)
# Only things that are safe to do twice: never another task, message or event.
_SHOWN_RE = re.compile(r"^The news stories I showed|<!--luna-(?:news|weather):|<!--luna-widget:\{\"type\":\"(?:page|devices|live|agenda|reminders)\"")


def again(text: str, history: list[dict]) -> str:
    """"Again": the thing she just did, as if it had been asked for. The message unchanged when that isn't clear."""
    if not _AGAIN_RE.match(text or ""):
        return text
    for i in range(len(history) - 1, -1, -1):
        if history[i].get("role") != "assistant":
            continue
        did = str(history[i].get("content") or "")
        if '<!--luna-widget:{"type":"music"' in did or "[SPOTIFY:" in did:
            return "play it again"
        if _SHOWN_RE.search(did) and i and history[i - 1].get("role") == "user":
            return plain_request(own_words(str(history[i - 1].get("content") or "")))
        return text
    return text


def plain_request(text: str) -> str:
    """What was asked, without the words people warm up with. For keyword shortcuts; the model sees it all."""
    said = (text or "").strip()
    for lead in (_ACK_RE, _LEAD_RE, _RESTART_RE, _LEAD_RE):
        rest = lead.sub("", said, count=1)
        if len(rest.split()) >= 2:
            said = rest
    return said
