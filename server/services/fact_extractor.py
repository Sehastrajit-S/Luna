"""
Extracts facts, calendar events, and tasks about the user from conversations.
Runs after every N messages (interval) and on-demand when correction signals detected.
"""
import json
import logging
import re
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Optional

import httpx
from sqlalchemy.orm import Session
from server.services.llm import ollama
from server.services.memory_manager import MemoryManager
from server.services.command_parser.commands import find_open_task, find_upcoming_event, save_event, save_task

logger = logging.getLogger(__name__)

_RLHF_PATH = Path(__file__).parent.parent.parent / "data" / "rlhf_pairs.json"

# Signals that the user is stating new/corrected personal info mid-conversation
_EXTRACTION_TRIGGER_RE = re.compile(
    r'\b(i\'m|i am|my name is|i like|i prefer|i hate|i don\'t like|i love|'
    r'i work|i study|i live|i have a|i\'ve been|i switched|i changed|'
    r'i stopped|i started|i quit|i gave up|actually|no,?\s+i|wait,?\s+i|'
    r'i meant|correction|i said|i\'m actually|i am actually|'
    # What the user is doing or just did (moments), and things about their people and their things.
    r'eating|having|watching|playing|cooking|ordered|starting|'
    r'just (?:had|ate|watched|finished|got|started)|'
    r'my (?:sister|brother|mom|mum|dad|wife|husband|partner|girlfriend|boyfriend|friend|roommate|son|daughter|'
    r'boss|dog|cat|kids?)|my [\w ]{1,25} (?:is|are|was|code|number|password))\b',
    re.IGNORECASE,
)


_ROLE_RE = re.compile(r"^(User|Luna): ", re.MULTILINE)


def _user_text(conversation_text: str) -> str:
    """Only what the user wrote (messages can span lines). Facts are about the
    user and must come from the user: quoting Luna's own "your meeting is
    scheduled for next Tuesday" stored a wrong claim as a fact."""
    parts = _ROLE_RE.split(conversation_text or "")
    # split → [before, role, text, role, text, ...]
    return "\n".join(parts[i + 1] for i in range(1, len(parts) - 1, 2) if parts[i] == "User")


def names_self(name: str, user_text: str) -> bool:
    """Did the user say this is their name ("my name is Sam", "I'm Sam", "call me Sam")? A name merely
    appearing in a message is not enough: a one-word message "Candace" was once saved as the user's name."""
    name = (name or "").strip()
    if not name:
        return False
    return bool(re.search(rf"\b(?:my name(?:'s| is)|name's|i'?m|i am|call me|this is|it's)\s+{re.escape(name)}\b",
                          user_text or "", re.IGNORECASE))


_NAME_FACT_RE = re.compile(r"^(?:the )?user'?s (?:first |full )?name is\s+(.+?)\.?$", re.IGNORECASE)


def _quote_is_grounded(quote: str, conversation_text: str, min_ratio: float = 0.8) -> bool:
    """
    Check that an extracted fact's supporting quote actually appears (fuzzy
    match, tolerant of whitespace/case) in the source conversation — a cheap,
    deterministic backstop against the model inventing facts with no basis
    in what was actually said.
    """
    quote = re.sub(r"\s+", " ", (quote or "").strip().lower())
    if len(quote) < 4:
        return False
    text = re.sub(r"\s+", " ", conversation_text.lower())
    if quote in text:
        return True
    match = SequenceMatcher(None, quote, text).find_longest_match(0, len(quote), 0, len(text))
    return (match.size / len(quote)) >= min_ratio


# What a goal or project sounds like. "I meant GDP by Anirudh" (a misheard song) had become a project.
_DOING_RE = re.compile(
    r"\b(?:work|project|build|mak(?:e|ing)|creat|writ|study|learn|finish|start|plan|want|need|try|goal|apply|look(?:ing)? (?:for|into)|"
    r"going to|gonna|paper|thesis|draft|app|research|prepar|sav(?:e|ing)|train|launch|deadline|due|hope|aim)", re.IGNORECASE)
_DATE_RE = re.compile(r"\b\d{4}-\d\d-\d\d\b")


def _moment_date(content: str) -> str:
    """A moment is now or last night. The model sometimes copied another date, so any far-off one becomes today."""
    today = datetime.now().date()

    def right(m: re.Match) -> str:
        try:
            near = abs((datetime.strptime(m.group(0), "%Y-%m-%d").date() - today).days) <= 2
        except ValueError:
            near = False
        return m.group(0) if near else today.isoformat()
    return _DATE_RE.sub(right, content)


def _importance(value) -> Optional[float]:
    """The model's importance score, clamped to 0–1; None (category default) when missing or junk."""
    try:
        score = float(value)
    except (TypeError, ValueError):
        return None
    if score != score:                              # NaN
        return None
    return min(1.0, max(0.0, score))


def _should_trigger_extraction(message: str) -> bool:
    """Return True when the message likely contains new/corrected personal info."""
    return (
        len(message.split()) > 4
        and bool(_EXTRACTION_TRIGGER_RE.search(message))
    )


def _build_extraction_examples(n: int = 20) -> str:
    """Sample a balanced mix of extraction RLHF pairs as few-shot examples."""
    import random
    try:
        pairs = json.loads(_RLHF_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        logger.debug("Could not load RLHF examples: %s", e)
        return ""
    extraction = [p for p in pairs if p.get("mode") == "extraction"]
    if not extraction:
        return ""

    noise  = [p for p in extraction if p.get("chosen", "[]").strip() in ("[]", "[ ]", "")]
    signal = [p for p in extraction if p.get("chosen", "[]").strip() not in ("[]", "[ ]", "")]

    n_noise  = max(1, int(n * 0.6))
    n_signal = max(1, n - n_noise)
    selected = (
        random.sample(noise,  min(n_noise,  len(noise)))  +
        random.sample(signal, min(n_signal, len(signal)))
    )
    random.shuffle(selected)

    lines = ["\n--- FEW-SHOT EXAMPLES ---"]
    for p in selected:
        lines.append(f"\nConversation:\n{p['conversation']}\nOutput: {p['chosen']}")
        if p.get("note"):
            lines.append(f"# {p['note']}")
    lines.append("\n--- END EXAMPLES ---")
    return "\n".join(lines)


EXTRACTION_SYSTEM = """You extract factual information about the USER from conversations.
Return ONLY a JSON array of objects. No explanation, no markdown, just the JSON.

Fact categories:
- personal: name, age, location, job, education, nationality
- preference: likes, dislikes, hobbies, habits, favorites
- relationship: family members, friends, partner, pets
- event: past events, experiences, milestones
- goal: aspirations, current projects, plans
- health: fitness, diet, medical (only if clearly stated)

Memory type — classify by how long the fact remains relevant:
- "persistent": active task or project currently being worked on — e.g. building an app, studying for exams.
- "short": relevant for weeks or a month — a show they are watching, an upcoming trip, a temporary phase.
- "long": stable indefinitely — name, job, preferences, hobbies, relationships, recurring habits.
- "moment": something the user is doing or just did that won't stay true — a meal, a movie or show tonight,
  a drink, a workout, an order on its way, a mood tonight. Write it in the past tense with the date from the
  reference date ("User had pasta for dinner on {_today}", "User started watching Dune: Part Two on Netflix
  on the evening of {_today}"), category "event", importance 0.1–0.3. Moments are remembered for a day or two
  as what happened; only when they repeat do they become habits — never turn one into a preference yourself.
  Only the user's own moments: what a friend or roommate is doing is not the user's moment.

Rules:
- Only extract clearly stated facts, not inferences
- Only from the User's lines — never from Luna's replies (the "quote" must be the user's words)
- Each fact should be a complete, standalone sentence about the user
- Keep every detail the user gave: names, ages, breeds, models, amounts, places. "my dog Quillon is a 3 year
  old border collie" → "User's dog Quillon is a 3-year-old border collie", not "User has a dog named Quillon"
- Omit anything vague or uncertain
- Return [] if nothing new was learned
- Max 8 fact items per extraction

NEVER extract:
- One-time UI actions (user asked to open/close map, pull up something, play a song)
- What happened in this chat ("User asked Luna about …", "User greeted Luna", "User corrected …"): write the fact
  itself ("User's birthday is December 5") or nothing
- A song, film or artist the user asked for as a project or a favourite: only what they called that themselves
- Specific dated to-dos unless they reveal a recurring habit
- Location unless it is the user's established home/city/country
- Anything Luna did — only extract facts about the USER
- Meetings, reminders and tasks as facts — those are calendar items (use the actions below), not memories
- Requests to forget something — that is not a new fact
- The current date, day or time, or that the user asked for it ("Today is Wednesday", "The time is 10:34")
- Words like "today" or "tomorrow" in a fact: write the actual date instead, using the reference date
- Vague project references without substance ("working on a project")

For "persistent" and "short" facts, include "expires_in_days": <number>.
For "long" and "moment" facts, omit expires_in_days.

Importance — how much it would matter if Luna forgot it, from 0.0 to 1.0:
- 0.9–1.0: identity and safety — name, partner, children, allergies, medical conditions
- 0.7–0.8: core life facts — job, home city, close family and friends, pets, major goals
- 0.4–0.6: preferences, hobbies, habits, ongoing projects
- 0.1–0.3: minor or passing details — a show they're watching, a one-off opinion

Every fact MUST include a "quote" field: the exact substring from the conversation
below that directly supports it. If you cannot point to actual words that support
a fact, do not include that fact — this is how you avoid inventing things that
were never said.

Fact format: {"category": "personal", "content": "User's name is Alex", "quote": "my name is Alex", "confidence": 0.95, "importance": 0.95, "memory_type": "long"}

--- CALENDAR & TASK ACTIONS ---
If the user mentions a SPECIFIC upcoming appointment or meeting with an explicit date AND time,
include one action item in the array:
{"action": "create_event", "title": "<short title>", "datetime": "<YYYY-MM-DDTHH:MM:00>", "duration_minutes": 60}

If a task or to-do with a SPECIFIC deadline is mentioned, include:
{"action": "create_task", "title": "<short title>", "due": "<YYYY-MM-DDTHH:MM:00>", "priority": "medium"}

ONLY create event/task actions when a specific date+time is clearly stated.
NEVER create them for vague mentions like "later", "soon", "sometime this week".
The reference date in the prompt resolves "tomorrow", "this Friday", etc. It is never itself a fact.

{_extraction_examples}"""

SUMMARIZE_SYSTEM = """Summarize this conversation between Luna and the user. It replaces the older messages, so anything you leave out is forgotten.
Write two parts:
Facts: a bullet list of every specific the user gave or asked Luna to remember, copied exactly: names, numbers, amounts, dates, codes, IDs, places, decisions, preferences, open tasks. Facts say what is true or decided ("Database: PostgreSQL"), never what the user asked about. Keep every fact from the earlier summary unless the recent messages replaced it.
Discussed: the topics covered, in order, one short line each.
If an earlier summary is given, merge it with the recent messages so the result covers the whole conversation; keep facts that still matter and drop ones that were superseded.
Write in third person. No commentary. At most 250 words."""

EMOTIONAL_ARC_SYSTEM = """In one sentence, describe the user's emotional state and primary focus from this conversation.
Format: "User felt [emotion] about [topic/situation]."
If emotionally neutral or purely task-based, return an empty string exactly: \"\""""

USER_NAME_SYSTEM = """Extract the user's name from this conversation if they clearly stated it.
Return ONLY the name as plain text, or "unknown" if no name was given."""


async def extract_facts_from_conversation(
    conversation_text: str,
    db: Session,
    conversation_id: int,
    memory: MemoryManager,
) -> list[dict]:
    from server.models.database import CalendarEvent, Task
    try:
        system = EXTRACTION_SYSTEM.replace(
            "{_extraction_examples}", _build_extraction_examples()
        ).replace("{_today}", datetime.now().strftime("%Y-%m-%d"))
        today = datetime.now().strftime("%A, %B %d, %Y")
        raw = await ollama.complete(
            prompt=(f"Reference date, only for resolving words like 'tomorrow' (not a fact about the user): "
                    f"{today}.\n\nExtract facts from this conversation:\n\n{conversation_text}"),
            system=system,
            temperature=0.1,
        )
        match = re.search(r"\[.*?\]", raw, re.DOTALL)
        if not match:
            return []
        items = json.loads(match.group())
        if not isinstance(items, list):
            return []

        stored = []
        events_created = []
        tasks_created = []

        for item in items:
            if not isinstance(item, dict):
                continue

            action = item.get("action")

            # ── Calendar event creation ──────────────────────────────────────
            if action == "create_event":
                try:
                    title = item.get("title", "").strip()
                    dt_str = item.get("datetime", "")
                    duration = int(item.get("duration_minutes") or 60)
                    if not title or not dt_str:
                        continue
                    if datetime.fromisoformat(dt_str) <= datetime.now():
                        continue  # skip past events (the model writes local time)
                    # Only add what the chat didn't already save; same save path as
                    # the chat (local → UTC, reworded titles match the same event).
                    if not find_upcoming_event(db, title) and save_event(db, title, dt_str, duration):
                        db.commit()
                        events_created.append(title)
                        stored.append(item)
                except (ValueError, TypeError, KeyError) as e:
                    logger.debug("Skipping invalid calendar event item: %s", e)
                continue

            # ── Task creation ────────────────────────────────────────────────
            if action == "create_task":
                try:
                    title = item.get("title", "").strip()
                    due_str = item.get("due", "")
                    priority = item.get("priority", "medium")
                    if not title:
                        continue
                    if due_str:
                        datetime.fromisoformat(due_str)          # reject malformed dates
                    if not find_open_task(db, title):
                        save_task(db, title, due_str or None, priority)
                        db.commit()
                        tasks_created.append(title)
                        stored.append(item)
                except (ValueError, TypeError, KeyError) as e:
                    logger.debug("Skipping invalid task item: %s", e)
                continue

            # ── Regular fact ─────────────────────────────────────────────────
            content = item.get("content", "").strip()
            category = item.get("category", "personal")
            confidence = float(item.get("confidence", 0.9))
            memory_type = item.get("memory_type", "long")
            if memory_type not in ("short", "long", "persistent", "moment"):
                memory_type = "long"
            expires_in_days = item.get("expires_in_days")
            if expires_in_days is not None:
                try:
                    expires_in_days = float(expires_in_days)
                except (TypeError, ValueError):
                    expires_in_days = None

            quote = item.get("quote", "")
            if not _quote_is_grounded(quote, _user_text(conversation_text)):
                logger.debug("Rejecting ungrounded fact (no matching quote): %r", content)
                continue
            named = _NAME_FACT_RE.match(content)
            if named and not names_self(named.group(1), _user_text(conversation_text)):
                logger.info("Not saving a name the user didn't give as theirs: %r", content)
                continue

            from server.services.memory_manager.trust import is_chatter
            if is_chatter(content):
                logger.info("Chat, not a fact about the user: %r", content)
                continue
            if category == "goal" and not _DOING_RE.search(quote):
                logger.info("Not a goal, nothing in %r says so: %r", quote, content)
                continue
            if memory_type == "moment":
                content = _moment_date(content)

            if len(content) > 10:
                # Said outright is used at once; inferred identity, health, people and interests wait (trust.py).
                from server.services.memory_manager.trust import initial_trust, is_stated, sentence_of
                stated = is_stated(sentence_of(quote, _user_text(conversation_text)))
                from server.services.music_taste import called_favourite, favourite_in, named_by_user
                music = favourite_in(content)
                if music and memory_type != "long":
                    memory_type, expires_in_days = "long", None     # a favourite holds until they name another
                if music and not called_favourite(quote, conversation_text):
                    logger.info("Not a favourite, only asked for: %r", content)
                    content, stated = f"User likes the {music[0]} {music[1]}", False
                elif music and not named_by_user(music[1], sentence_of(quote, _user_text(conversation_text)) or quote, _user_text(conversation_text)):
                    logger.info("Not a favourite the user named: %r", content)
                    continue
                await memory.store_fact(
                    content, category, conversation_id, confidence,
                    importance=_importance(item.get("importance")),
                    source="explicit" if stated else "inferred",
                    memory_type=memory_type,
                    expires_in_days=expires_in_days,
                    trust=initial_trust(content, category, memory_type, stated),
                )
                stored.append(item)

        # Queue proactive notes for auto-created calendar/task items
        if events_created or tasks_created:
            from server.services.scheduler import proactive_queue
            if events_created:
                for title in events_created:
                    proactive_queue.append(f"Added to your calendar: {title}.")
            if tasks_created:
                for title in tasks_created:
                    proactive_queue.append(f"Added to your tasks: {title}.")

        return stored
    except (json.JSONDecodeError, ValueError) as e:
        logger.warning("Fact extraction parsing failed: %s", e)
        return []
    except Exception as e:
        logger.error("Unexpected error in fact extraction: %s", e, exc_info=True)
        return []


async def extract_emotional_arc(conversation_text: str) -> str:
    """Extract the user's emotional state from the conversation. Returns empty if neutral."""
    try:
        result = await ollama.complete(
            prompt=conversation_text,
            system=EMOTIONAL_ARC_SYSTEM,
            temperature=0.1,
        )
        result = result.strip().strip('"')
        if result and len(result) > 8 and "empty" not in result.lower():
            return result
    except (httpx.HTTPError, OSError, ValueError) as e:
        logger.warning("Emotional arc extraction failed: %s", e)
    return ""


SESSION_FACTS_SYSTEM = """You list what later messages in this conversation will depend on.
From the messages, extract specific facts and decisions: names, chosen tools or technologies, numbers and limits
(sizes, times, budgets, versions), requirements, and choices made, including a recommendation the assistant made
that the user didn't reject.
Each item is one short standalone statement with its subject, e.g. "Project name: Snip", "Cache: Redis, 24-hour TTL",
"Code generation: counter-based (assistant's recommendation)".
Only what is stated explicitly. No questions, no requests ("user asked for..."), no explanations.
Output only a JSON array of strings, at most 8. Output [] if there is nothing."""


async def extract_session_facts(conversation_text: str) -> list[str]:
    """Facts and decisions a conversation builds on, for its append-only working state."""
    try:
        raw = await ollama.complete(prompt=conversation_text, system=SESSION_FACTS_SYSTEM, temperature=0.0)
    except (httpx.HTTPError, OSError, ValueError) as e:
        logger.warning("Session fact extraction failed: %s", e)
        return []
    match = re.search(r"\[.*\]", raw or "", re.DOTALL)
    try:
        items = json.loads(match.group(0)) if match else []
    except ValueError:
        return []
    facts = []
    for item in items if isinstance(items, list) else []:
        text = " ".join(str(item).split())
        if 3 <= len(text) <= 160 and not re.match(r"(?i)(?:the\s+)?user\s+(?:asked|requested|wants\s+to\s+know)", text):
            facts.append(text)
    return facts[:8]


async def summarize_conversation(conversation_text: str) -> str:
    try:
        return await ollama.complete(
            prompt=conversation_text,
            system=SUMMARIZE_SYSTEM,
            temperature=0.2,
        )
    except (httpx.HTTPError, OSError, ValueError) as e:
        logger.warning("Conversation summarization failed: %s", e)
        return ""


async def extract_user_name(conversation_text: str) -> Optional[str]:
    try:
        name = await ollama.complete(
            prompt=conversation_text,
            system=USER_NAME_SYSTEM,
            temperature=0.0,
        )
        name = name.strip().strip("\"'.,!").strip()
        # Only a short name the user actually wrote — never "unknown." (the model's
        # "no name" answer) or the assistant's own name.
        user_lines = _user_text(conversation_text)
        if (name and len(name.split()) <= 3 and len(name) < 40
                and name.lower() not in {"unknown", "none", "luna", "user", "friend", "n/a"}
                and names_self(name, user_lines)):
            return name
    except (httpx.HTTPError, OSError, ValueError) as e:
        logger.warning("User name extraction failed: %s", e)
    return None


def format_conversation_for_extraction(messages: list[dict]) -> str:
    lines = []
    for m in messages:
        role = "User" if m["role"] == "user" else "Luna"
        lines.append(f"{role}: {m['content']}")
    return "\n".join(lines)
