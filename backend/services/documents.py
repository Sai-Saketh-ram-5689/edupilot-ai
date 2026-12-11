"""Document intelligence: register -> extract -> chunk -> embed -> index -> retrieve.

Works on any digital (text-layer) PDF, not just the demo files:
  * headings are detected from font size (larger than the body text), not from
    known chapter names;
  * running headers/footers (lines repeated on most pages) are removed;
  * chunks keep page number, chapter and section for citations.
Scanned PDFs without a text layer are reported as such (OCR is a documented extension).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import statistics
import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.db import models as m
from backend.services.common import DomainError, new_id

EMBED_MODEL = "BAAI/bge-small-en-v1.5"
DEFAULT_CHUNK_CHARS = 900
DEFAULT_OVERLAP_CHARS = 150
ALLOWED_TYPES = {".pdf": "pdf", ".csv": "csv", ".xlsx": "xlsx"}
MAGIC = {"pdf": b"%PDF", "xlsx": b"PK\x03\x04"}


# ---------------------------------------------------------------------------- registration
def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def validate_upload(filename: str, head: bytes, size: int) -> str:
    """Return the doc type or raise DomainError. `head` = first bytes of the file."""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_TYPES:
        raise DomainError(f"Unsupported file type '{ext or 'none'}'. Upload a PDF, CSV or XLSX file.")
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    if size > max_bytes:
        raise DomainError(f"File is too large ({size / 1e6:.1f} MB). The limit is {get_settings().max_upload_mb} MB.")
    if size == 0:
        raise DomainError("The file is empty.")
    doc_type = ALLOWED_TYPES[ext]
    if doc_type in MAGIC and not head.startswith(MAGIC[doc_type]):
        raise DomainError(f"The file content does not look like a valid {doc_type.upper()} file.")
    if doc_type == "csv":
        try:
            head.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DomainError("The CSV file is not valid UTF-8 text.") from exc
    return doc_type


def register_file(session: Session, src: Path, filename: str, purpose: str | None = None,
                  synthetic: bool = False, subject_id: str | None = None) -> tuple[m.Document, bool]:
    """Store a file and create its Document row. Returns (document, is_duplicate).

    Duplicate detection is by SHA-256 of the content, so re-uploading the same file under
    another name returns the existing document instead of indexing it twice.
    """
    with src.open("rb") as f:
        head = f.read(16)
    doc_type = validate_upload(filename, head, src.stat().st_size)
    digest = sha256_of(src)
    existing = session.scalars(select(m.Document).where(m.Document.sha256 == digest)).first()
    if existing:
        return existing, True
    settings = get_settings()
    doc_id = new_id("DOC")
    dest = settings.uploads_dir / f"{doc_id}{Path(filename).suffix.lower()}"
    if src.resolve() != dest.resolve():
        shutil.copyfile(src, dest)
    doc = m.Document(
        id=doc_id, filename=Path(filename).name[:250], stored_path=str(dest), doc_type=doc_type,
        purpose=purpose or ("content" if doc_type == "pdf" else "submissions"),
        sha256=digest, synthetic=synthetic, subject_id=subject_id, status="uploaded",
    )
    session.add(doc)
    session.flush()
    return doc, False


def get_document(session: Session, document_id: str) -> m.Document:
    doc = session.get(m.Document, document_id.strip().upper())
    if doc is None:
        known = [d.id for d in session.scalars(select(m.Document).order_by(m.Document.uploaded_at.desc())).all()][:8]
        raise DomainError(f"Unknown document_id '{document_id}'. Known documents: {', '.join(known) or 'none'}.")
    return doc


# ---------------------------------------------------------------------------- extraction
@dataclass
class Block:
    page: int
    text: str
    size: float
    bold: bool


def _page_blocks(pdf_path: Path) -> tuple[list[Block], int]:
    import pymupdf

    blocks: list[Block] = []
    with pymupdf.open(pdf_path) as doc:
        pages = doc.page_count
        for pno, page in enumerate(doc, start=1):
            for b in page.get_text("dict")["blocks"]:
                for line in b.get("lines", []):
                    spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                    if not spans:
                        continue
                    text = " ".join(s["text"].strip() for s in spans)
                    size = max(s["size"] for s in spans)
                    bold = any("bold" in s.get("font", "").lower() or (s.get("flags", 0) & 16) for s in spans)
                    blocks.append(Block(pno, text, size, bold))
    return blocks, pages


def _strip_running_lines(blocks: list[Block], pages: int) -> list[Block]:
    """Drop headers/footers: lines (ignoring digits) that repeat on >= 50% of pages."""
    if pages < 3:
        return blocks
    def norm(t: str) -> str:
        return re.sub(r"\d+", "#", t.strip().lower())

    per_page = Counter()
    for key in {(b.page, norm(b.text)) for b in blocks}:
        per_page[key[1]] += 1
    repeated = {k for k, n in per_page.items() if n >= max(2, pages // 2)}
    return [b for b in blocks if norm(b.text) not in repeated]


@dataclass
class Section:
    chapter: str | None
    section: str | None
    page: int
    text: str
    page_marks: list[tuple[int, int]] | None = None  # (char offset in text, page) where a new page starts

    def page_at(self, offset: int) -> int:
        page = self.page
        for off, pno in self.page_marks or []:
            if off <= offset:
                page = pno
        return page


def extract_sections(pdf_path: Path) -> tuple[list[Section], int]:
    blocks, pages = _page_blocks(pdf_path)
    if not blocks:
        raise DomainError("No extractable text found. The PDF may be scanned images; OCR is not enabled yet.")
    blocks = _strip_running_lines(blocks, pages)
    body = statistics.median(b.size for b in blocks)
    sizes = sorted({round(b.size, 1) for b in blocks if b.size > body * 1.12}, reverse=True)
    chapter_size = sizes[0] if sizes else None

    sections: list[Section] = []
    chapter = section = None
    buf: list[str] = []
    marks: list[tuple[int, int]] = []
    start_page = 1

    def flush() -> None:
        nonlocal buf, marks
        text = " ".join(buf)
        if text.strip():
            sections.append(Section(chapter, section, start_page, text, marks))
        buf, marks = [], []

    for b in blocks:
        is_heading = b.size > body * 1.12 and len(b.text) < 120
        if is_heading:
            flush()
            if chapter_size and round(b.size, 1) >= chapter_size and len(sizes) > 1:
                chapter, section = re.sub(r"^(chapter\s*\d+\s*[:.-]\s*)", "", b.text, flags=re.IGNORECASE).strip(), None
            else:
                section = b.text.strip()
            start_page = b.page
            continue
        if not buf:
            start_page = b.page
        elif b.page != (marks[-1][1] if marks else start_page):
            marks.append((len(" ".join(buf)) + 1, b.page))
        buf.append(b.text)
    flush()
    return sections, pages


def chunk_sections(sections: list[Section], chunk_chars: int = DEFAULT_CHUNK_CHARS,
                   overlap_chars: int = DEFAULT_OVERLAP_CHARS) -> list[Section]:
    """Split each section into ~chunk_chars pieces on sentence boundaries, with overlap."""
    if not 200 <= chunk_chars <= 4000 or not 0 <= overlap_chars < chunk_chars // 2:
        raise DomainError("chunk_chars must be 200-4000 and overlap_chars less than half of it.")
    out: list[Section] = []
    for sec in sections:
        cur, cur_start, pos = "", 0, 0
        for match in re.finditer(r"[^.!?]+[.!?]*\s*", sec.text):
            sent = match.group(0)
            if cur and len(cur) + len(sent) > chunk_chars:
                out.append(Section(sec.chapter, sec.section, sec.page_at(cur_start), cur.strip()))
                tail = cur[-overlap_chars:] if overlap_chars else ""
                if " " in tail:  # start the overlap on a word boundary
                    tail = tail[tail.index(" ") + 1:]
                cur_start = pos - len(tail)
                cur = tail
            if not cur:
                cur_start = pos
            cur += sent
            pos = match.end()
        if cur.strip():
            out.append(Section(sec.chapter, sec.section, sec.page_at(cur_start), cur.strip()))
    return out


# ---------------------------------------------------------------------------- embeddings + index
_embedder = None
_embed_lock = threading.Lock()


def embed(texts: list[str]) -> np.ndarray:
    global _embedder
    with _embed_lock:
        if _embedder is None:
            from fastembed import TextEmbedding

            from backend.config import PROJECT_ROOT

            cache = PROJECT_ROOT / ".cache" / "fastembed"  # shared by app and tests (not per DATA_DIR)
            _embedder = TextEmbedding(EMBED_MODEL, cache_dir=str(cache))
        vecs = np.array(list(_embedder.embed(texts)), dtype="float32")
    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    return vecs / np.clip(norms, 1e-9, None)


def _index_path(doc_id: str) -> Path:
    return get_settings().index_dir / f"{doc_id}.faiss"


def ingest(session: Session, document_id: str, chunk_chars: int = DEFAULT_CHUNK_CHARS,
           overlap_chars: int = DEFAULT_OVERLAP_CHARS, force: bool = False) -> dict[str, Any]:
    import faiss

    doc = get_document(session, document_id)
    if doc.doc_type != "pdf":
        raise DomainError(f"{doc.id} is a {doc.doc_type.upper()} file; only PDFs can be indexed for content search.")
    if doc.status == "indexed" and not force and _index_path(doc.id).exists():
        return {**outline(session, doc.id), "already_indexed": True}
    try:
        sections, pages = extract_sections(Path(doc.stored_path))
    except DomainError as exc:
        doc.status, doc.error = "failed", str(exc)
        raise
    chunks = chunk_sections(sections, chunk_chars, overlap_chars)
    session.query(m.DocumentChunk).filter_by(document_id=doc.id).delete()
    rows = [m.DocumentChunk(document_id=doc.id, chunk_index=i, chapter=c.chapter, section=c.section,
                            page=c.page, text=c.text) for i, c in enumerate(chunks)]
    session.add_all(rows)
    session.flush()
    vecs = embed([f"{r.section or ''}. {r.text}" for r in rows])
    index = faiss.IndexIDMap(faiss.IndexFlatIP(vecs.shape[1]))
    index.add_with_ids(vecs, np.array([r.id for r in rows], dtype="int64"))
    faiss.write_index(index, str(_index_path(doc.id)))
    doc.status, doc.error = "indexed", None
    doc.page_count, doc.chunk_count = pages, len(rows)
    doc.title = next((c.chapter for c in chunks if c.chapter), None) or Path(doc.filename).stem
    return {**outline(session, doc.id), "already_indexed": False,
            "chunking": {"chunk_chars": chunk_chars, "overlap_chars": overlap_chars}}


def outline(session: Session, document_id: str) -> dict[str, Any]:
    doc = get_document(session, document_id)
    rows = session.execute(
        select(m.DocumentChunk.chapter, m.DocumentChunk.section, m.DocumentChunk.page)
        .where(m.DocumentChunk.document_id == doc.id).order_by(m.DocumentChunk.chunk_index)
    ).all()
    chapters: dict[str, dict[str, int]] = {}
    for ch, sec, page in rows:
        sections = chapters.setdefault(ch or "(untitled)", {})
        if sec and sec not in sections:
            sections[sec] = page
    return {
        "document_id": doc.id, "filename": doc.filename, "title": doc.title, "status": doc.status,
        "pages": doc.page_count, "chunks": doc.chunk_count,
        "chapters": [{"chapter": ch, "sections": [{"section": s, "page": p} for s, p in secs.items()]}
                     for ch, secs in chapters.items()],
    }


def retrieve(session: Session, query: str, document_ids: list[str] | None = None, chapter: str | None = None,
             top_k: int = 5) -> list[dict[str, Any]]:
    import faiss

    if not query.strip():
        raise DomainError("Query must not be empty.")
    q = select(m.Document).where(m.Document.status == "indexed", m.Document.purpose == "content")
    if document_ids:
        ids = [get_document(session, d).id for d in document_ids]
        q = q.where(m.Document.id.in_(ids))
    docs = session.scalars(q).all()
    if not docs:
        raise DomainError("No indexed content documents are available. Upload a textbook PDF first.")
    qvec = embed([query])
    hits: list[tuple[float, int]] = []
    for d in docs:
        path = _index_path(d.id)
        if not path.exists():
            continue
        index = faiss.read_index(str(path))
        scores, ids = index.search(qvec, min(top_k * 4, index.ntotal))
        hits.extend((float(s), int(i)) for s, i in zip(scores[0], ids[0], strict=True) if i != -1)
    hits.sort(reverse=True)
    by_id = {c.id: c for c in session.scalars(select(m.DocumentChunk).where(
        m.DocumentChunk.id.in_([i for _, i in hits]))).all()}
    doc_names = {d.id: d.filename for d in docs}
    results = []
    for score, cid in hits:
        c = by_id.get(cid)
        if c is None:
            continue
        if chapter and (not c.chapter or chapter.lower() not in c.chapter.lower()):
            continue
        results.append({"chunk_id": c.id, "document_id": c.document_id, "filename": doc_names.get(c.document_id),
                        "chapter": c.chapter, "section": c.section, "page": c.page,
                        "score": round(score, 3), "text": c.text})
        if len(results) >= top_k:
            break
    return results


def list_documents(session: Session, purpose: str | None = None) -> list[dict[str, Any]]:
    q = select(m.Document).order_by(m.Document.uploaded_at.desc())
    if purpose:
        q = q.where(m.Document.purpose == purpose)
    return [{"document_id": d.id, "filename": d.filename, "type": d.doc_type, "purpose": d.purpose,
             "status": d.status, "pages": d.page_count, "chunks": d.chunk_count, "synthetic": d.synthetic,
             "title": d.title, "error": d.error} for d in session.scalars(q).all()]


def json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))
