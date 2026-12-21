"""Curating training data for the future unified Luna model (server/services/training/training_data.py).

GET  /api/training/stats                     counts per kind and status, approved vs the target
GET  /api/training/candidates?status=&kind=&q=&offset=&limit=
POST /api/training/{id}/review               {"status": "approved"|"rejected"|"pending", "answer": "<edited>"}
POST /api/training/{id}/suggest              a better answer drafted by the current model (not saved)
GET  /api/training/frame/{session}/{n}       a camera frame, for vision examples
POST /api/training/export                    approved examples → export/luna-sft.jsonl
"""
from __future__ import annotations

import asyncio
import re
from typing import Optional

import httpx
from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from server.services.training import training_data
from server.services.access.audit_log import record_audit

router = APIRouter(prefix="/api/training", tags=["training"])

_SLIM = ("id", "kind", "source", "at", "user", "answer", "edited", "score", "reasons", "status", "route",
         "history", "trace", "frame", "description", "wrong_answer", "correction", "next_signal", "pc", "clip_seconds")


@router.get("/stats")
async def stats():
    return await asyncio.to_thread(training_data.stats)


@router.get("/candidates")
async def list_candidates(status: str = "pending", kind: str = "", q: str = "", offset: int = 0, limit: int = 20,
                          sort: str = "score"):
    items = await asyncio.to_thread(training_data.candidates)
    items = [c for c in items if not c["duplicate"]]
    if status != "all":
        items = [c for c in items if c["status"] == status]
    if kind:
        items = [c for c in items if c["kind"] == kind or (kind == "chat" and c["kind"] == "trace")
                 or (kind == "vision" and c["kind"] == "video")]
    if q:
        needle = q.lower()
        items = [c for c in items if needle in c["user"].lower() or needle in (c.get("answer") or "").lower()]
    items.sort(key=(lambda c: -c["score"]) if sort == "score" else (lambda c: c.get("at") or ""), reverse=sort != "score")
    limit = max(1, min(limit, 100))
    return {"total": len(items), "items": [{k: c.get(k) for k in _SLIM} for c in items[offset:offset + limit]]}


class ReviewIn(BaseModel):
    status: str = Field(..., pattern="^(approved|rejected|pending)$")
    answer: Optional[str] = Field(None, max_length=8000)


@router.post("/{cid}/review")
async def review(cid: str, body: ReviewIn):
    if not re.fullmatch(r"[0-9a-f]{16}", cid):
        return JSONResponse({"error": "Unknown example."}, status_code=404)
    out = await asyncio.to_thread(training_data.review, cid, body.status, body.answer)
    record_audit("training.review", tool="training", args={"id": cid, "status": body.status, "edited": bool(body.answer)},
                 result=body.status, risk="low", status="ok")
    return out


@router.post("/{cid}/suggest")
async def suggest(cid: str):
    try:
        return {"answer": await training_data.suggest(cid)}
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except httpx.HTTPError:
        return JSONResponse({"error": "The model isn't answering right now."}, status_code=502)


@router.get("/frame/{session}/{n}")
async def frame(session: str, n: str):
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}", session) or not re.fullmatch(r"[0-9]{6}", n):
        return JSONResponse({"error": "Not found."}, status_code=404)
    path = training_data.DATASETS / session / "frames" / f"{n}.jpg"
    if not path.is_file():
        return JSONResponse({"error": "Not found."}, status_code=404)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/clip/{session}/{n}")
async def clip(session: str, n: str):
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}", session) or not re.fullmatch(r"[0-9]{6}", n):
        return JSONResponse({"error": "Not found."}, status_code=404)
    path = training_data.DATASETS / session / "clips" / f"{n}.webm"
    if not path.is_file():
        return JSONResponse({"error": "Not found."}, status_code=404)
    return FileResponse(path, media_type="video/webm", headers={"Cache-Control": "private, max-age=86400"})


@router.post("/export")
async def export():
    out = await asyncio.to_thread(training_data.export)
    record_audit("training.export", tool="training", args={}, result=f"{out['examples']} examples", risk="low", status="ok")
    return out
