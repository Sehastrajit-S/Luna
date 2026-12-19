"""Getting things into the library: files, web pages, pasted text, chat attachments and notes.

Every path ends in store.add_document() with the text split into labelled sections (page,
slide, sheet, heading), so a passage found later can say where in the document it was.
"""
from __future__ import annotations

import logging
import re
from urllib.parse import urlparse

import httpx

from server.services.files.extract import IMAGE_EXT, UnsupportedFile, extension_of, extract_file
from server.services.knowledge import store

logger = logging.getLogger(__name__)

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
MAX_PAGE_BYTES = 15 * 1024 * 1024
_DROP_TAGS = ("script", "style", "noscript", "svg", "nav", "header", "footer", "aside", "form", "iframe", "button",
              "figure", "template", "dialog")
_BLOCKS = {"h1", "h2", "h3", "h4", "p", "li", "pre", "blockquote", "td", "th", "dt", "dd", "figcaption"}


def _kick() -> None:
    from server.services.knowledge.search import kick_embedding
    kick_embedding()


async def add_file(data: bytes, filename: str, shelf_id: str = "documents") -> dict:
    """A PDF, Word, slides, spreadsheet, text or image file."""
    ext = extension_of(filename)
    if ext in IMAGE_EXT:
        from server.services.files.service import _describe_image
        extracted = await _describe_image(data, ext)
    else:
        extracted = extract_file(data, filename)         # UnsupportedFile carries a message for the user
    sections = [(s.label, s.text) for s in extracted.sections]
    if extracted.overview:
        sections.insert(0, ("overview", extracted.overview))
    title = re.sub(r"[_-]+", " ", filename.rsplit(".", 1)[0]).strip() or filename
    doc = store.add_document(shelf_id=shelf_id, title=title, sections=sections, source_type="file", source=filename,
                             mime=extracted.mime_type, kind=extracted.kind, pages=extracted.page_count,
                             file_bytes=data, file_ext=ext)
    _kick()
    return doc


_SPACE_BEFORE = re.compile(r"\s+([,.;:!?)\]])")
_SPACE_AFTER = re.compile(r"([(\[])\s+")

def readable_html(html: str) -> tuple[str, list[tuple[str, str]]]:
    """(title, sections) from a web page: the article's text, cut at its headings, without menus and footers."""
    from lxml import html as lxml_html

    tree = lxml_html.fromstring(html)
    title = ""
    for xpath in ('//meta[@property="og:title"]/@content', "//title/text()", "//h1//text()"):
        found = [t.strip() for t in tree.xpath(xpath) if t.strip()]
        if found:
            title = found[0]
            break
    for tag in _DROP_TAGS:
        for el in tree.xpath(f"//{tag}"):
            el.drop_tree()
    for el in tree.xpath('//*[@role="navigation" or @role="banner" or @role="contentinfo" or @aria-hidden="true"]'):
        el.drop_tree()
    candidates = tree.xpath("//article") or tree.xpath("//main") or tree.xpath('//*[@role="main"]') or tree.xpath("//body") or [tree]
    main = max(candidates, key=lambda el: len(el.text_content() or ""))
    sections: list[tuple[str, str]] = []
    label, lines = "", []

    def flush() -> None:
        text = "\n".join(lines).strip()
        if text:
            sections.append((label, text))

    for el in main.iter():
        tag = el.tag if isinstance(el.tag, str) else ""
        if tag not in _BLOCKS:
            continue
        if any(isinstance(a.tag, str) and a.tag in _BLOCKS - {"td", "th"} for a in el.iterancestors()):
            continue                                       # a <p> inside an <li> is read with the <li>
        text = " ".join(" ".join(el.itertext()).split())        # itertext: "Flour<br>water" stays two words
        text = _SPACE_BEFORE.sub(r"\1", _SPACE_AFTER.sub(r"\1", text))  # "vomiting ," -> "vomiting,"
        if not text:
            continue
        if tag in ("h1", "h2", "h3", "h4"):
            flush()
            label, lines = text[:80], []
        else:
            lines.append(f"- {text}" if tag == "li" else text)
    flush()
    if not sections:
        body = " ".join(main.text_content().split())
        if body:
            sections = [("", body)]
    return title, sections


async def add_url(url: str, shelf_id: str = "web", title: str = "") -> dict:
    """Save a web page (or a PDF behind a link)."""
    url = url.strip()
    if not re.match(r"^https?://", url):
        url = "https://" + url
    if not urlparse(url).netloc:
        raise ValueError("That isn't a web address")
    async with httpx.AsyncClient(timeout=httpx.Timeout(25.0, connect=8.0), follow_redirects=True,
                                 headers={"User-Agent": _UA, "Accept-Language": "en"}) as client:
        r = await client.get(url)
    if r.status_code >= 400:
        raise ValueError(f"The page answered {r.status_code}; it may need a login or block automated reads")
    if len(r.content) > MAX_PAGE_BYTES:
        raise ValueError("That page is too big to keep")
    ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
    final = str(r.url)
    name = urlparse(final).path.rsplit("/", 1)[-1] or urlparse(final).netloc
    if ctype == "application/pdf" or final.lower().endswith(".pdf"):
        extracted = extract_file(r.content, name if name.lower().endswith(".pdf") else f"{name}.pdf")
        sections = [(s.label, s.text) for s in extracted.sections]
        doc_title, kind, pages = title or name.rsplit(".", 1)[0], "pdf", extracted.page_count
    elif "html" in ctype or not ctype:
        page_title, sections = readable_html(r.text)
        doc_title, kind, pages = title or page_title or urlparse(final).netloc, "web", None
    elif ctype.startswith("text/"):
        sections, doc_title, kind, pages = [("", r.text)], title or name, "text", None
    else:
        raise UnsupportedFile(f"Can't read {ctype or 'that kind of'} pages")
    if sum(len(t) for _, t in sections) < 200:
        raise ValueError("Almost no text came back from that page; it may need a login or build itself with scripts")
    doc = store.add_document(shelf_id=shelf_id, title=doc_title, sections=sections, source_type="url", source=final,
                             mime=ctype or "text/html", kind=kind, pages=pages)
    _kick()
    return doc


def add_text(text: str, title: str = "", shelf_id: str = "documents", source: str = "") -> dict:
    """Pasted or dictated text."""
    doc = store.add_document(shelf_id=shelf_id, title=title, sections=[("", text)], source_type="text",
                             source=source, mime="text/plain", kind="text")
    _kick()
    return doc


def add_attachment(attachment, shelf_id: str = "documents") -> dict:
    """A file already attached in a chat (its text was extracted when it was uploaded)."""
    from server.services.files.service import load_extracted, original_path

    extracted = load_extracted(attachment.id)
    if extracted is None:
        raise ValueError(f"{attachment.filename} has no readable text")
    sections = [(s.label, s.text) for s in extracted.sections]
    if extracted.overview:
        sections.insert(0, ("overview", extracted.overview))
    path = original_path(attachment)
    data = path.read_bytes() if path.exists() and path.stat().st_size <= 30 * 1024 * 1024 else None
    doc = store.add_document(shelf_id=shelf_id, title=re.sub(r"[_-]+", " ", attachment.filename.rsplit(".", 1)[0]),
                             sections=sections, source_type="attachment", source=attachment.filename,
                             mime=attachment.mime_type, kind=attachment.kind, pages=attachment.page_count,
                             file_bytes=data, file_ext=path.suffix if data else "")
    _kick()
    return doc


# ── Notes app: every note is a document on the Notes shelf ────────────────────

def sync_note(note) -> dict | None:
    """Index a note after it is created or edited (replaced in place when its text changed)."""
    text = (note.body or "").strip()
    if not text and not (note.title or "").strip():
        store.delete_external(f"note:{note.id}")
        return None
    title = (note.title or "").strip() or text.splitlines()[0][:80]
    try:
        doc = store.add_document(shelf_id="notes", title=title, sections=[("", text or title)], source_type="note",
                                 source=f"note {note.id}", mime="text/plain", kind="note", external_id=f"note:{note.id}")
    except ValueError:
        return None
    if not doc.get("duplicate"):
        _kick()
    return doc


def remove_note(note_id: int) -> None:
    store.delete_external(f"note:{note_id}")


def sync_all_notes(db) -> int:
    """Bring the Notes shelf in line with the Notes app (startup): new and edited notes in, deleted ones out."""
    from server.models.database import Note

    notes = db.query(Note).all()
    changed = 0
    for n in notes:
        doc = sync_note(n)
        changed += bool(doc and not doc.get("duplicate"))
    alive = {f"note:{n.id}" for n in notes}
    for ext in store.external_ids("note:") - alive:
        store.delete_external(ext)
        changed += 1
    return changed
