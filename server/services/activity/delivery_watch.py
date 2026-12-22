"""Deliveries end when they arrive, not when a timer guesses: the order emails say so.

While an activity that looks like a delivery is in progress ("ordered a pizza, 35 minutes"), Gmail is checked
every few minutes for messages since the order: "delivered / has arrived / dropped off" ends the activity at
the email's time; "arriving at 7:40 pm" or "in 12 minutes" updates how long it should take. Nothing is
checked when no delivery is going on, and nothing at all when Gmail isn't connected. Every check is a read
of the user's mail, so each is audit-logged (provider, what was looked for, the outcome); write actions: none.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

ORDER_RE = re.compile(r"\b(?:order\w*|deliver\w*|pizza|takeout|take-out|doordash|uber ?eats|grubhub|instacart|"
                      r"postmates|swiggy|zomato|domino'?s|pizza hut|papa john'?s|package|parcel|amazon)\b", re.I)
SENDERS_RE = re.compile(r"doordash|uber|grubhub|instacart|postmates|domino|pizzahut|papajohns|amazon|swiggy|zomato|"
                        r"fedex|ups\.com|usps|dhl|chipotle|starbucks|panera|walmart|target", re.I)
DELIVERED_RE = re.compile(r"\b(?:delivered|has arrived|have arrived|is here|are here|dropped off|left at your|"
                          r"handed (?:it )?to you|enjoy your (?:meal|order|food))\b", re.I)
ETA_AT_RE = re.compile(r"\b(?:arriv\w*|deliver\w*|eta|expected|estimated)\b[^.]{0,40}?\b(?:at|by|around)\s+"
                       r"(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\.?", re.I)
ETA_IN_RE = re.compile(r"\b(?:in|within)\s+(\d{1,3})\s*(?:min|mins|minutes)\b", re.I)
QUERY = ('newer_than:1d (delivered OR "has arrived" OR "is here" OR "dropped off" OR "on its way" OR "on the way" '
         'OR arriving OR "out for delivery" OR "estimated arrival" OR "order confirmed")')
WATCH_FOR = timedelta(hours=8)          # an order older than this isn't on its way any more
_STOP = frozenset({"order", "ordered", "ordering", "delivery", "from", "with", "says", "minutes", "the", "app"})


def deliveries(db: Session, now: datetime | None = None) -> list:
    from server.services.activity.activity_tracker import Activity

    now = now or datetime.utcnow()
    return [a for a in db.query(Activity).filter(Activity.status == "in_progress").all()
            if a.started_at and now - a.started_at <= WATCH_FOR
            and ORDER_RE.search(f"{a.title or ''} {a.description or ''}")]


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) >= 4 and w not in _STOP}


def _naive_utc(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def apply(act, messages: list[dict], now: datetime) -> str | None:
    """Update one delivery from its emails (newest last wins). Returns what changed, or None."""
    from server.services.location.geo import user_tz

    about = _words(f"{act.title or ''} {act.description or ''}")
    change = None
    dated = []
    for m in messages:
        try:
            at = _naive_utc(parsedate_to_datetime(m.get("date") or ""))
        except (TypeError, ValueError):
            continue
        if at < act.started_at - timedelta(minutes=2):
            continue                                   # from before this order
        text = f"{m.get('subject') or ''} {m.get('snippet') or ''}"
        if not (SENDERS_RE.search(m.get("from") or "") or about & _words(f"{m.get('from') or ''} {text}")):
            continue                                   # someone else's email, not this order's
        dated.append((at, text, m))
    for at, text, m in sorted(dated, key=lambda x: x[0]):
        if DELIVERED_RE.search(text):
            act.status = "done"
            act.completed_at = at
            act.last_updated = now
            notes = list(act.progress_notes or [])
            notes.append({"note": f"Delivered (email: {(m.get('subject') or '')[:80]})", "ts": now.isoformat()})
            act.progress_notes = notes
            return "delivered"
        eta = None
        if (hit := ETA_AT_RE.search(text)):
            hour = int(hit.group(1)) % 12 + (12 if hit.group(3).lower() == "p" else 0)
            local = at.replace(tzinfo=timezone.utc).astimezone(user_tz())
            eta = _naive_utc(local.replace(hour=hour, minute=int(hit.group(2) or 0), second=0, microsecond=0))
            if eta < at - timedelta(hours=1):
                eta += timedelta(days=1)
        elif (hit := ETA_IN_RE.search(text)):
            eta = at + timedelta(minutes=int(hit.group(1)))
        if eta and eta > act.started_at:
            act.estimated_duration_minutes = max(1, round((eta - act.started_at).total_seconds() / 60))
            act.last_updated = now
            change = f"eta {eta:%H:%M} UTC"
    return change


async def check(db: Session, now: datetime | None = None) -> list[str]:
    """Look at the order emails for every delivery in progress. Returns what changed, for the log."""
    from server.plugins.definition import PluginError
    from server.plugins.manager import require_oauth_access
    from server.services.access.audit_log import record_audit

    now = now or datetime.utcnow()
    pending = deliveries(db, now)
    if not pending:
        return []
    try:
        require_oauth_access("gmail")
    except PluginError:
        return []                                      # Gmail not connected: the timers decide
    from server.plugins.gmail.client import gmail_request
    from server.services.workspace_integrations.base import WorkspaceIntegrationError

    try:
        data = (await gmail_request("search_messages", {"q": QUERY, "maxResults": 5})).data
    except WorkspaceIntegrationError as e:
        # Expired token, missing scope, rate limit: say which in the log, and leave the order to the timers.
        record_audit("delivery.gmail_check", tool="gmail", args={"query": QUERY, "activities": [a.id for a in pending]},
                     result=str(e)[:200], risk="low", status="error")
        logger.warning("Delivery check: Gmail read failed: %s", e)
        return []
    messages = data.get("messages") or []
    changes = []
    for act in pending:
        change = apply(act, messages, now)
        if change:
            changes.append(f"{act.title}: {change}")
    db.commit()
    record_audit("delivery.gmail_check", tool="gmail",
                 args={"query": QUERY, "activities": [a.id for a in pending], "messages": len(messages)},
                 result="; ".join(changes) or "no change", risk="low", status="ok")
    return changes
