"""Requests that can only be answered by a tool, never from the model's memory.

In live tests the model was offered get_volume / get_system_info /
workspace_read, skipped them, and answered "75%", "16 GB RAM, i7-12700K" and
"# Welcome to Luna" — all invented, all stated with confidence. For these
questions the loop must not accept an answer until the read tool has run.
Each rule returns the exact call to make, so the loop can run it itself when
the model won't.
"""
from __future__ import annotations

import re

# Changing something is a different tool (set_volume, set_clipboard…), not a read.
_CHANGE_RE = re.compile(
    r"\b(?:set|turn|change|increase|decrease|raise|lower|bump|put|make|mute|unmute|copy|paste|"
    r"up|down|max(?:imum)?|louder|quieter|brighter|dimmer)\b", re.IGNORECASE)
_ASKS_RE = re.compile(
    r"\b(?:what(?:'s|\s+is|\s+are)?|which|how\s+(?:much|many|loud|bright|high)|tell\s+me|check|show|"
    r"current(?:ly)?|right\s+now|is\s+it|do\s+i\s+have|does\s+(?:this|my))\b", re.IGNORECASE)

_STATE_RULES: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"\bvolume\b", re.IGNORECASE), "get_volume"),
    (re.compile(r"\bbrightness\b", re.IGNORECASE), "get_brightness"),
    (re.compile(r"\bclipboard\b", re.IGNORECASE), "get_clipboard"),
    (re.compile(r"\b(?:ram|cpu|processor|battery|specs?|system\s+info(?:rmation)?|operating\s+system|os\s+version)\b"
                r"|\bhow\s+much\s+memory\b.{0,30}\b(?:pc|computer|laptop|machine|system)\b", re.IGNORECASE),
     "get_system_info"),
)

_FILE_RE = re.compile(r"(?<![\w/\\.-])((?:[A-Za-z]:)?[\w./\\-]*[\w-]\.(?:md|txt|py|json|csv|js|ts|tsx|html|css|"
                      r"ya?ml|toml|ini|cfg|log|sql|xml|env\.example))\b", re.IGNORECASE)
_READ_RE = re.compile(r"\b(?:read|open|show|look\s+at|what(?:'s|\s+is)\s+in|contents?|says?|summari[sz]e|"
                      r"first\s+(?:line|heading)|heading|title)\b", re.IGNORECASE)

# "Summarize this: https://…" / "Why does this matter? <article link>" — the
# answer comes from the page, so read it first instead of guessing from the
# URL or treating words in the pasted blurb ("daily news") as a news request.
_LINK_RE = re.compile(r"https?://[^\s<>\"')\]]+", re.IGNORECASE)
_ABOUT_LINK_RE = re.compile(
    r"\?|\b(?:summari[sz]e|summary|explain|tl;?dr|key\s+points|background|context|sides|matter|mean|"
    r"what|why|how|who|when|where|tell\s+me|read|about)\b", re.IGNORECASE)


def linked_page(text: str) -> str | None:
    """The page a message asks about (its first link), or None."""
    match = _LINK_RE.search(text or "")
    if not match or not _ABOUT_LINK_RE.search(_LINK_RE.sub(" ", text)):
        return None
    return match.group(0).rstrip(".,;:!?")


_NUM = r"(-?\d+(?:\.\d+)?)"
_OPS = {
    "times": "*", "x": "*", "×": "*", "*": "*", "multiplied by": "*",
    "plus": "+", "+": "+", "minus": "-", "-": "-",
    "divided by": "/", "over": "/", "/": "/", "÷": "/",
}
# "Forget everything you know about my dog" — a command at the start of a
# sentence, so "I always forget my keys" never wipes anything. The model
# answered "I've reset my memory about your dog" and deleted nothing.
_FORGET_RE = re.compile(
    r"(?:^|[.!?]\s+)(?:please\s+|(?:can|could)\s+you\s+|luna,?\s+)?(?:forget|erase|wipe)\s+"
    r"(?:(?:everything|anything|all|what)\s+)?(?:(?:you\s+)?(?:know|remember)\s+)?(?:about\s+)?"
    r"(?P<about>[^.?!]{2,80})", re.IGNORECASE)

# Facts that change after a model's training (versions, prices, office holders,
# results, news): look them up, then answer from what was found. Personal
# questions, this PC's state, time and weather have their own sources.
_FRESH_RE = re.compile(
    r"\b(?:latest|newest|current(?:ly)?|today'?s|this\s+(?:week|month|year)|right\s+now|recent(?:ly)?|"
    r"news|headlines?|price\s+of|prices?|cost\s+of|exchange\s+rate|stock|who\s+won|winner|score|"
    r"who\s+is\s+the\s+(?:current|new)|released?|release\s+date|newest\s+version|20[2-9]\d)\b", re.IGNORECASE)
_NOT_WEB_RE = re.compile(
    r"\b(?:my|me|mine|i|i'm|i've|we|our|you|your|weather|temperature|forecast|time|date|day|"
    r"volume|brightness|clipboard|ram|cpu|battery|tasks?|calendar|meetings?|reminders?|emails?|inbox)\b",
    re.IGNORECASE)
_QUESTION_RE = re.compile(r"\?\s*$|^\s*(?:what|which|who|when|where|how|is|are|does|did|tell\s+me)\b", re.IGNORECASE)

# "What's the news today?" — headlines come from the news feeds, never from memory.
_NEWS_RE = re.compile(r"\b(?:news|headlines?|current\s+events|what'?s\s+happening\s+in\s+the\s+world)\b", re.IGNORECASE)
_NEWS_ASK_RE = re.compile(r"\?|\b(?:what|any|give|tell|show|get|brief|catch\s+me\s+up|read|top|today'?s|daily|latest)\b",
                          re.IGNORECASE)
_NEWS_TOPIC_RE = re.compile(r"\b(?:about|on|regarding|from|in)\s+(?:the\s+)?(?P<topic>[^?.!,]{2,40})", re.IGNORECASE)
_DOMAIN_RE = re.compile(r"\b(?:https?://)?[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}(?:/\S*)?", re.IGNORECASE)
_OWN_BROWSER_RE = re.compile(r"\b(?:luna'?s|your\s+(?:own\s+)?)\s*browser\b", re.IGNORECASE)
_NEWS_NOT_TOPIC = {"today", "the world", "world", "the morning", "this morning", "the news"}

_MATH_RE = re.compile(
    rf"\b(?:what(?:'s|\s+is)|how\s+much\s+is|calculate|compute|work\s+out|solve)\b[^?]*?{_NUM}\s*"
    r"(times|multiplied\s+by|divided\s+by|plus|minus|over|x|×|\*|\+|/|÷|-)\s*" + _NUM, re.IGNORECASE)


_NOW_RE = re.compile(r"\b(?:latest|newest|current(?:ly)?|now|today|recent(?:ly)?|this\s+(?:week|month|year))\b",
                     re.IGNORECASE)


def _settled_past(text: str) -> bool:
    """"Who won the 2018 World Cup?" has a settled answer; only recent years and
    "latest/current" questions need a lookup."""
    from datetime import date

    years = [int(y) for y in re.findall(r"\b(19\d\d|20\d\d)\b", text)]
    return bool(years) and max(years) < date.today().year - 1 and not _NOW_RE.search(text)


def _news_request(text: str) -> dict | None:
    """daily_news arguments when the message asks for the news, else None."""
    if not (_NEWS_RE.search(text) and _NEWS_ASK_RE.search(text)) or re.search(r"\bmy\b", text, re.IGNORECASE):
        return None
    topic = _NEWS_TOPIC_RE.search(text)
    about = topic.group("topic").strip() if topic else ""
    return {"topic": "" if about.lower() in _NEWS_NOT_TOPIC else about}


def is_general_news(text: str) -> bool:
    """Asks for today's news in general, not news about a topic."""
    request = _news_request(text or "")
    return request is not None and not request["topic"]


_LIBRARY_ASK_RE = re.compile(
    r"\b(?:in|from|on|per|according\s+to|check|search|look\s+(?:in|through|up))\s+(?:my|the)\s+"
    r"(?:notes?|library|docs|documents?|manual|handbook|saved\s+\w+)\b"
    r"|\bwhat\s+(?:did|do|does)\s+(?:i|my\s+(?:notes?|docs|documents?))\s+(?:say|write|save|note|have)\b"
    r"|\b(?:i|we)\s+(?:saved|wrote\s+down|noted\s+down)\b.{0,40}\?", re.IGNORECASE)
# Questions where a grounded answer matters more than speed: health, fixing things, travel safety, Linux.
# These look in the offline reference collections first (see knowledge/reference.py), in the right one.
_REF_QUESTION_RE = re.compile(r"\?|^\s*(?:is|are|can|could|should|do|does|when|where)\b"
                              r"|\b(?:how|what|why|which|should\s+i|can\s+i|is\s+it)\b", re.IGNORECASE)
# "Do I have any allergies?" asks what Luna knows about the user (memory), not what an encyclopedia says.
_ABOUT_ME_RE = re.compile(r"^\s*(?:do|did)\s+i\s+have\s+(?:any|an?)\b|^\s*am\s+i\s+allergic\b"
                          r"|\bwhat\s+(?:allergies|medications?|medicines?|conditions?)\s+(?:do|did|am)\s+i\b"
                          r"|\bwhat\s+am\s+i\s+allergic\b|\b(?:remember|you\s+know)\b.{0,40}\bmy\b", re.IGNORECASE)
_REF_TOPICS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"\b(?:symptoms?|diseases?|diagnos\w*|medicines?|medications?|dos(?:e|age)|side\s+effects?|infections?|"
                r"fever|rash|allerg\w+|blood\s+pressure|diabet\w+|vaccin\w+|antibiotics?|ibuprofen|paracetamol|"
                r"migraine|sprain\w*|burns?|nausea|cough|insomnia|cholesterol)\b", re.IGNORECASE), "medical"),
    (re.compile(r"\b(?:fix|repair|replace|broken|cracked|won'?t\s+(?:turn\s+on|charge|start|boot)|not\s+(?:charging|working)|"
                r"leak\w*)\b.{0,60}\b(?:phone|laptop|screen|battery|charger|washing\s+machine|washer|dryer|dishwasher|"
                r"fridge|boiler|bike|tap|faucet|toilet|zipper|controller|console|printer|vacuum|keyboard|headphones)\b"
                r"|\b(?:phone|laptop|screen|battery|dishwasher|fridge|boiler|toilet|faucet|printer)\b.{0,40}\b(?:fix|repair|"
                r"broken|cracked|leak\w*|won'?t\s+(?:turn\s+on|charge|start)|not\s+(?:charging|working))\b", re.IGNORECASE), "repair"),
    (re.compile(r"\b(?:things\s+to\s+do\s+in|what\s+to\s+(?:see|do)\s+in|is\s+it\s+safe\s+(?:to\s+\w+\s+)?(?:in|to)|"
                r"visa\s+for|getting\s+around|best\s+time\s+to\s+visit|tap\s+water\s+in)\b", re.IGNORECASE), "travel"),
    (re.compile(r"\b(?:arch\s*linux|linux|pacman|systemd|systemctl|grub|nmcli|networkmanager|wayland|xorg|pipewire|"
                r"pulseaudio|journalctl|fstab|sudoers|ubuntu|apt-get|bash\s+script)\b", re.IGNORECASE), "linux"),
    (re.compile(r"\b(?:windows\s*1[01]|blue\s+screen|bsod|device\s+manager|bios|uefi|registry\s+edit\w*|"
                r"task\s+manager|my\s+(?:pc|laptop|computer)\s+(?:is|keeps|won'?t)|bluetooth\s+(?:won'?t|not))\b",
                re.IGNORECASE), "computers"),
    (re.compile(r"\b(?:etymology|origin\s+of\s+the\s+word|where\s+does\s+the\s+word|how\s+do\s+you\s+pronounce|"
                r"pronunciation\s+of)\b", re.IGNORECASE), "dictionary"),
)
_LIBRARY_SAVE_RE = re.compile(r"\b(?:save|add|keep|store|put|write|create|make|new)\b", re.IGNORECASE)


def required_calls(message: str) -> list[tuple[str, dict]]:
    """The calls this message needs before any answer is trustworthy."""
    text = message or ""
    calls: list[tuple[str, dict]] = []
    forget = _FORGET_RE.search(text)
    if forget:
        calls.append(("forget_memory", {"about": forget.group("about").strip()}))
    if _ASKS_RE.search(text) and not _CHANGE_RE.search(text):
        for pattern, tool in _STATE_RULES:
            if pattern.search(text) and (tool, {}) not in calls:
                calls.append((tool, {}))
    if _LIBRARY_ASK_RE.search(text) and not _LIBRARY_SAVE_RE.search(text):
        calls.append(("search_library", {"query": " ".join(text.split())[:300]}))
    elif not calls and _REF_QUESTION_RE.search(text) and len(text) < 300 and not _ABOUT_ME_RE.search(text):
        topic = next((t for pattern, t in _REF_TOPICS if pattern.search(text)), None)
        if topic:
            calls.append(("reference_search", {"query": " ".join(text.split()), "collection": topic}))
    page = linked_page(text)
    if page and not calls:
        return [("web_fetch", {"url": page})]      # "page.html" in a URL is not a workspace file
    if _READ_RE.search(text):
        for path in _FILE_RE.findall(text)[:2]:
            calls.append(("workspace_read", {"path": path.replace("\\", "/")}))
    math = _MATH_RE.search(text)
    if math:
        op = _OPS[re.sub(r"\s+", " ", math.group(2).lower())]
        calls.append(("calculate", {"expression": f"{math.group(1)}{op}{math.group(3)}"}))
    if _OWN_BROWSER_RE.search(text):
        return calls        # the user picked Luna's browser: no forced news/web lookups instead of it
    news = None if calls else _news_request(_DOMAIN_RE.sub(" ", text))   # "news.ycombinator.com" isn't news
    if news is not None:
        calls.append(("daily_news", news))
    if (not calls and _QUESTION_RE.search(text) and _FRESH_RE.search(text)
            and not _NOT_WEB_RE.search(text) and not _settled_past(text) and len(text) < 300):
        calls.append(("web_search", {"query": " ".join(text.split())}))
    return calls
