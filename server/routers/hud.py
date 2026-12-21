"""The pages either side of the orb (voice-only screen), for the phone.

GET  /api/hud/glance                  today at a glance (left page); ?fresh=1 skips the 1-minute cache
GET  /api/hud/missions                missions, newest first
POST /api/hud/missions                {"goal"}: start one (runs in the background)
POST /api/hud/missions/{id}/cancel
GET  /api/hud/lab                     self-fix tickets, open work, pull requests
POST /api/hud/lab/{ref}/move          {"status": "Approved" | "Ready for fix" | "Won't fix"}
POST /api/hud/lab/request             {"text"}: ask Claude Code for a change (files a Ready for fix ticket)
GET  /api/hud/systems                 server, PC/Ollama, containers, network, Luna
POST /api/hud/systems/wake-ollama
GET  /api/hud/recipes                 {"recipes": [...], "active": recipe | null}, newest first
GET  /api/hud/recipes/active          the recipe being cooked (for the orb's cooking card), or null
POST /api/hud/recipes                 {"request", "notes"?, "url"?}: find it on a recipe site (Luna writes it only if
                                      none has it), save it and start cooking it. Each recipe has "source" and "alternatives"
POST /api/hud/recipes/{id}/source     {"url"}: switch to another site's version (one of its alternatives)
POST /api/hud/recipes/{id}/cook       {"step"?}: cook this one (pauses any other)
POST /api/hud/recipes/{id}/step       {"action": "next" | "back" | "goto" | "finish" | "pause", "step"?}
POST /api/hud/recipes/{id}/ingredient {"index", "done"?}: tick an ingredient off
POST /api/hud/recipes/{id}/timer      {"minutes"?} start (default: the step's own minutes) | {"cancel": true}
DELETE /api/hud/recipes/{id}

Risky steps in a mission are approved with the chat's POST /api/chat/confirm/{confirm_id}.
Errors: {"detail": {"kind", "message"}}.
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from server.models.database import get_db
from server.services.hud import glance as glance_svc
from server.services.hud import lab as lab_svc
from server.services.hud import missions as missions_svc
from server.services.hud import recipes as recipes_svc
from server.services.hud import systems as systems_svc

router = APIRouter(prefix="/api/hud", tags=["hud"])


def _bad(message: str, code: int = 400) -> HTTPException:
    return HTTPException(code, {"kind": "invalid", "message": message})


@router.get("/glance")
async def glance(fresh: bool = False, db: Session = Depends(get_db)):
    return await glance_svc.glance(db, fresh=fresh)


@router.get("/missions")
def missions():
    return {"missions": missions_svc.list_missions()}


@router.post("/missions")
async def start_mission(payload: dict = Body(default={})):
    try:
        return missions_svc.start(str(payload.get("goal", "")))
    except ValueError as exc:
        raise _bad(str(exc)) from None


@router.post("/missions/{mission_id}/cancel")
def cancel_mission(mission_id: str):
    if not missions_svc.cancel(mission_id):
        raise _bad("That mission isn't running.", 404)
    return {"ok": True}


@router.get("/lab")
async def lab():
    return await lab_svc.lab()


@router.post("/lab/{ref}/move")
async def lab_move(ref: int, payload: dict = Body(default={})):
    from server.services.work_integrations import taiga
    try:
        return await lab_svc.move(ref, str(payload.get("status", "")))
    except ValueError as exc:
        raise _bad(str(exc)) from None
    except taiga.TaigaError as exc:
        raise HTTPException(502, {"kind": "taiga", "message": str(exc)}) from None


@router.post("/lab/request")
async def lab_request(payload: dict = Body(default={})):
    from server.services.work_integrations import taiga
    try:
        return await lab_svc.ask_claude_code(str(payload.get("text", "")))
    except ValueError as exc:
        raise _bad(str(exc)) from None
    except taiga.TaigaError as exc:
        raise HTTPException(502, {"kind": "taiga", "message": str(exc)}) from None


@router.get("/systems")
async def systems():
    return await systems_svc.systems()


@router.post("/systems/wake-ollama")
async def wake_ollama():
    return await systems_svc.wake_ollama()


# ── Recipes ───────────────────────────────────────────────────────────────
@router.get("/recipes")
def recipes():
    return {"recipes": recipes_svc.list_recipes(), "active": recipes_svc.active()}


@router.get("/recipes/active")
def recipe_active():
    return {"active": recipes_svc.active()}


@router.post("/recipes")
async def recipe_create(payload: dict = Body(default={})):
    try:
        return await recipes_svc.create(str(payload.get("request", "")), str(payload.get("notes", "")),
                                        url=str(payload.get("url", "")))
    except ValueError as exc:
        raise _bad(str(exc)) from None


@router.post("/recipes/{rid}/source")
async def recipe_source(rid: str, payload: dict = Body(default={})):
    url = str(payload.get("url", ""))
    if not url.startswith(("http://", "https://")):
        raise _bad("Give the recipe page's link.")
    try:
        return await recipes_svc.switch_source(rid, url)
    except KeyError:
        raise _bad("That recipe is gone.", 404) from None
    except ValueError as exc:
        raise _bad(str(exc)) from None


def _recipe_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except KeyError:
        raise _bad("That recipe is gone.", 404) from None
    except (ValueError, IndexError, TypeError) as exc:
        raise _bad(str(exc)) from None


@router.post("/recipes/{rid}/cook")
def recipe_cook(rid: str, payload: dict = Body(default={})):
    step = payload.get("step")
    return _recipe_call(recipes_svc.cook, rid, int(step) - 1 if step else None)


@router.post("/recipes/{rid}/step")
def recipe_step(rid: str, payload: dict = Body(default={})):
    return _recipe_call(recipes_svc.move, rid, str(payload.get("action", "")), payload.get("step"))


@router.post("/recipes/{rid}/ingredient")
def recipe_ingredient(rid: str, payload: dict = Body(default={})):
    return _recipe_call(recipes_svc.tick_ingredient, rid, int(payload.get("index", -1)), payload.get("done"))


@router.post("/recipes/{rid}/timer")
def recipe_timer(rid: str, payload: dict = Body(default={})):
    if payload.get("cancel"):
        return _recipe_call(recipes_svc.timer, rid, cancel=True)
    return _recipe_call(recipes_svc.timer, rid, float(payload.get("minutes") or 0) or None)


@router.delete("/recipes/{rid}")
def recipe_delete(rid: str):
    recipes_svc.delete(rid)
    return {"ok": True}
