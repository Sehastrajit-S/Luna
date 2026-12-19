"""The nightly self-audit: Luna reviews her own memory, fixes what she's sure about, and asks about the rest.

Rules only, no model call (it runs at night and must not wake the PC's model):

  Fixed automatically (confident):
    * junk     - requests saved as lasting facts ("User asked Luna to play music"), "felt neutral about…",
                 statements of the date or time
    * duplicates - two memories saying the same thing in the same slot: the fuller one stays
    * one-value slots holding two values (legacy): the newer one stays when it names a new place

  Put on the "Luna isn't sure" list (Fact.review = the reason), for you to confirm or forget in the Library:
    * an identity, health or people fact Luna inferred before she started checking those with you
    * a pattern about your mood ("feels sad on Wednesdays"): a guess from activity, not something you said
    * an inferred interest nobody has mentioned in over STALE_DAYS days

A memory you confirmed or told Luna yourself is never flagged. Each run's report is kept in
DATA_DIR/memory_audit.json and shown in the Library.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from server.config import DATA_DIR
from server.models.database import Fact

logger = logging.getLogger(__name__)

REPORT_PATH = DATA_DIR / "memory_audit.json"
STALE_DAYS = 60
_REQUEST = re.compile(r"^(?:the )?user (?:asked|requested|told|wanted|wants) luna\b|^(?:the )?user asked (?:me|for)\b",
                      re.IGNORECASE)
_NEUTRAL = re.compile(r"\bfelt (?:neutral|okay|fine|normal)\b|\bno (?:particular|strong) (?:feelings?|emotions?)\b",
                      re.IGNORECASE)
_MOOD = re.compile(r"\b(?:sad|happy|stressed|anxious|angry|lonely|depressed|tired|upset|low|down|moody|irritable)\b",
                   re.IGNORECASE)
_WORD = re.compile(r"[a-z0-9]{3,}")
_FILLER = frozenset("user users the and that this with from their they have has was were are for".split())

REASON_SENSITIVE = "Inferred from a conversation before Luna checked things like this with you. Is it right?"
REASON_MOOD = "A pattern Luna guessed from your activity, not something you said. Is it true?"
REASON_STALE = "Inferred, and nobody has mentioned it in over two months. Still true?"


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall((text or "").lower()) if w not in _FILLER}


def _same(a: str, b: str) -> bool:
    """Do two memories say the same thing? Nearly the same words, or one's words all inside the other's."""
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return False
    small, big = sorted((wa, wb), key=len)
    return len(wa & wb) / len(wa | wb) >= 0.8 or (len(small) >= 2 and small <= big)


def _retire(fact: Fact, by: Optional[Fact] = None) -> None:
    fact.is_active = False
    fact.review = None
    if by is not None:
        fact.superseded_by = by.id


def _trusted(f: Fact) -> bool:
    return f.trust == "confirmed" or f.source == "explicit"


def audit(db: Session, now: Optional[datetime] = None, save: bool = True) -> dict:
    """Run the audit over all memories in use. Returns (and saves) the report."""
    from server.services.memory_manager import profile as _profile
    from server.services.memory_manager.manager import is_clock_fact
    from server.services.memory_manager.trust import is_sensitive

    now = now or datetime.utcnow()
    report: dict = {"at": now.isoformat(timespec="seconds") + "Z", "retired": [], "merged": [], "flagged": [],
                    "checked": 0}
    active = (db.query(Fact).filter(Fact.is_active.is_(True), Fact.superseded_by.is_(None))
              .order_by(Fact.id).all())
    report["checked"] = len(active)
    alive = []
    # 1. Junk
    for f in active:
        lasting = (f.memory_type or "long") != "moment"
        if not _trusted(f) and ((lasting and _REQUEST.match(f.content)) or _NEUTRAL.search(f.content)
                                or is_clock_fact(f.content)):
            _retire(f)
            report["retired"].append(f.content)
        else:
            alive.append(f)
    # 2. Duplicates, slot by slot (or category when a fact has no slot). The keeper: told/confirmed first, then
    #    the fuller wording, then the most confirmed.
    groups: dict[str, list[Fact]] = {}
    for f in alive:
        if (f.memory_type or "long") == "moment":
            continue
        key = _profile.slot_for(f.content, f.category, f.memory_type or "long") or f"category:{f.category}"
        groups.setdefault(key, []).append(f)
    gone: set[int] = set()
    for key, facts in groups.items():
        ranked = sorted(facts, key=lambda f: (_trusted(f), len(_words(f.content)), f.confidence or 0, f.id), reverse=True)
        for i, keep in enumerate(ranked):
            if keep.id in gone:
                continue
            for other in ranked[i + 1:]:
                if other.id not in gone and _same(keep.content, other.content):
                    _retire(other, keep)
                    gone.add(other.id)
                    report["merged"].append({"kept": keep.content, "removed": other.content})
        # 3. A one-value slot with two values: the newer one stays when it names something new.
        slot = _profile.BY_KEY.get(key)
        if slot and slot.single:
            left = sorted((f for f in facts if f.id not in gone), key=lambda f: f.created_at or now, reverse=True)
            for old in left[1:]:
                if _profile.replaces(left[0].content, old.content, key) and not _trusted(old):
                    _retire(old, left[0])
                    gone.add(old.id)
                    report["merged"].append({"kept": left[0].content, "removed": old.content})
    # 4. Not sure: flag once, never what the user told or confirmed.
    for f in alive:
        if f.id in gone or _trusted(f) or f.review or (f.memory_type or "long") == "moment":
            continue
        reason = None
        if f.source == "pattern_mining" and _MOOD.search(f.content):
            reason = REASON_MOOD
        elif f.source in (None, "inferred") and is_sensitive(f.content, f.category):
            reason = REASON_SENSITIVE
        elif (f.source in (None, "inferred") and f.category == "preference"
              and (f.updated_at or f.created_at or now) < now - timedelta(days=STALE_DAYS)):
            reason = REASON_STALE
        if reason:
            f.review = reason
            report["flagged"].append({"id": f.id, "content": f.content, "reason": reason})
    db.commit()
    if report["retired"] or report["merged"] or report["flagged"]:
        logger.info("Memory audit: %d retired, %d merged, %d flagged for review",
                    len(report["retired"]), len(report["merged"]), len(report["flagged"]))
    if save:
        _save(report)
    return report


def _save(report: dict, path: Optional[Path] = None) -> None:
    path = path or REPORT_PATH
    try:
        path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as e:
        logger.warning("Could not save the memory audit report: %s", e)


def last_report(path: Optional[Path] = None) -> Optional[dict]:
    path = path or REPORT_PATH
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
