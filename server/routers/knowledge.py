"""Library (knowledge base) API.

GET    /api/knowledge                       shelves, totals, recent documents
GET    /api/knowledge/graph                 documents as nodes linked to similar ones (constellation view)
POST   /api/knowledge/shelves               {name, description}
PATCH  /api/knowledge/shelves/{id}          {name?, description?}
DELETE /api/knowledge/shelves/{id}          its documents move to Documents
GET    /api/knowledge/documents?shelf=&q=   documents, newest first
GET    /api/knowledge/documents/{id}        one document with its text
GET    /api/knowledge/documents/{id}/file   the original file, if one was kept
POST   /api/knowledge/documents/file        multipart: file (one or more), shelf
POST   /api/knowledge/documents/url         {url, shelf, title}
POST   /api/knowledge/documents/text        {text, title, shelf}
POST   /api/knowledge/documents/attachment  {attachment_id, shelf}
PATCH  /api/knowledge/documents/{id}        {title?, shelf?}
DELETE /api/knowledge/documents/{id}
POST   /api/knowledge/search                {query, shelf, k}
POST   /api/knowledge/embed                 embed waiting passages now

Errors: {"detail": {"kind", "message"}}.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from urllib.parse import unquote

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from server.core.file_response import file_response
from server.models.database import Attachment, Fact, get_db
from server.services.files.extract import MAX_UPLOAD_BYTES, UnsupportedFile
from server.services.knowledge import ingest, reference, search, store

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


def _fail(status: int, kind: str, message: str):
    raise HTTPException(status_code=status, detail={"kind": kind, "message": message})


def _shelf_id(value: Optional[str], default: str) -> str:
    try:
        return store.resolve_shelf(value, default=default)
    except store.NotFound as e:
        _fail(404, "not_found", e.args[0])


class ShelfIn(BaseModel):
    name: str = Field(..., max_length=60)
    description: str = Field("", max_length=200)


class ShelfPatch(BaseModel):
    name: Optional[str] = Field(None, max_length=60)
    description: Optional[str] = Field(None, max_length=200)


class UrlIn(BaseModel):
    url: str = Field(..., max_length=2000)
    shelf: Optional[str] = None
    title: str = Field("", max_length=200)


class TextIn(BaseModel):
    text: str = Field(..., max_length=2_000_000)
    title: str = Field("", max_length=200)
    shelf: Optional[str] = None


class AttachmentIn(BaseModel):
    attachment_id: str
    shelf: Optional[str] = None


class DocPatch(BaseModel):
    title: Optional[str] = Field(None, max_length=200)
    shelf: Optional[str] = None


class SearchIn(BaseModel):
    query: str = Field(..., max_length=1000)
    shelf: Optional[str] = None
    k: int = Field(8, ge=1, le=30)


@router.get("")
def overview():
    return {"shelves": store.shelves(), "stats": store.stats(), "recent": store.documents(limit=12)}


@router.get("/graph")
async def knowledge_graph(db: Session = Depends(get_db)):
    return {**store.graph(), "collections": reference.grouped(await reference.collections()),
            "articles": await reference.sky_articles(), "facts": _facts(db), "profile": _profile(db)}


# Where a memory came from, in words for the Library.
_FACT_SOURCE = {"explicit": "You told Luna", "inferred": "Luna inferred it from a conversation",
                "observed": "Luna observed it", "pattern_mining": "A pattern Luna noticed in your activity"}


def _epoch(when: datetime | None) -> float | None:
    """Seconds since 1970, like the documents' times (stored times are UTC without a zone)."""
    return when.replace(tzinfo=timezone.utc).timestamp() if when else None


# How far Luna trusts each memory (memory_manager/trust.py), as the Library shows it.
_LEVEL_TOLD, _LEVEL_CONFIRMED, _LEVEL_INFERRED, _LEVEL_PATTERN = "told", "confirmed", "inferred", "pattern"


def _level(f: Fact) -> str:
    if f.trust == "confirmed":
        return _LEVEL_CONFIRMED
    if f.source == "explicit":
        return _LEVEL_TOLD
    if f.source == "pattern_mining":
        return _LEVEL_PATTERN
    return _LEVEL_INFERRED


def _facts(db: Session) -> list[dict]:
    """What Luna remembers about you: the innermost core of the Library's sky. Memories in use, plus the ones
    waiting for a yes or a second mention (marked "waiting", so you can confirm or forget them)."""
    from server.services.memory_manager.trust import PENDING
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = (db.query(Fact).filter(Fact.is_active.is_(True) | Fact.trust.in_(PENDING), Fact.superseded_by.is_(None))
            .order_by(Fact.category, Fact.updated_at.desc()).limit(400).all())
    return [{"id": f.id, "category": f.category, "content": f.content,
             "source": _FACT_SOURCE.get(f.source or "", "Luna remembered it"), "importance": round(f.importance or 0.5, 2),
             "private": bool(f.is_private), "updated": _epoch(f.updated_at or f.created_at),
             "level": _level(f), "waiting": f.trust if f.trust in PENDING else None, "review": f.review,
             "conversation": f.source_conversation_id, "learned": _epoch(f.created_at)}
            for f in rows if not (f.expires_at and f.expires_at.replace(tzinfo=None) < now)]


def _profile(db: Session) -> list[dict]:
    """Your profile: named slots with the ids of the memories in each (the memories themselves are in "facts")."""
    from server.services.memory_manager.profile import profile
    return [{"key": s["key"], "label": s["label"], "single": s["single"], "facts": [f.id for f in s["facts"]]}
            for s in profile(db, include_private=True)]


class FactPatch(BaseModel):
    content: Optional[str] = None          # the corrected memory, in any person ("I sleep with white noise")
    private: Optional[bool] = None         # kept out of answers


@router.patch("/facts/{fact_id}")
async def edit_fact(fact_id: int, body: FactPatch, db: Session = Depends(get_db)):
    """Correct a memory (your words count as said outright) or make it private."""
    from server.services.memory_manager import MemoryManager
    if body.content is not None and not body.content.strip():
        _fail(400, "invalid", "A memory can't be empty; forget it instead")
    fact = await MemoryManager(db).edit_fact(fact_id, body.content, body.private)
    if fact is None:
        _fail(404, "not_found", "That memory is gone")
    return {"id": fact.id, "content": fact.content, "private": bool(fact.is_private)}


@router.post("/conversations/{conversation_id}/forget")
def forget_conversation(conversation_id: int, db: Session = Depends(get_db)):
    """Forget everything Luna learned from one conversation (its memories, summary and episode)."""
    from server.services.memory_manager import MemoryManager
    return {"forgotten": MemoryManager(db).forget_conversation(conversation_id)}


@router.get("/memory/health")
def memory_health():
    """The last nightly audit and the recall self-test results, for the Library's profile page."""
    from server.services.memory_manager import audit, selftest
    runs = selftest.history()
    last = runs[-1] if runs else None
    return {"audit": audit.last_report(),
            "selftest": {"last": {k: last[k] for k in ("at", "passed", "total", "score")} if last else None,
                         "missed": [{"q": t["q"], "answer": t["answer"]} for t in (last or {}).get("tests", []) if not t["ok"]],
                         "scores": [r["score"] for r in runs[-14:]]}}


@router.post("/memory/selftest", status_code=202)
async def run_selftest(background: BackgroundTasks):
    """Run the recall self-test now (it asks the model, so it wakes it if needed)."""
    from server.models.database import SessionLocal
    from server.services.memory_manager import selftest

    async def _go():
        db = SessionLocal()
        try:
            await selftest.run(db)
        finally:
            db.close()
    background.add_task(_go)
    return {"status": "started"}


@router.get("/memory/export")
def export_memory(db: Session = Depends(get_db)):
    """Everything Luna remembers about you, as one JSON file: memories (with status), profile, conversation
    summaries and the journal."""
    from fastapi.responses import JSONResponse

    from server.models.database import Conversation
    facts = [{"id": f.id, "content": f.content, "category": f.category, "source": f.source, "trust": f.trust,
              "active": bool(f.is_active), "private": bool(f.is_private), "importance": f.importance,
              "memory_type": f.memory_type, "conversation": f.source_conversation_id, "review": f.review,
              "created": f.created_at.isoformat() if f.created_at else None,
              "updated": f.updated_at.isoformat() if f.updated_at else None,
              "expires": f.expires_at.isoformat() if f.expires_at else None}
             for f in db.query(Fact).order_by(Fact.id)]
    summaries = [{"conversation": c.id, "title": c.title, "started": c.started_at.isoformat() if c.started_at else None,
                  "summary": c.summary} for c in db.query(Conversation).filter(Conversation.summary.isnot(None),
                                                                                Conversation.temporary.is_(False))]
    journal = [{"title": d["title"], "text": store.get_document(d["id"])["text"]}
               for d in store.documents("journal", limit=1000)]
    body = {"exported": datetime.now(timezone.utc).isoformat(timespec="seconds"), "memories": facts,
            "profile": _profile(db), "conversation_summaries": summaries, "journal": journal}
    name = f"luna-memory-{datetime.now(timezone.utc):%Y-%m-%d}.json"
    return JSONResponse(body, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/facts/{fact_id}/confirm")
def confirm_fact(fact_id: int, db: Session = Depends(get_db)):
    """You confirm a memory: Luna uses it from now on and treats it as certain."""
    from server.services.memory_manager import MemoryManager
    if MemoryManager(db).confirm_fact(fact_id) is None:
        _fail(404, "not_found", "That memory is gone")
    return {"status": "ok"}


@router.delete("/facts/{fact_id}")
def forget_fact(fact_id: int, db: Session = Depends(get_db)):
    """Forget one memory (the same as forgetting it in Luna's memory settings)."""
    from server.services.memory_manager import MemoryManager
    if MemoryManager(db).forget_fact(fact_id) is None:
        _fail(404, "not_found", "That memory is already gone")
    return {"status": "ok"}


@router.post("/shelves", status_code=201)
def add_shelf(body: ShelfIn):
    try:
        return store.create_shelf(body.name, body.description)
    except ValueError as e:
        _fail(400, "invalid", str(e))


@router.patch("/shelves/{shelf_id}")
def edit_shelf(shelf_id: str, body: ShelfPatch):
    try:
        return store.rename_shelf(shelf_id, body.name, body.description)
    except store.NotFound as e:
        _fail(404, "not_found", e.args[0])


@router.delete("/shelves/{shelf_id}")
def remove_shelf(shelf_id: str):
    try:
        return {"moved": store.delete_shelf(shelf_id)}
    except store.NotFound as e:
        _fail(404, "not_found", e.args[0])
    except ValueError as e:
        _fail(400, "invalid", str(e))


@router.get("/documents")
def list_documents(shelf: Optional[str] = None, q: str = Query("", max_length=200), limit: int = Query(200, le=1000)):
    return {"documents": store.documents(_shelf_id(shelf, "") if shelf else None, q, limit)}


@router.get("/documents/{doc_id}")
def read_document(doc_id: str, max_chars: int = Query(60_000, ge=1000, le=2_000_000)):
    try:
        doc = store.get_document(doc_id)
    except store.NotFound as e:
        _fail(404, "not_found", e.args[0])
    doc["truncated"] = len(doc["text"]) > max_chars
    doc["text"] = doc["text"][:max_chars]
    return doc


@router.get("/documents/{doc_id}/file")
def document_file(doc_id: str, download: bool = False):
    try:
        path = store.file_path(doc_id)
        doc = store.get_document(doc_id, text=False)
    except store.NotFound as e:
        _fail(404, "not_found", e.args[0])
    if path is None:
        _fail(404, "not_found", "No original file was kept for this one")
    return file_response(path, filename=doc["source"] or path.name, download=download)


@router.post("/documents/file", status_code=201)
async def upload(files: list[UploadFile] = File(...), shelf: Optional[str] = Form(None)):
    shelf_id = _shelf_id(shelf, "documents")
    saved, errors = [], []
    for f in files[:20]:
        data = await f.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            errors.append({"file": f.filename, "message": f"Files can be up to {MAX_UPLOAD_BYTES // 2**20} MB"})
            continue
        try:
            saved.append(await ingest.add_file(data, f.filename or "file.txt", shelf_id))
        except (UnsupportedFile, ValueError) as e:
            errors.append({"file": f.filename, "message": str(e)})
    if not saved and errors:
        _fail(400, "unreadable", errors[0]["message"])
    return {"documents": saved, "errors": errors}


@router.post("/documents/url", status_code=201)
async def save_url(body: UrlIn):
    try:
        return await ingest.add_url(body.url, _shelf_id(body.shelf, "web"), body.title)
    except (UnsupportedFile, ValueError) as e:
        _fail(400, "unreadable", str(e))
    except httpx.HTTPError as e:
        _fail(502, "unreachable", f"Couldn't open that page: {e.__class__.__name__}")


@router.post("/documents/text", status_code=201)
def save_text(body: TextIn):
    try:
        return ingest.add_text(body.text, body.title, _shelf_id(body.shelf, "documents"))
    except ValueError as e:
        _fail(400, "invalid", str(e))


@router.post("/documents/attachment", status_code=201)
def save_attachment(body: AttachmentIn, db: Session = Depends(get_db)):
    attachment = db.get(Attachment, body.attachment_id)
    if attachment is None:
        _fail(404, "not_found", "That attachment doesn't exist any more")
    try:
        return ingest.add_attachment(attachment, _shelf_id(body.shelf, "documents"))
    except ValueError as e:
        _fail(400, "unreadable", str(e))


@router.patch("/documents/{doc_id}")
def edit_document(doc_id: str, body: DocPatch):
    try:
        return store.update_document(doc_id, title=body.title,
                                     shelf_id=_shelf_id(body.shelf, "documents") if body.shelf else None)
    except store.NotFound as e:
        _fail(404, "not_found", e.args[0])


@router.delete("/documents/{doc_id}")
def remove_document(doc_id: str):
    try:
        doc = store.get_document(doc_id, text=False)
        if doc["source_type"] == "note":
            _fail(400, "invalid", "Notes are kept in sync with the Notes app: delete the note there")
        store.delete_document(doc_id)
    except store.NotFound as e:
        _fail(404, "not_found", e.args[0])
    return {"ok": True}


@router.post("/search")
async def run_search(body: SearchIn):
    hits = await search.search(body.query, _shelf_id(body.shelf, "") if body.shelf else None, body.k)
    # Only passages that are actually about the query (lenient: the user is searching on purpose).
    terms = len(store.query_terms(body.query))
    hits = [h for h in hits if search._relevant(h, terms, True)]
    return {"hits": hits, "semantic": bool(hits and hits[0]["semantic"]), "stats": store.stats()}


@router.get("/reference")
async def reference_collections():
    return {"collections": await reference.collections(force=True)}


class ReferenceSearchIn(BaseModel):
    query: str = Field(..., max_length=300)
    collection: Optional[str] = None
    k: int = Field(6, ge=1, le=12)


@router.post("/reference/search")
async def reference_search(body: ReferenceSearchIn):
    return {"hits": await reference.search(body.query, body.collection, body.k)}


@router.get("/reference/article")
async def reference_article(path: str = Query(..., max_length=1000)):
    try:
        art = await reference.article(path)
    except ValueError as e:
        _fail(400, "invalid", str(e))
    except httpx.HTTPError:
        _fail(502, "unreachable", "Couldn't open that article")
    book = unquote(path.split("/")[2]) if path.count("/") >= 3 else ""
    label = next((b["title"] for b in await reference.collections() if b["book"] == book), book)
    store.note_reference_seen(unquote(path), art["title"] or reference._title_from_path(path), book)
    return {**art, "collection": label, "text": "\n\n".join(f"[{lb}]\n{t}" if lb else t for lb, t in art["sections"])[:120_000]}


@router.post("/embed")
async def embed_now():
    done = await search.embed_pending()
    return {"embedded": done, "stats": store.stats()}
