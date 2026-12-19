"""Your profile: what Luna knows about you, in named slots instead of a pile of sentences.

Every lasting fact about the user falls into one slot (name, where you live, people, food, sleep, …), decided by
its wording, so the profile needs no extra model calls and works for facts saved before slots existed.

  * Single-valued slots (name, home, work, school) hold one current value: a new one replaces the old
    ("User lives in Denver" retires "User lives in Boston"), so contradictions can't pile up.
  * The rest group many facts (people, health, food, music, …).
  * Empty slots are what Luna doesn't know yet. She notices them if they come up; she never asks to fill them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session


@dataclass(frozen=True)
class Slot:
    key: str
    label: str
    single: bool = False
    noticed: str = ""        # how "not known yet" reads in the prompt ("" = not worth noticing)


SLOTS = [
    Slot("name", "Name", True),
    Slot("birthday", "Birthday", True),
    Slot("home", "Where you live", True, "where they live"),
    Slot("work", "Work", True, "what they do for work"),
    Slot("school", "School", True),
    Slot("people", "People in your life", False, "the people in their life"),
    Slot("pets", "Pets", False),
    Slot("health", "Health", False),
    Slot("food", "Food", False, "what they like to eat"),
    Slot("music", "Music", False, "the music they like"),
    Slot("sleep", "Sleep", False),
    Slot("routines", "Routines", False),
    Slot("projects", "Projects and goals", False),
    Slot("interests", "Interests", False),
]
BY_KEY = {s.key: s for s in SLOTS}

_USER = r"^(?:the )?user(?:'s)?\b"
_ABOUT_USER = re.compile(r"^(?:the )?user\b(?!'s (?!name))", re.IGNORECASE)   # "User …", "User's name …"
_RULES: list[tuple[str, re.Pattern]] = [
    ("name", re.compile(_USER + r"\s*(?:name is|is called|goes by|prefers to be called)\b", re.IGNORECASE)),
    ("birthday", re.compile(_USER + r".*\b(?:birthday|born on|date of birth)\b", re.IGNORECASE)),
    ("home", re.compile(r"\b(?:lives?|living|based|resides?|moved|relocated) (?:in|to|at|near)\b|\bhome(?:town)? is\b",
                        re.IGNORECASE)),
    ("work", re.compile(r"\b(?:workplace|office) is\b|\bworks? (?:at|for|as)\b|\b(?:job|employer|role) (?:is|at|as)\b|\bemployed\b|"
                        r"\bis an? (?:software|data|research|mechanical|electrical|civil)? ?(?:engineer|developer|"
                        r"designer|analyst|scientist|teacher|nurse|doctor|consultant)\b", re.IGNORECASE)),
    # Case-sensitive on purpose: "at MIT" names a school, "in machine learning" doesn't.
    ("school", re.compile(r"(?i:\b(?:student|enrolled|studies|attends|phd|master'?s|bachelor'?s|degree|graduat\w*)\b"
                          r".*\b(?:at|from))\s+(?:the\s+)?[A-Z]")),
    ("health", re.compile(r"\b(?:allerg\w*|intoleran\w*|diagnos\w*|medication|medicine|prescri\w*|disorder|disease|"
                          r"illness|asthma|diabet\w*|pregnan\w*|surgery|injur\w*|therap\w*|depress\w*|anxiety|"
                          r"adhd|blood pressure|vegan|vegetarian|halal|kosher|gluten|lactose|migraine)\b", re.IGNORECASE)),
    ("pets", re.compile(r"\b(?:dog|cat|pet|puppy|kitten|parrot|hamster|rabbit|fish tank)s?\b", re.IGNORECASE)),
    ("people", re.compile(r"\b(?:mom|mum|mother|dad|father|parents?|sister|brother|sibling|wife|husband|partner|"
                          r"girlfriend|boyfriend|friend|roommate|flatmate|son|daughter|kids?|children|boss|manager|"
                          r"colleague|coworker|advisor|professor|family)s?\b", re.IGNORECASE)),
    ("sleep", re.compile(r"\b(?:sleep\w*|asleep|bed(?:time)?|wakes? up|nap\w*|white noise|insomnia)\b", re.IGNORECASE)),
    ("food", re.compile(r"\b(?:food|eat\w*|cook\w*|recipes?|cuisine|dish(?:es)?|meals?|dinner|lunch|breakfast|"
                        r"snacks?|coffee|tea|spic\w*|chicken|pasta|rice|curry|ramen|pizza|biryani|dessert)\b",
                        re.IGNORECASE)),
    ("music", re.compile(r"\b(?:music|songs?|artists?|bands?|albums?|playlists?|genre|lo-?fi|jazz|rock|hip[- ]hop|"
                         r"spotify|listen\w*|singer|rapper)\b", re.IGNORECASE)),
    ("projects", re.compile(r"\b(?:project|paper|thesis|dissertation|research\w*|abstract|draft|building|working on|"
                            r"studying|learning|startup|app|prototype|deadline|submit\w*)\b", re.IGNORECASE)),
    ("routines", re.compile(r"\b(?:usually|often|every (?:day|morning|night|evening|week)|routine|habit|tends to|"
                            r"most active|on weekends|on weekdays)\b", re.IGNORECASE)),
    ("interests", re.compile(r"\b(?:likes?|loves?|enjoys?|prefers?|interested|(?:is|really|very) into|fan of|favou?rite|hobby|hobbies|"
                             r"curious|wants? to (?:learn|try))\b", re.IGNORECASE)),
]
_CATEGORY_SLOT = {"health": "health", "goal": "projects", "behavior": "routines", "preference": "interests",
                  "relationship": "people"}
# Moments, passing context and events are what happened, not who the user is.
_NOT_PROFILE_TYPES = ("moment",)       # short-lived facts ("finishing a draft") are still who you are now
_NOT_PROFILE_CATEGORIES = ("context", "event")


def slot_for(content: str, category: str = "", memory_type: str = "long") -> Optional[str]:
    """The profile slot a fact belongs to, or None when it isn't part of who the user is."""
    if memory_type in _NOT_PROFILE_TYPES or category in _NOT_PROFILE_CATEGORIES:
        return None
    text = (content or "").strip()
    about_user = bool(_ABOUT_USER.match(text)) or bool(re.match(_USER + r"\s*(?:birthday|workplace|office|home|job|date of birth)\b", text, re.I))
    for key, rule in _RULES:
        if BY_KEY[key].single and not about_user:
            continue                     # "User's sister lives in Denver" is about the sister, not your home
        if key == "name" and not about_user:
            continue
        if rule.search(text):
            return key
    return _CATEGORY_SLOT.get(category)


def replaces(new_content: str, old_content: str, key: str) -> bool:
    """Does a new value of a single-valued slot replace the old one? Names always do; a home, workplace or school
    only when the new fact names one (a capitalised place, "an apartment" is not a new city)."""
    if not BY_KEY.get(key, Slot("", "")).single or new_content.strip().lower() == old_content.strip().lower():
        return False
    if key in ("name", "birthday"):
        return True
    return bool(re.search(r"\b(?:in|to|at|for|from|near|as)\s+(?:the\s+)?[A-Z][\w&.-]+", new_content))


def profile(db: Session, include_private: bool = False) -> list[dict]:
    """Every slot with the active facts in it (most important first) and whether it's still empty."""
    from datetime import datetime

    from server.models.database import Fact
    now = datetime.utcnow()
    q = db.query(Fact).filter(Fact.is_active.is_(True), Fact.superseded_by.is_(None),
                              (Fact.expires_at == None) | (Fact.expires_at > now))   # noqa: E711
    if not include_private:
        q = q.filter(Fact.is_private.is_(False))
    filled: dict[str, list] = {s.key: [] for s in SLOTS}
    for f in q.all():
        key = slot_for(f.content, f.category, f.memory_type or "long")
        if key:
            filled[key].append(f)
    out = []
    for s in SLOTS:
        facts = sorted(filled[s.key], key=lambda f: ((f.importance or 0.5), (f.updated_at or f.created_at)),
                       reverse=True)
        out.append({"key": s.key, "label": s.label, "single": s.single, "facts": facts[:1] if s.single else facts})
    return out


def prompt_lines(db: Session, per_slot: int = 4) -> list[str]:
    """The profile as prompt lines: one line per filled slot, then what's not known yet."""
    lines, unknown = [], []
    for slot in profile(db):
        facts = slot["facts"][:per_slot]
        if facts:
            lines.append(f"{slot['label']}: " + "; ".join(f.content for f in facts))
        elif BY_KEY[slot["key"]].noticed:
            unknown.append(BY_KEY[slot["key"]].noticed)
    if unknown:
        lines.append("Not known yet: " + ", ".join(unknown) + ". If they mention one of these, that's worth "
                     "remembering; never ask questions just to fill it in.")
    return lines


_VERB_ES = re.compile(r"(?:s|sh|ch|x|z|o)$")


def _third(verb: str) -> str:
    low = verb.lower()
    irregular = {"are": "is", "have": "has", "do": "does", "were": "was", "'re": " is", "'ve": " has", "am": "is"}
    if low in irregular:
        return irregular[low]
    if low.endswith("y") and len(low) > 2 and low[-2] not in "aeiou":
        return verb[:-1] + "ies"
    return verb + ("es" if _VERB_ES.search(low) else "s")


_ADVERBS = r"(?:often|usually|always|never|sometimes|really|also|still|mostly|rarely|just|actually)"


def third_person(text: str) -> str:
    """A memory the user wrote in the Library ("I sleep with white noise", "You're allergic to cashews", "My sister
    is Maya") in the form memories are stored in ("User sleeps with white noise", "User's sister is Maya")."""
    t = " ".join((text or "").split()).rstrip()
    if re.match(r"^(?:the )?user\b", t, re.IGNORECASE):
        return t[0].upper() + t[1:]
    t = re.sub(r"^(?:my|your)\b", "User's", t, flags=re.IGNORECASE)
    t = re.sub(r"^(?:i'm|i am|you're|you are)\b", "User is", t, flags=re.IGNORECASE)
    t = re.sub(r"^(?:i've|you've)\b", "User has", t, flags=re.IGNORECASE)
    m = re.match(rf"^(?:i|you)\s+(?:({_ADVERBS})\s+)?([a-z']+)\b", t, re.IGNORECASE)
    if m:
        adv = f"{m.group(1)} " if m.group(1) else ""
        t = f"User {adv}{_third(m.group(2))}" + t[m.end():]
    head, rest = ("User's", t[6:]) if t.startswith("User's") else ("", t)
    t = head + re.sub(r"\b(?:my|your)\b", "their", rest, flags=re.IGNORECASE)
    t = re.sub(r"\b(?:me|myself)\b", "them", t, flags=re.IGNORECASE)
    return t[0].upper() + t[1:] if t else t
