"""Training data for the future unified Luna model: collected automatically, scored, curated by the user.

Nothing here trains anything. It turns what Luna already does into review candidates, and what the user approves
into one training file for a single model that does everything (chat, tools, vision), when that day comes.

Sources (all local):
  trace       every chat turn from now on: recent conversation, the user's words, each tool call with its
              arguments and result, and the answer (record_trace, called by the chat pipeline)
  chat        older turns from the database (user → answer, with the turns before it), for turns without a trace
  correction  "that's wrong" followed by a better answer: the question paired with the answer that fixed it
  vision      camera frames the dataset recorder described (summary, objects, question/answer pairs)

Every candidate gets an automatic quality score with its reasons (corrected next turn, a tool failed, a stray
marker, thanked…). The user approves, edits or rejects; only approved examples are exported.

Files: DATA_DIR/training/traces-YYYY-MM.jsonl, review.json (decisions), export/luna-sft.jsonl.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from server.config import DATA_DIR
from server.services.llm import targets as llm_targets

logger = logging.getLogger(__name__)

ROOT = DATA_DIR / "training"
DATASETS = DATA_DIR / "datasets"
REVIEW_PATH = ROOT / "review.json"
EXPORT_DIR = ROOT / "export"
HISTORY_TURNS = 6
CLIP = 1500
TARGET = 2000                      # approved examples before a first real training run makes sense
AUTO_LOW = 0.25                    # below this a candidate is hidden as "auto-rejected" (still reviewable)
_lock = threading.Lock()
_cache: dict = {"at": 0.0, "items": []}
CACHE_SECONDS = 60

APP_SUFFIXES = ("\n\n[Background from the live camera", "\n\n[Asked through the live camera", "\n\n[Live camera mode",
                "\n\n[Deskspace:", "\n\n[On screen in voice mode")
_CITATION_RE = re.compile(r"\s*\((?:vision-\d+\.jpe?g)[^)]*\)")
_CARDS_RE = re.compile(r"<!--luna-cards:.*?-->", re.S)
_MARKER_RE = re.compile(r"\[(?:SEARCH|BROWSE|WEB_SEARCH|WEB_RESEARCH)[^\]]*\]")   # made-up or unhandled commands
_FAIL_RE = re.compile(r"\b(?:couldn[’']?t|can[’']?t|cannot|unable to|isn[’']?t answering|failed|error|not sure|"
                      r"don[’']?t have access|something went wrong|try again|please provide more details)\b", re.I)
_HALLUCINATION_HINT_RE = re.compile(r"\b(?:dentist|appointment|meeting)\b", re.I)   # judged against the tool trace


# ── Cleaning ─────────────────────────────────────────────────────────────────

def clean_user(text: str) -> str:
    text = text or ""
    cut = min((i for i in (text.find(m) for m in APP_SUFFIXES) if i >= 0), default=-1)
    return (text[:cut] if cut >= 0 else text).strip()


def clean_reply(text: str) -> str:
    text = _CARDS_RE.sub("", text or "")
    text = _CITATION_RE.sub("", text)
    text = re.sub(r"\[(?:SILENT:?|AWAY)\]", "", text)      # control markers the app acts on, not words
    return re.sub(r"[ 	]{2,}", " ", text).strip()


def _clip(text: str, n: int = CLIP) -> str:
    text = str(text or "")
    return text if len(text) <= n else text[:n] + "…"


def _id(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


# ── Capture (from now on) ────────────────────────────────────────────────────

def _trace_path(now: datetime) -> Path:
    return ROOT / f"traces-{now:%Y-%m}.jsonl"


def _pc_now() -> dict | None:
    """What was on the PC when the user asked: the app in front, its window title, whether they were using it."""
    try:
        from server.services.training import dataset_recorder

        pc = dataset_recorder.pc_state()
    except Exception:          # noqa: BLE001
        return None
    if not pc:
        return None
    return {"app": pc.get("app"), "title": _clip(pc.get("title") or "", 200),
            "idle_seconds": pc.get("idle_seconds"), "call": bool(pc.get("call"))}


def record_trace(ctx, assistant_message_id: int | None) -> None:
    """One full turn, for training: called by the chat pipeline after the answer is saved (never temporary chats)."""
    if getattr(ctx, "temporary", False) or getattr(ctx, "is_business", False):
        return
    now = datetime.now(timezone.utc)
    history = [{"role": m.get("role"), "content": _clip(clean_user(m.get("content", "")) if m.get("role") == "user"
                                                       else clean_reply(m.get("content", "")), 800)}
               for m in (getattr(ctx, "history", None) or [])[-HISTORY_TURNS:] if m.get("role") in ("user", "assistant")]
    record = {
        "at": now.isoformat(timespec="seconds"),
        "conversation_id": getattr(ctx.conv, "id", None),
        "assistant_message_id": assistant_message_id,
        "user": clean_user(ctx.user_message),
        "history": history,
        "route": getattr(ctx, "route", "") or "",
        "trace": [{**t, "result": _clip(t.get("result", ""))} for t in (getattr(ctx, "tool_trace", None) or [])],
        "tools": list(getattr(ctx, "tools_used", None) or []),
        "tool_errors": int(getattr(ctx, "tool_errors", 0) or 0),
        "answer": clean_reply(ctx.full_response),
        "attachments": len(getattr(ctx, "attachment_ids", None) or []),
        "voice": bool(getattr(ctx, "voice", False)),
        "pc": _pc_now(),
    }
    try:
        ROOT.mkdir(parents=True, exist_ok=True)
        with _lock, _trace_path(now).open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as e:
        logger.warning("Training trace write failed: %s", e)


# ── Scoring ──────────────────────────────────────────────────────────────────

def score(c: dict) -> tuple[float, list[str]]:
    """0..1 and the reasons. Cheap signals only; the user's review is the real judge."""
    reasons: list[str] = []
    if c["kind"] == "video":
        d = c.get("description") or {}
        steps = len(d.get("actions") or [])
        return (round(min(1.0, 0.55 + 0.07 * steps), 2), [f"{steps} actions"]) if d.get("summary") else (0.1, ["no summary"])
    if c["kind"] == "vision":
        d = c.get("description") or {}
        if not d.get("summary"):
            return 0.05, ["no description"]
        s = 0.55 + min(0.25, 0.04 * len(d.get("objects") or [])) + min(0.15, 0.05 * len(d.get("qa") or []))
        reasons.append(f"{len(d.get('objects') or [])} objects, {len(d.get('qa') or [])} Q&A")
        return round(min(1.0, s), 2), reasons
    user, answer = c.get("user", ""), c.get("answer", "")
    if len(user) < 2 or not answer:
        return 0.0, ["empty"]
    s = 0.6
    if c["kind"] == "correction":
        s += 0.1
        reasons.append("answer after a correction: check it's right")
    nxt = c.get("next_signal")
    if nxt == "correction":
        s -= 0.5
        reasons.append("you corrected it next")
    elif nxt == "repeat":
        s -= 0.4
        reasons.append("you asked again")
    elif nxt == "positive":
        s += 0.25
        reasons.append("you thanked it")
    if _MARKER_RE.search(answer):
        s -= 0.4
        reasons.append("stray command marker")
    if _FAIL_RE.search(answer):
        s -= 0.25
        reasons.append("says it couldn't")
    trace = c.get("trace") or []
    if c.get("tool_errors") or any(t.get("error") for t in trace):
        s -= 0.2
        reasons.append("a tool failed")
    elif trace:
        s += 0.15
        reasons.append(f"used {', '.join(dict.fromkeys(t['tool'] for t in trace))}")
    if _HALLUCINATION_HINT_RE.search(answer) and not trace:
        s -= 0.3
        reasons.append("mentions appointments with no tool looked at")
    route = c.get("route") or ""
    if route.startswith("shortcut:"):
        s += 0.1
        reasons.append(f"answered exactly ({route.split(':', 1)[1]})")
    elif route == "small_talk":
        s -= 0.15
        reasons.append("canned small talk")
    if len(answer) > 1800:
        s -= 0.1
        reasons.append("very long")
    return round(max(0.0, min(1.0, s)), 2), reasons


# ── Building candidates ──────────────────────────────────────────────────────

def _traces() -> list[dict]:
    out = []
    for path in sorted(ROOT.glob("traces-*.jsonl")):
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    out.append(json.loads(line))
        except (OSError, ValueError):
            continue
    return out


def _signal(next_user: str | None, user: str) -> str | None:
    if not next_user:
        return None
    from server.services.training.decision_log import feedback_signal

    if clean_user(next_user).strip().lower() == user.strip().lower():
        return "repeat"
    return feedback_signal(clean_user(next_user))


def _from_database(traced: set[int]) -> list[dict]:
    from server.models.database import Conversation, Message, SessionLocal

    out: list[dict] = []
    db = SessionLocal()
    try:
        convs = [c.id for c in db.query(Conversation.id).filter(Conversation.temporary == False)]  # noqa: E712
        for cid in convs:
            msgs = [(m.id, m.role, m.content, m.created_at) for m in
                    db.query(Message).filter(Message.conversation_id == cid).order_by(Message.id)]
            for i, (mid, role, content, at) in enumerate(msgs):
                if role != "user":
                    continue
                reply = next(((j, m) for j, m in enumerate(msgs[i + 1:], i + 1) if m[1] == "assistant"), None)
                if not reply:
                    continue
                j, (aid, _, answer, _) = reply
                next_user = next((m[2] for m in msgs[j + 1:] if m[1] == "user"), None)
                user = clean_user(content)
                history = [{"role": r, "content": _clip(clean_user(c) if r == "user" else clean_reply(c), 800)}
                           for _, r, c, _ in msgs[max(0, i - HISTORY_TURNS):i] if r in ("user", "assistant")]
                base = {"user": user, "history": history, "at": at.isoformat() if at else "", "conversation_id": cid}
                sig = _signal(next_user, user)
                if aid not in traced:
                    out.append({**base, "id": _id("m", aid), "kind": "chat", "source": f"chat #{cid}",
                                "answer": clean_reply(answer), "next_signal": sig, "assistant_message_id": aid})
                # A correction: the question before it, answered by the reply that came after the correction.
                if sig == "correction":
                    k = next((n for n, m in enumerate(msgs[j + 1:], j + 1) if m[1] == "user"), None)
                    fixed = next((m for m in msgs[k + 1:] if m[1] == "assistant"), None) if k is not None else None
                    if fixed:
                        out.append({**base, "id": _id("c", fixed[0]), "kind": "correction", "source": f"chat #{cid}",
                                    "answer": clean_reply(fixed[2]), "wrong_answer": clean_reply(answer),
                                    "correction": clean_user(msgs[k][2]), "assistant_message_id": fixed[0]})
    finally:
        db.close()
    return out


def _from_traces() -> list[dict]:
    out = []
    traces = _traces()
    for n, t in enumerate(traces):
        nxt = next((x for x in traces[n + 1:] if x.get("conversation_id") == t.get("conversation_id")), None)
        out.append({"id": _id("t", t.get("assistant_message_id") or t.get("at")), "kind": "trace",
                    "source": f"chat #{t.get('conversation_id')}", "at": t.get("at", ""), "user": t.get("user", ""),
                    "history": t.get("history") or [], "route": t.get("route", ""), "trace": t.get("trace") or [],
                    "tool_errors": t.get("tool_errors", 0), "answer": t.get("answer", ""),
                    "next_signal": _signal(nxt.get("user") if nxt else None, t.get("user", "")),
                    "assistant_message_id": t.get("assistant_message_id"), "pc": t.get("pc")})
    return out


def _from_vision() -> list[dict]:
    out = []
    for rec in sorted(DATASETS.glob("*/records/*.json")):
        try:
            data = json.loads(rec.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        desc = data.get("description") or {}
        if not isinstance(desc, dict) or desc.get("skipped_busy"):
            continue
        session, n = rec.parent.parent.name, rec.stem
        frame = rec.parent.parent / "frames" / f"{n}.jpg"
        if not frame.exists():
            continue
        video = desc.get("video") or {}
        clip = (data.get("clip") or {}).get("file")
        if clip and (rec.parent.parent / clip).exists() and (video.get("summary") or video.get("actions")):
            steps = video.get("actions") or []
            numbered = "\n".join(f"{i + 1}. {a}" for i, a in enumerate(steps))
            answer = (video.get("summary") or "") + ("\n" + numbered if steps else "")
            out.append({"id": _id("clip", session, n), "kind": "video", "source": f"camera {session}", "at": data.get("at", ""),
                        "frame": f"{session}/{n}", "clip_seconds": (data.get("clip") or {}).get("seconds"),
                        "description": {"actions": steps, "summary": video.get("summary"), "objects_used": video.get("objects_used")},
                        "user": "What did the person do in this clip?", "answer": answer.strip()})
        out.append({"id": _id("v", session, n), "kind": "vision", "source": f"camera {session}", "at": data.get("at", ""),
                    "frame": f"{session}/{n}", "description": {k: desc.get(k) for k in ("summary", "activity", "objects", "relations", "qa")},
                    "user": "Describe what you see.", "answer": desc.get("summary") or ""})
    return out


def candidates(force: bool = False) -> list[dict]:
    """Every candidate with its score and review status (cached for a minute)."""
    with _lock:
        if not force and time.time() - _cache["at"] < CACHE_SECONDS and _cache["items"]:
            items = _cache["items"]
        else:
            items = None
    if items is None:
        traced_list = _from_traces()
        traced = {t["assistant_message_id"] for t in traced_list if t.get("assistant_message_id")}
        items = traced_list + _from_database(traced) + _from_vision()
        for c in items:
            c["score"], c["reasons"] = score(c)
        # Duplicates: the same words asked again — keep the best one.
        best: dict[tuple, dict] = {}
        for c in items:
            key = (c["kind"] if c["kind"] != "trace" else "chat", c["user"].strip().lower(), c.get("frame"))
            if key not in best or c["score"] > best[key]["score"]:
                best[key] = c
        keep = {id(c) for c in best.values()}
        for c in items:
            c["duplicate"] = id(c) not in keep
        with _lock:
            _cache.update(at=time.time(), items=items)
    review = _load_review()
    out = []
    for c in items:
        r = review.get(c["id"]) or {}
        status = r.get("status") or ("auto_low" if c["score"] < AUTO_LOW else "pending")
        out.append({**c, "status": status, "edited": r.get("answer"), "reviewed_at": r.get("at")})
    return out


# ── Review ───────────────────────────────────────────────────────────────────

def _load_review() -> dict:
    try:
        return json.loads(REVIEW_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def review(cid: str, status: str, answer: str | None = None) -> dict:
    if status not in ("approved", "rejected", "pending"):
        raise ValueError("status must be approved, rejected or pending")
    with _lock:
        data = _load_review()
        if status == "pending":
            data.pop(cid, None)
        else:
            entry = {"status": status, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            if answer is not None and answer.strip():
                entry["answer"] = answer.strip()
            data[cid] = entry
        ROOT.mkdir(parents=True, exist_ok=True)
        tmp = REVIEW_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(REVIEW_PATH)
    return data.get(cid, {"status": "pending"})


def stats() -> dict:
    items = [c for c in candidates() if not c["duplicate"]]
    by_kind: dict[str, dict] = {}
    for c in items:
        k = by_kind.setdefault(c["kind"], {"pending": 0, "approved": 0, "rejected": 0, "auto_low": 0})
        k[c["status"]] = k.get(c["status"], 0) + 1
    approved = sum(k["approved"] for k in by_kind.values())
    return {"by_kind": by_kind, "approved": approved, "target": TARGET, "total": len(items),
            "pending": sum(k["pending"] for k in by_kind.values())}


# ── A better answer, drafted by the current model for the user to check ──────

SUGGEST_PROMPT = """You are improving one training example for Luna, a personal assistant like JARVIS: warm, direct, brief.
Write the best possible reply to the user's last message.
Rules: use only facts from the conversation and the tool results below — never invent appointments, places, numbers
or events; if the tools didn't give the answer, say so plainly in one sentence; one to three short sentences unless the
question needs more; no markdown headings, no stray [MARKERS].
Reply with the improved answer only."""


async def suggest(cid: str) -> str:
    import httpx

    from server.config import settings

    c = next((x for x in candidates() if x["id"] == cid), None)
    if not c or c["kind"] in ("vision", "video"):
        raise ValueError("Only chat examples can get a suggested answer.")
    parts = []
    for m in c.get("history") or []:
        parts.append(f"{m['role'].upper()}: {m['content']}")
    parts.append(f"USER: {c['user']}")
    for t in c.get("trace") or []:
        parts.append(f"TOOL {t['tool']}({json.dumps(t.get('args'), ensure_ascii=False)[:300]}) → {t.get('result', '')[:900]}")
    parts.append(f"ORIGINAL ANSWER: {c.get('edited') or c['answer']}")
    if c.get("reasons"):
        parts.append("PROBLEMS NOTED: " + "; ".join(c["reasons"]))
    async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=5.0)) as client:
        r = await client.post(f"{llm_targets.ollama_base_url()}/api/chat", json={
            "model": llm_targets.ollama_model(), "stream": False, "keep_alive": "10m", "think": False,
            "options": {"temperature": 0.3, "num_ctx": settings.llm_context_window, "num_predict": 400},
            "messages": [{"role": "system", "content": SUGGEST_PROMPT}, {"role": "user", "content": "\n\n".join(parts)}]})
        r.raise_for_status()
        text = (r.json().get("message") or {}).get("content", "")
    return clean_reply(re.sub(r"<think>.*?</think>", "", text, flags=re.S)).strip()


# ── Export: approved examples → one training file ────────────────────────────

SYSTEM = "You are Luna, a personal AI assistant like JARVIS: warm, direct, and brief. Use tools when they help."


def to_example(c: dict) -> list[dict]:
    """Chat-format training examples (tool calls included) for one approved candidate."""
    answer = c.get("edited") or c["answer"]
    if c["kind"] == "video":
        session, n = c["frame"].split("/")
        return [{"messages": [{"role": "user", "content": [{"type": "video", "video": f"datasets/{session}/clips/{n}.webm"},
                                                           {"type": "text", "text": "What did the person do in this clip?"}]},
                              {"role": "assistant", "content": answer}]}]
    if c["kind"] == "vision":
        d = c.get("description") or {}
        image = f"datasets/{c['frame'].split('/')[0]}/frames/{c['frame'].split('/')[1]}.jpg"
        examples = [{"messages": [{"role": "user", "content": [{"type": "image", "image": image},
                                                               {"type": "text", "text": "Describe what you see."}]},
                                  {"role": "assistant", "content": answer}]}]
        for qa in d.get("qa") or []:
            examples.append({"messages": [{"role": "user", "content": [{"type": "image", "image": image},
                                                                       {"type": "text", "text": qa["q"]}]},
                                          {"role": "assistant", "content": qa["a"]}]})
        return examples
    system = SYSTEM
    pc = c.get("pc") or {}
    if pc.get("app"):
        system += f"\nOn the user's PC right now: {pc['app']}" + (f" — {pc['title']}" if pc.get("title") else "") + (
            " (in a call)" if pc.get("call") else "")
    messages = [{"role": "system", "content": system}, *(c.get("history") or []), {"role": "user", "content": c["user"]}]
    for n, t in enumerate(c.get("trace") or []):
        call_id = f"call_{n}"
        messages.append({"role": "assistant", "content": "",
                         "tool_calls": [{"id": call_id, "type": "function",
                                         "function": {"name": t["tool"], "arguments": json.dumps(t.get("args") or {}, ensure_ascii=False)}}]})
        messages.append({"role": "tool", "tool_call_id": call_id, "name": t["tool"], "content": t.get("result", "")})
    messages.append({"role": "assistant", "content": answer})
    return [{"messages": messages}]


def export() -> dict:
    approved = [c for c in candidates(force=True) if c["status"] == "approved"]
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = EXPORT_DIR / "luna-sft.jsonl"
    n = 0
    with path.open("w", encoding="utf-8") as f:
        for c in approved:
            for ex in to_example(c):
                f.write(json.dumps(ex, ensure_ascii=False) + "\n")
                n += 1
    return {"path": str(path), "examples": n, "approved": len(approved)}
