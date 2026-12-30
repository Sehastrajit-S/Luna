"""Luna's library: documents kept on shelves, searchable by words and by meaning.

One SQLite file, data/knowledge.db:
    shelves     Notes (synced from the Notes app), Documents, Web pages, Reference, and any the user adds
    documents   one row per document: title, where it came from, the full text
    chunks      the text cut into ~1,400-character passages, each with its label (page, heading) and,
                once Ollama has embedded it, its vector
    chunks_fts  full-text index over the passages (porter stemming), rowid = chunk id

A document is searchable by words the moment it is added; its vectors are filled in by
embed_pending() in the background, so nothing waits on the PC that runs the embedding model.
Uploaded originals are kept under data/knowledge/files/ so they can be opened again.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np

from server.config import DATA_DIR
from server.services.files.retrieval import chunk_text

DB_PATH = DATA_DIR / "knowledge.db"
FILES_DIR = DATA_DIR / "knowledge" / "files"

BUILTIN_SHELVES = [
    # id, name, kind, description
    ("notes", "Notes", "notes", "Your notes from the Notes app, kept in sync"),
    ("documents", "Documents", "documents", "Files you saved: PDFs, Word, slides, spreadsheets, text"),
    ("web", "Web pages", "web", "Articles and pages you saved from the web"),
    ("reference", "Reference", "reference", "Manuals, guides and books to look things up in"),
    ("journal", "Journal", "journal", "Luna's diary of your days and weeks, written each night"),
]
_BUILTIN_IDS = {s[0] for s in BUILTIN_SHELVES}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS shelves (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'documents',
    description TEXT NOT NULL DEFAULT '', created REAL NOT NULL, position INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY, shelf_id TEXT NOT NULL, title TEXT NOT NULL,
    source_type TEXT NOT NULL,              -- file | url | text | attachment | note
    source TEXT NOT NULL DEFAULT '',        -- URL, file name, attachment id
    mime TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL DEFAULT 'text',
    external_id TEXT, hash TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
    chars INTEGER NOT NULL DEFAULT 0, chunks INTEGER NOT NULL DEFAULT 0, pages INTEGER,
    file_name TEXT, created REAL NOT NULL, updated REAL NOT NULL,
    used INTEGER NOT NULL DEFAULT 0, last_used REAL);
CREATE INDEX IF NOT EXISTS documents_shelf ON documents(shelf_id, updated);
CREATE UNIQUE INDEX IF NOT EXISTS documents_external ON documents(external_id) WHERE external_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id TEXT NOT NULL, idx INTEGER NOT NULL,
    label TEXT NOT NULL DEFAULT '', text TEXT NOT NULL, vector BLOB);
CREATE INDEX IF NOT EXISTS chunks_doc ON chunks(doc_id, idx);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, label, title, tokenize='porter unicode61');
CREATE TABLE IF NOT EXISTS reference_seen (
    path TEXT PRIMARY KEY, title TEXT NOT NULL, book TEXT NOT NULL, seen REAL NOT NULL);
"""

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None
_conn_path: Path | None = None
_version = 0                                      # bumped on every write; the vector cache keys on it
_matrix: dict[str, Any] = {"version": -1}

_STOP = frozenset("""a an and are as at be but by can could did do does for from had has have how i if in into is it
its me my of on or our so than that the their them then there these they this to too was we were what when where
which who why will with would you your about just any some please tell show find luna""".split())
_WORD_RE = re.compile(r"[\w'-]{2,}", re.UNICODE)


class NotFound(KeyError):
    pass


def _now() -> float:
    return time.time()


def db() -> sqlite3.Connection:
    """The shared connection (created, migrated and seeded on first use)."""
    global _conn, _conn_path
    with _lock:
        if _conn is None or _conn_path != DB_PATH:
            DB_PATH.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=15)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(_SCHEMA)
            for pos, (sid, name, kind, desc) in enumerate(BUILTIN_SHELVES):
                conn.execute("INSERT OR IGNORE INTO shelves (id, name, kind, description, created, position) "
                             "VALUES (?, ?, ?, ?, ?, ?)", (sid, name, kind, desc, _now(), pos))
            conn.commit()
            _conn, _conn_path = conn, DB_PATH
        return _conn


def use_path(path: Path) -> None:
    """Point the library at another file (tests)."""
    global DB_PATH, FILES_DIR, _conn, _version
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn = None
        DB_PATH = Path(path)
        FILES_DIR = DB_PATH.parent / "knowledge" / "files"
        _version += 1


def _changed() -> None:
    global _version
    _version += 1


# ── Shelves ───────────────────────────────────────────────────────────────────

def shelves() -> list[dict]:
    with _lock:
        rows = db().execute(
            "SELECT s.*, COUNT(d.id) AS docs, COALESCE(SUM(d.chunks), 0) AS passages, MAX(d.updated) AS last "
            "FROM shelves s LEFT JOIN documents d ON d.shelf_id = s.id GROUP BY s.id ORDER BY s.position, s.created"
        ).fetchall()
    return [{"id": r["id"], "name": r["name"], "kind": r["kind"], "description": r["description"],
             "documents": r["docs"], "passages": r["passages"], "updated": r["last"],
             "builtin": r["id"] in _BUILTIN_IDS} for r in rows]


def shelf(shelf_id: str) -> dict:
    found = next((s for s in shelves() if s["id"] == shelf_id), None)
    if not found:
        raise NotFound(f"No shelf '{shelf_id}'")
    return found


def resolve_shelf(name_or_id: str | None, default: str = "documents") -> str:
    """A shelf id from what the user or the model called it ('my recipes' → an existing 'Recipes' shelf)."""
    wanted = (name_or_id or "").strip().lower()
    if not wanted:
        return default
    wanted = re.sub(r"^(?:my|the)\s+|\s+shelf$", "", wanted)
    for s in shelves():
        if wanted in (s["id"], s["name"].lower()) or wanted.rstrip("s") == s["name"].lower().rstrip("s"):
            return s["id"]
    raise NotFound(f"No shelf called '{name_or_id}'")


def create_shelf(name: str, description: str = "") -> dict:
    name = " ".join((name or "").split())[:60]
    if not name:
        raise ValueError("Give the shelf a name")
    try:
        existing = resolve_shelf(name)
        return shelf(existing)
    except NotFound:
        pass
    sid = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or uuid.uuid4().hex[:8]
    with _lock:
        if db().execute("SELECT 1 FROM shelves WHERE id = ?", (sid,)).fetchone():
            sid = f"{sid}-{uuid.uuid4().hex[:4]}"
        pos = db().execute("SELECT COALESCE(MAX(position), 0) + 1 FROM shelves").fetchone()[0]
        db().execute("INSERT INTO shelves (id, name, kind, description, created, position) VALUES (?, ?, 'custom', ?, ?, ?)",
                     (sid, name, description[:200], _now(), pos))
        db().commit()
    return shelf(sid)


def rename_shelf(shelf_id: str, name: str | None = None, description: str | None = None) -> dict:
    shelf(shelf_id)
    with _lock:
        if name is not None and " ".join(name.split()):
            db().execute("UPDATE shelves SET name = ? WHERE id = ?", (" ".join(name.split())[:60], shelf_id))
        if description is not None:
            db().execute("UPDATE shelves SET description = ? WHERE id = ?", (description[:200], shelf_id))
        db().commit()
    return shelf(shelf_id)


def delete_shelf(shelf_id: str) -> int:
    """Remove a shelf you made; its documents move to Documents. Returns how many moved."""
    shelf(shelf_id)
    if shelf_id in _BUILTIN_IDS:
        raise ValueError("Built-in shelves can't be removed")
    with _lock:
        moved = db().execute("UPDATE documents SET shelf_id = 'documents' WHERE shelf_id = ?", (shelf_id,)).rowcount
        db().execute("DELETE FROM shelves WHERE id = ?", (shelf_id,))
        db().commit()
        _changed()
    return moved


# ── Documents ─────────────────────────────────────────────────────────────────

def text_hash(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()


def _doc(r: sqlite3.Row, *, text: bool = False) -> dict:
    out = {k: r[k] for k in ("id", "shelf_id", "title", "source_type", "source", "mime", "kind", "chars", "chunks",
                             "pages", "created", "updated", "used", "last_used", "external_id")}
    out["has_file"] = bool(r["file_name"])
    if "embedded" in r.keys():
        out["embedded"] = r["embedded"]
    if text:
        out["text"] = r["body"]
    return out


def add_document(*, shelf_id: str, title: str, sections: list[tuple[str, str]], source_type: str,
                 source: str = "", mime: str = "", kind: str = "text", pages: int | None = None,
                 external_id: str | None = None, file_bytes: bytes | None = None, file_ext: str = "") -> dict:
    """Store a document and index its passages. Same text already on that shelf → that document, marked duplicate.

    With external_id (a note), the document is replaced in place when its text changed.
    """
    shelf(shelf_id)
    sections = [(label or "", text.strip()) for label, text in sections if text and text.strip()]
    body = "\n\n".join(f"[{label}]\n{text}" if label else text for label, text in sections)
    if not body.strip():
        raise ValueError("There's no text in it to keep")
    title = " ".join((title or "").split())[:200] or body.strip().splitlines()[0][:80]
    digest = text_hash(f"{title}\n{body}")
    with _lock:
        conn = db()
        if external_id:
            old = conn.execute("SELECT * FROM documents WHERE external_id = ?", (external_id,)).fetchone()
            if old and old["hash"] == digest and old["shelf_id"] == shelf_id:
                return {**_doc(old), "duplicate": True}
            if old:
                _delete_locked(old["id"])
        else:
            same = conn.execute("SELECT * FROM documents WHERE hash = ? AND shelf_id = ?", (digest, shelf_id)).fetchone()
            if same:
                return {**_doc(same), "duplicate": True}
        doc_id = uuid.uuid4().hex[:12]
        file_name = None
        if file_bytes:
            FILES_DIR.mkdir(parents=True, exist_ok=True)
            suffix = file_ext.lower() if re.fullmatch(r"\.[a-zA-Z0-9]{1,6}", file_ext or "") else ""
            file_name = f"{doc_id}{suffix}"
            (FILES_DIR / file_name).write_bytes(file_bytes)
        passages = []
        for label, text in sections:
            passages.extend(chunk_text(text, label, start_index=len(passages)))
        now = _now()
        conn.execute(
            "INSERT INTO documents (id, shelf_id, title, source_type, source, mime, kind, external_id, hash, body, chars,"
            " chunks, pages, file_name, created, updated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (doc_id, shelf_id, title, source_type, source[:2000], mime, kind, external_id, digest, body, len(body),
             len(passages), pages, file_name, now, now))
        for p in passages:
            cur = conn.execute("INSERT INTO chunks (doc_id, idx, label, text) VALUES (?, ?, ?, ?)",
                               (doc_id, p.index, p.label, p.text))
            conn.execute("INSERT INTO chunks_fts (rowid, text, label, title) VALUES (?, ?, ?, ?)",
                         (cur.lastrowid, p.text, p.label, title))
        conn.commit()
        _changed()
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    return {**_doc(row), "duplicate": False}


def documents(shelf_id: str | None = None, q: str = "", limit: int = 200) -> list[dict]:
    sql = ("SELECT d.*, (SELECT COUNT(*) FROM chunks c WHERE c.doc_id = d.id AND c.vector IS NOT NULL) AS embedded "
           "FROM documents d")
    where, args = [], []
    if shelf_id:
        where.append("d.shelf_id = ?")
        args.append(shelf_id)
    for word in q.split()[:6]:
        where.append("(d.title LIKE ? OR d.source LIKE ?)")
        args += [f"%{word}%", f"%{word}%"]
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY d.updated DESC LIMIT ?"
    with _lock:
        rows = db().execute(sql, (*args, max(1, min(limit, 1000)))).fetchall()
    return [_doc(r) for r in rows]


def get_document(doc_id: str, *, text: bool = True) -> dict:
    with _lock:
        r = db().execute("SELECT d.*, (SELECT COUNT(*) FROM chunks c WHERE c.doc_id = d.id AND c.vector IS NOT NULL) "
                         "AS embedded FROM documents d WHERE d.id = ?", (doc_id,)).fetchone()
    if not r:
        raise NotFound("That document isn't in the library any more")
    return _doc(r, text=text)


def file_path(doc_id: str) -> Path | None:
    with _lock:
        r = db().execute("SELECT file_name FROM documents WHERE id = ?", (doc_id,)).fetchone()
    if not r:
        raise NotFound("That document isn't in the library any more")
    return FILES_DIR / r["file_name"] if r["file_name"] and (FILES_DIR / r["file_name"]).exists() else None


def update_document(doc_id: str, *, title: str | None = None, shelf_id: str | None = None) -> dict:
    get_document(doc_id, text=False)
    with _lock:
        if title is not None and " ".join(title.split()):
            t = " ".join(title.split())[:200]
            db().execute("UPDATE documents SET title = ?, updated = ? WHERE id = ?", (t, _now(), doc_id))
            db().execute("UPDATE chunks_fts SET title = ? WHERE rowid IN (SELECT id FROM chunks WHERE doc_id = ?)", (t, doc_id))
        if shelf_id is not None:
            shelf(shelf_id)
            db().execute("UPDATE documents SET shelf_id = ?, updated = ? WHERE id = ?", (shelf_id, _now(), doc_id))
        db().commit()
        _changed()
    return get_document(doc_id, text=False)


def _delete_locked(doc_id: str) -> None:
    conn = db()
    r = conn.execute("SELECT file_name FROM documents WHERE id = ?", (doc_id,)).fetchone()
    conn.execute("DELETE FROM chunks_fts WHERE rowid IN (SELECT id FROM chunks WHERE doc_id = ?)", (doc_id,))
    conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
    conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    if r and r["file_name"]:
        (FILES_DIR / r["file_name"]).unlink(missing_ok=True)


def delete_document(doc_id: str) -> None:
    get_document(doc_id, text=False)
    with _lock:
        _delete_locked(doc_id)
        db().commit()
        _changed()


def delete_external(external_id: str) -> bool:
    with _lock:
        r = db().execute("SELECT id FROM documents WHERE external_id = ?", (external_id,)).fetchone()
        if not r:
            return False
        _delete_locked(r["id"])
        db().commit()
        _changed()
    return True


def external_ids(prefix: str) -> set[str]:
    with _lock:
        rows = db().execute("SELECT external_id FROM documents WHERE external_id LIKE ?", (f"{prefix}%",)).fetchall()
    return {r[0] for r in rows}


def mark_used(doc_ids: list[str]) -> None:
    if not doc_ids:
        return
    with _lock:
        db().executemany("UPDATE documents SET used = used + 1, last_used = ? WHERE id = ?",
                         [(_now(), d) for d in set(doc_ids)])
        db().commit()


def stats() -> dict:
    with _lock:
        r = db().execute("SELECT (SELECT COUNT(*) FROM documents), (SELECT COUNT(*) FROM chunks),"
                         " (SELECT COUNT(*) FROM chunks WHERE vector IS NULL), (SELECT COALESCE(SUM(chars), 0) FROM documents)"
                         ).fetchone()
    return {"documents": r[0], "passages": r[1], "waiting": r[2], "chars": r[3]}


# ── Vectors ───────────────────────────────────────────────────────────────────

def pending_chunks(limit: int = 32) -> list[dict]:
    with _lock:
        rows = db().execute("SELECT c.id, c.label, c.text, d.title FROM chunks c JOIN documents d ON d.id = c.doc_id "
                            "WHERE c.vector IS NULL ORDER BY d.updated DESC, c.idx LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def set_vectors(pairs: list[tuple[int, list[float]]]) -> None:
    with _lock:
        db().executemany("UPDATE chunks SET vector = ? WHERE id = ?",
                         [(np.asarray(v, dtype=np.float32).tobytes(), cid) for cid, v in pairs])
        db().commit()
        _changed()


def _vector_index() -> dict[str, Any]:
    """All embedded passages as one normalised matrix, rebuilt only after a write."""
    global _matrix
    with _lock:
        if _matrix.get("version") == _version:
            return _matrix
        rows = db().execute("SELECT c.id, c.vector, d.shelf_id FROM chunks c JOIN documents d ON d.id = c.doc_id "
                            "WHERE c.vector IS NOT NULL").fetchall()
        dims: dict[int, int] = {}
        for r in rows:
            dims[len(r["vector"])] = dims.get(len(r["vector"]), 0) + 1
        size = max(dims, key=dims.get) if dims else 0        # one embedding model; skip strays from an old one
        keep = [r for r in rows if len(r["vector"]) == size]
        matrix = np.frombuffer(b"".join(r["vector"] for r in keep), dtype=np.float32).reshape(len(keep), -1) \
            if keep else np.zeros((0, 0), dtype=np.float32)
        if len(keep):
            matrix = matrix / (np.linalg.norm(matrix, axis=1, keepdims=True) + 1e-9)
        _matrix = {"version": _version, "ids": np.asarray([r["id"] for r in keep]),
                   "shelves": np.asarray([r["shelf_id"] for r in keep]), "matrix": matrix}
        return _matrix


def vector_search(query_vector: list[float], shelf_id: str | None = None, limit: int = 40) -> list[tuple[int, float]]:
    index = _vector_index()
    matrix = index["matrix"]
    q = np.asarray(query_vector, dtype=np.float32)
    if not len(index["ids"]) or matrix.shape[1] != q.shape[0]:
        return []
    q = q / (np.linalg.norm(q) + 1e-9)
    scores = matrix @ q
    if shelf_id:
        scores = np.where(index["shelves"] == shelf_id, scores, -1.0)
    top = np.argsort(-scores)[:limit]
    return [(int(index["ids"][i]), float(scores[i])) for i in top if scores[i] > -1.0]


# ── Words ─────────────────────────────────────────────────────────────────────

def query_terms(query: str) -> list[str]:
    seen: list[str] = []
    for w in _WORD_RE.findall((query or "").lower()):
        w = w.strip("'-")
        if len(w) >= 2 and w not in _STOP and w not in seen:
            seen.append(w)
    return seen[:16]


def keyword_search(query: str, shelf_id: str | None = None, limit: int = 40) -> list[tuple[int, float, int]]:
    """(chunk id, bm25 rank (lower is better), how many of the query's words it has)."""
    terms = query_terms(query)
    if not terms:
        return []
    match = " OR ".join('"' + t.replace('"', "") + '"' for t in terms)
    sql = ("SELECT f.rowid AS id, bm25(chunks_fts, 1.0, 0.6, 2.0) AS rank, f.text || ' ' || f.label || ' ' || f.title AS hay "
           "FROM chunks_fts f")
    args: list[Any] = []
    if shelf_id:
        sql += " JOIN chunks c ON c.id = f.rowid JOIN documents d ON d.id = c.doc_id"
    sql += " WHERE chunks_fts MATCH ?"
    args.append(match)
    if shelf_id:
        sql += " AND d.shelf_id = ?"
        args.append(shelf_id)
    sql += " ORDER BY rank LIMIT ?"
    args.append(limit)
    with _lock:
        try:
            rows = db().execute(sql, args).fetchall()
        except sqlite3.OperationalError:
            return []
    out = []
    for r in rows:
        hay = r["hay"].lower()
        out.append((r["id"], r["rank"], sum(1 for t in terms if t[:5] in hay)))
    return out


def chunks_by_id(ids: list[int]) -> dict[int, dict]:
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    with _lock:
        rows = db().execute(
            f"SELECT c.id, c.doc_id, c.idx, c.label, c.text, d.title, d.shelf_id, d.source_type, d.source, d.kind, "
            f"s.name AS shelf_name FROM chunks c JOIN documents d ON d.id = c.doc_id JOIN shelves s ON s.id = d.shelf_id "
            f"WHERE c.id IN ({marks})", ids).fetchall()
    return {r["id"]: dict(r) for r in rows}


# ── Graph (the Library's constellation view) ──────────────────────────────────

def passage_points(limit: int = 330) -> list[dict]:
    """Passages for the Library's core, one point each: evenly sampled when there are more than `limit`."""
    with _lock:
        rows = db().execute("SELECT c.id, c.doc_id, c.label, substr(c.text, 1, 120) AS mark FROM chunks c "
                            "JOIN documents d ON d.id = c.doc_id ORDER BY d.shelf_id, c.doc_id, c.idx").fetchall()
    step = max(1.0, len(rows) / limit)
    picked = [rows[int(i * step)] for i in range(min(limit, len(rows)))]
    return [{"id": r["id"], "doc_id": r["doc_id"], "label": r["label"], "mark": r["mark"]} for r in picked]


def note_reference_seen(path: str, title: str, book: str) -> None:
    """Remember a reference article that was opened (the Library shows recent ones around their collection)."""
    with _lock:
        db().execute("INSERT INTO reference_seen (path, title, book, seen) VALUES (?, ?, ?, ?) ON CONFLICT(path) "
                     "DO UPDATE SET seen = excluded.seen, title = excluded.title", (path, title[:200], book, time.time()))
        db().execute("DELETE FROM reference_seen WHERE path NOT IN (SELECT path FROM reference_seen ORDER BY seen DESC LIMIT 200)")
        db().commit()


def reference_seen(limit: int = 60) -> list[dict]:
    with _lock:
        rows = db().execute("SELECT path, title, book FROM reference_seen ORDER BY seen DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def graph(neighbours: int = 3, min_cos: float = 0.55, limit: int = 400) -> dict:
    """Documents as nodes, linked to their most similar documents (mean passage vectors).

    Documents without vectors yet are linked within their shelf instead, so nothing floats alone.
    """
    with _lock:
        docs = db().execute("SELECT id, title, shelf_id, kind, chunks, used, created, updated FROM documents "
                            "ORDER BY updated DESC LIMIT ?", (limit,)).fetchall()
        rows = db().execute("SELECT doc_id, vector FROM chunks WHERE vector IS NOT NULL").fetchall()
    sums: dict[str, np.ndarray] = {}
    size = 0
    if rows:
        lengths: dict[int, int] = {}
        for r in rows:
            lengths[len(r["vector"])] = lengths.get(len(r["vector"]), 0) + 1
        size = max(lengths, key=lengths.get)
    for r in rows:
        if len(r["vector"]) != size:
            continue
        v = np.frombuffer(r["vector"], dtype=np.float32)
        sums[r["doc_id"]] = sums[r["doc_id"]] + v if r["doc_id"] in sums else v.copy()
    ids = [d["id"] for d in docs]
    with_vec = [i for i in ids if i in sums]
    edges: dict[tuple[str, str], float] = {}
    if len(with_vec) > 1:
        m = np.stack([sums[i] / (np.linalg.norm(sums[i]) + 1e-9) for i in with_vec])
        sim = m @ m.T
        np.fill_diagonal(sim, -1)
        for a, row in enumerate(sim):
            for b in np.argsort(-row)[:neighbours]:
                if row[b] >= min_cos:
                    key = tuple(sorted((with_vec[a], with_vec[int(b)])))
                    edges[key] = max(edges.get(key, 0.0), float(row[b]))
    by_shelf: dict[str, list[str]] = {}
    for d in docs:
        if d["id"] not in sums or not any(d["id"] in k for k in edges):
            by_shelf.setdefault(d["shelf_id"], []).append(d["id"])
    for members in by_shelf.values():                     # unlinked: a chain within the shelf
        for a, b in zip(members, members[1:]):
            edges.setdefault(tuple(sorted((a, b))), 0.3)
    return {
        "nodes": [{"id": d["id"], "title": d["title"], "shelf_id": d["shelf_id"], "kind": d["kind"],
                   "passages": d["chunks"], "used": d["used"], "embedded": d["id"] in sums,
                   "created": d["created"], "updated": d["updated"]} for d in docs],
        "edges": [{"a": a, "b": b, "w": round(w, 3)} for (a, b), w in edges.items()],
        "shelves": [{"id": s["id"], "name": s["name"], "documents": s["documents"]} for s in shelves()],
        "stats": stats(),
        "points": passage_points(),
    }
