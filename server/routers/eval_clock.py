"""Eval-only routes (server/services/training/eval_clock.py): the simulated clock, and the 3 am consolidation on demand.

Registered only when the backend runs with LUNA_EVAL_MODE=1, on an eval data dir; a normal server has none
of these routes.
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from server.models.database import SessionLocal
from server.services.training import eval_clock

router = APIRouter(prefix="/api/eval", tags=["eval"])


class Advance(BaseModel):
    minutes: float = Field(..., gt=0, le=60 * 24 * 60)


@router.post("/advance")
async def advance(body: Advance):
    try:
        out = await asyncio.to_thread(eval_clock.advance, body.minutes)
    except RuntimeError as e:
        raise HTTPException(status_code=409, detail=str(e))
    # The minute job that reads the phone and the PC (away mode). The scheduler is off in evals (no reminders
    # or check-ins), but leaving the house by the phone is perception, not a nudge.
    from server.services.away import mode as away_mode

    changed = await asyncio.to_thread(away_mode.tick)
    return {**out, "away": changed} if isinstance(out, dict) else out


@router.get("/away")
async def away():
    from server.services.away import mode as away_mode

    return away_mode.status()


@router.get("/now")
async def now():
    return eval_clock.now()


@router.post("/consolidate")
async def consolidate():
    """What the 3 am job does: repeats become habits, yesterday becomes an episode, duplicates merge."""
    from server.services.memory_manager import MemoryManager

    db = SessionLocal()
    try:
        report = await MemoryManager(db).consolidate()
        return {"habits": report.get("habits"), "day": bool(report.get("day")), "merged": report.get("merged")}
    finally:
        db.close()
