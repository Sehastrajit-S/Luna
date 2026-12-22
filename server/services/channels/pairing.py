"""Pairing codes for people who message Luna on a channel.

An unknown sender gets a short code and nothing else: no model call. The owner
approves the code (in the Luna app, `luna pairing approve CODE`, or by sending
"approve CODE" from an owner account on any channel), and from then on that
sender gets their own guest agent (server/services/channels/agents.py).

State lives in DATA_DIR/channel_pairing.json:
  {"pending":  {"K7M2QX": {"key": "telegram:42", "display": "Bob", "created": 1733400000}},
   "approved": {"telegram:42": {"display": "Bob", "approved": 1733400300}}}
"""
from __future__ import annotations

import json
import logging
import re
import secrets
import threading
import time
from typing import Any

from server.config import DATA_DIR

logger = logging.getLogger("luna.channel_pairing")

PAIRING_FILE = DATA_DIR / "channel_pairing.json"
CODE_TTL_SECONDS = 60 * 60
MAX_PENDING = 50
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"      # no 0/O, 1/I/L
_CODE_RE = re.compile(r"^[A-Z0-9]{6}$")
_lock = threading.Lock()


class PairingError(ValueError):
    pass


def sender_key(channel: str, user_id: str | int) -> str:
    return f"{channel}:{user_id}".lower()


def _load() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(PAIRING_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    pending = data.get("pending") if isinstance(data.get("pending"), dict) else {}
    approved = data.get("approved") if isinstance(data.get("approved"), dict) else {}
    now = time.time()
    pending = {c: p for c, p in pending.items() if now - float(p.get("created", 0)) < CODE_TTL_SECONDS}
    return {"pending": pending, "approved": approved}


def _save(data: dict) -> None:
    PAIRING_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PAIRING_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(PAIRING_FILE)


def is_approved(channel: str, user_id: str | int) -> bool:
    return sender_key(channel, user_id) in _load()["approved"]


def request_code(channel: str, user_id: str | int, display: str) -> str:
    """The sender's pairing code: the same one while it is still valid, else a new one."""
    key = sender_key(channel, user_id)
    with _lock:
        data = _load()
        for code, entry in data["pending"].items():
            if entry.get("key") == key:
                return code
        code = "".join(secrets.choice(_ALPHABET) for _ in range(6))
        data["pending"][code] = {"key": key, "display": (display or key)[:80], "created": time.time()}
        if len(data["pending"]) > MAX_PENDING:          # a flood of strangers can't grow the file
            oldest = sorted(data["pending"], key=lambda c: data["pending"][c]["created"])
            for stale in oldest[: len(data["pending"]) - MAX_PENDING]:
                data["pending"].pop(stale)
        _save(data)
    logger.info("Pairing code %s issued to %s (%s)", code, key, display)
    return code


def approve(code: str) -> dict[str, Any]:
    code = (code or "").strip().upper()
    if not _CODE_RE.match(code):
        raise PairingError("A pairing code is 6 letters and digits.")
    with _lock:
        data = _load()
        entry = data["pending"].pop(code, None)
        if entry is None:
            raise PairingError(f"No pending request with code {code}. Codes expire after an hour.")
        data["approved"][entry["key"]] = {"display": entry.get("display", ""), "approved": time.time()}
        _save(data)
    _audit("approve", entry["key"])
    return {"key": entry["key"], "display": entry.get("display", "")}


def deny(code: str) -> bool:
    code = (code or "").strip().upper()
    with _lock:
        data = _load()
        entry = data["pending"].pop(code, None)
        if entry is not None:
            _save(data)
    if entry is not None:
        _audit("deny", entry["key"])
    return entry is not None


def revoke(key: str) -> bool:
    """Remove an approved sender and delete their guest agent's history and notes."""
    key = (key or "").strip().lower()
    with _lock:
        data = _load()
        removed = data["approved"].pop(key, None) is not None
        if removed:
            _save(data)
    if removed:
        from server.services.channels import agents as channel_agents
        channel_agents.forget(key)
        _audit("revoke", key)
    return removed


def status() -> dict[str, list[dict[str, Any]]]:
    data = _load()
    return {
        "pending": [{"code": c, **p} for c, p in sorted(data["pending"].items(), key=lambda i: i[1]["created"])],
        "approved": [{"key": k, **v} for k, v in sorted(data["approved"].items())],
    }


def code_reply(code: str) -> str:
    return (f"This is a private assistant. To ask for access, send this code to its owner: {code}\n"
            "It expires in an hour.")


_OWNER_COMMAND = re.compile(r"^/?(approve|deny)\s+([A-Za-z0-9]{6})\s*$", re.IGNORECASE)


def owner_command(text: str) -> str | None:
    """'approve K7M2QX' / 'deny K7M2QX' from the owner on any channel. None when it isn't one."""
    match = _OWNER_COMMAND.match((text or "").strip())
    if not match:
        return None
    action, code = match.group(1).lower(), match.group(2)
    if action == "deny":
        return f"Denied {code.upper()}." if deny(code) else f"No pending request with code {code.upper()}."
    try:
        entry = approve(code)
    except PairingError as e:
        return str(e)
    return f"Approved {entry['display'] or entry['key']}. They now have their own guest agent."


def _audit(action: str, key: str) -> None:
    try:
        from server.services.access.audit_log import record_audit
        record_audit("channel_pairing", tool=action, args={"sender": key})
    except Exception as e:      # the audit log must never block an approval
        logger.warning("Could not audit pairing %s for %s: %s", action, key, e)


def main(argv: list[str]) -> int:
    """luna pairing [list | approve CODE | deny CODE | remove channel:id]"""
    action = (argv[0] if argv else "list").lower()
    arg = argv[1] if len(argv) > 1 else ""
    if action == "list":
        data = status()
        print("Waiting for approval:" if data["pending"] else "No pairing requests waiting.")
        for p in data["pending"]:
            print(f"  {p['code']}  {p['display']}  ({p['key']})")
        print("Approved guests:" if data["approved"] else "No approved guests.")
        for g in data["approved"]:
            print(f"  {g['key']}  {g.get('display', '')}")
        return 0
    if action in ("approve", "deny", "remove") and not arg:
        print(f"Usage: luna pairing {action} <{'channel:id' if action == 'remove' else 'code'}>")
        return 2
    if action == "approve":
        try:
            entry = approve(arg)
        except PairingError as e:
            print(e)
            return 1
        print(f"Approved {entry['display'] or entry['key']}.")
        return 0
    if action == "deny":
        found = deny(arg)
        print("Denied." if found else "No pending request with that code.")
        return 0 if found else 1
    if action == "remove":
        found = revoke(arg)
        print("Removed, and deleted their history and notes." if found else "No approved guest with that key.")
        return 0 if found else 1
    print("Usage: luna pairing [list | approve CODE | deny CODE | remove channel:id]")
    return 2


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
