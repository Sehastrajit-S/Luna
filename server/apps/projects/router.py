"""Projects and roadmaps (screens of the Tasks app).

GET    /api/projects                       every project: milestones → tasks → subtasks (any depth)
POST   /api/projects                       {title, icon, deadline}
PUT    /api/projects/{id}                  the whole project; its "rev" must be the current one, else 409
DELETE /api/projects/{id}
POST   /api/projects/import                a Progress server's address, or its exported project list
GET    /api/roadmaps                       the lists and what's done
GET    /api/roadmaps/state                 only what's done
PUT    /api/roadmaps/{map}/{item}          {"done": true|false}
PUT    /api/roadmaps/leetcode              {"username": "..."}; "" disconnects
POST   /api/roadmaps/leetcode/sync         check now
POST   /api/roadmaps/leetcode/import       {"solved": [problem slugs]}
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy.orm import Session

from server.apps.projects import roadmaps, store
from server.core.time_utils import to_utc_naive
from server.models.database import Task, get_db

router = APIRouter(prefix="/api", tags=["projects"])
MAX_IMPORT = 5 * 1024 * 1024
Day = Optional[str]


def _day(v):
    if v in (None, ""):
        return None
    datetime.strptime(v, "%Y-%m-%d")
    return v


def _id() -> str:
    return "x" + uuid.uuid4().hex[:10]


class Node(BaseModel):
    """A task or subtask. Progress counts only where there are no subtasks."""
    id: str = Field(default_factory=_id, pattern=r"^[\w-]{1,40}$")
    title: str = Field(..., min_length=1, max_length=300)
    progress: int = Field(0, ge=0, le=100)
    weight: int = Field(1, ge=1, le=10)
    dueDate: Day = None
    priority: Optional[Literal["low", "medium", "high"]] = None
    notes: str = Field("", max_length=5000)
    subtasks: list["Node"] = Field(default_factory=list, max_length=300)

    _check_day = field_validator("dueDate")(_day)


class Milestone(BaseModel):
    id: str = Field(default_factory=_id, pattern=r"^[\w-]{1,40}$")
    title: str = Field(..., min_length=1, max_length=200)
    tasks: list[Node] = Field(default_factory=list, max_length=500)


class ProjectIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    icon: str = Field("layers", pattern=r"^[a-z0-9-]{1,30}$")
    deadline: Day = None

    _check_day = field_validator("deadline")(_day)


class Project(ProjectIn):
    id: str = Field(default_factory=_id, pattern=r"^[\w-]{1,40}$")
    archived: bool = False
    createdAt: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat(), max_length=40)
    milestones: list[Milestone] = Field(default_factory=lambda: [Milestone(title="General")], max_length=100)
    rev: int = 0


def _error(code: int, kind: str, message: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"kind": kind, "message": message})


@router.get("/projects")
def list_projects():
    return {"projects": store.load("projects", [])}


@router.post("/projects", status_code=201)
def add_project(body: ProjectIn):
    p = Project(**body.model_dump()).model_dump()
    with store.LOCK:
        store.save("projects", [*store.load("projects", []), p])
    return p


def _from_progress(p: dict) -> dict:
    """Progress marks some leaves with done: true instead of a percentage."""
    def node(n: dict) -> dict:
        n = {k: v for k, v in n.items() if v is not None or k == "dueDate"}
        if "done" in n:
            n["progress"] = 100 if n.pop("done") else 0
        n["subtasks"] = [node(c) for c in n.get("subtasks") or []]
        return n
    return {**p, "rev": 0, "icon": p.get("icon") or "layers",
            "milestones": [{**m, "tasks": [node(t) for t in m.get("tasks") or []]} for m in p.get("milestones") or []]}


class ImportIn(BaseModel):
    url: Optional[str] = Field(None, max_length=300)
    projects: Optional[list[dict[str, Any]]] = Field(None, max_length=500)


async def _fetch(client: httpx.AsyncClient, url: str):
    async with client.stream("GET", url) as r:
        r.raise_for_status()
        body = b""
        async for part in r.aiter_bytes():
            body += part
            if len(body) > MAX_IMPORT:
                raise ValueError("too large")
    import json
    return json.loads(body)


@router.post("/projects/import")
async def import_progress(body: ImportIn, db: Session = Depends(get_db)):
    """Adds what isn't here yet. Nothing already in Luna is changed or removed, so it's safe to run twice."""
    quick, marks, found = [], {}, body.projects
    if body.url:
        base = body.url.strip().rstrip("/")
        if not re.match(r"^https?://[^/\s]+$", base):
            raise _error(400, "bad_request", "Give the address like http://my-server:8892")
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                found = await _fetch(client, f"{base}/api/data")
                quick = await _fetch(client, f"{base}/api/quicktasks")
                try:
                    state = await _fetch(client, f"{base}/api/roadmaps/state")
                    # Progress shares which items are done, not when: the oldest time never beats a mark made here.
                    marks = {"marks": {m: {i: {"done": True, "at": 1} for i in ids} for m, ids in state["done"].items()},
                             "leetcode": state.get("leetcode")}
                except (httpx.HTTPStatusError, KeyError):
                    pass                       # an older Progress without roadmaps
        except (httpx.HTTPError, ValueError, AttributeError, TypeError) as e:
            raise _error(502, "unreachable", "Couldn't read a Progress app at that address.") from e
    if not isinstance(found, list):
        raise _error(400, "bad_request", "That isn't a Progress export.")
    try:
        new = [Project(**_from_progress(p)).model_dump() for p in found]
        tasks = [(str(q["title"])[:300], _day(q.get("dueDate")), q) for q in quick]
    except (ValidationError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise _error(400, "bad_request", "Some of that couldn't be read, so nothing was added.") from e
    with store.LOCK:
        have = store.load("projects", [])
        ids = {p["id"] for p in have}
        new = [p for p in new if p["id"] not in ids]
        store.save("projects", have + new)
    known = {t for (t,) in db.query(Task.title)}
    added = 0
    for title, day, q in tasks:
        if title in known or not title.strip():
            continue
        known.add(title)
        done = int(q.get("progress") or 0) >= 100
        due = to_utc_naive(datetime.strptime(day, "%Y-%m-%d").replace(hour=23, minute=59).astimezone()) if day else None
        db.add(Task(title=title, description=(q.get("notes") or "")[:5000] or None, due_date=due, completed=done,
                    completed_at=datetime.utcnow() if done else None,
                    priority=q.get("priority") if q.get("priority") in ("low", "medium", "high") else "medium"))
        added += 1
    db.commit()
    return {"projects": len(new), "tasks": added, "roadmap_items": roadmaps.merge(marks) if marks else 0}


@router.put("/projects/{pid}")
def save_project(pid: str, body: Project):
    with store.LOCK:
        all_ = store.load("projects", [])
        i = next((i for i, p in enumerate(all_) if p["id"] == pid), None)
        if i is None:
            raise _error(404, "not_found", "That project doesn't exist any more.")
        if body.rev != all_[i].get("rev", 0):
            raise _error(409, "conflict", "This project changed somewhere else. It has been reloaded; try again.")
        all_[i] = {**body.model_dump(), "id": pid, "createdAt": all_[i]["createdAt"], "rev": body.rev + 1}
        store.save("projects", all_)
        return all_[i]


@router.delete("/projects/{pid}", status_code=204)
def delete_project(pid: str):
    with store.LOCK:
        all_ = store.load("projects", [])
        if not any(p["id"] == pid for p in all_):
            raise _error(404, "not_found", "That project doesn't exist any more.")
        store.save("projects", [p for p in all_ if p["id"] != pid])
    return Response(status_code=204)


class Done(BaseModel):
    done: bool


class Username(BaseModel):
    username: str = Field("", max_length=200)


class Solved(BaseModel):
    solved: list[str] = Field(..., max_length=10000)


@router.get("/roadmaps")
def get_roadmaps():
    return {"maps": roadmaps.MAPS, "state": roadmaps.view()}


@router.get("/roadmaps/state")
def roadmaps_state():
    return roadmaps.view()


@router.put("/roadmaps/leetcode")
async def leetcode_user(body: Username):
    try:
        roadmaps.set_username(body.username)
    except ValueError as e:
        raise _error(400, "bad_request", str(e)) from e
    await roadmaps.sync(force=True)
    return roadmaps.view()


@router.post("/roadmaps/leetcode/sync")
async def leetcode_sync():
    await roadmaps.sync()
    return roadmaps.view()


@router.post("/roadmaps/leetcode/import")
def leetcode_import(body: Solved):
    return {"added": roadmaps.add_solved(body.solved), **roadmaps.view()}


@router.put("/roadmaps/{map_id}/{item}")
def tick(map_id: str, item: str, body: Done):
    try:
        return roadmaps.set_done(map_id, item, body.done)
    except KeyError as e:
        raise _error(404, "not_found", "That isn't on this roadmap.") from e
