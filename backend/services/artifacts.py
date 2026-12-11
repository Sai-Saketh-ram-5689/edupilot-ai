"""Generated downloadable files (PDF/XLSX/CSV) and their metadata rows."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.db import models as m
from backend.services.common import DomainError, new_id

MIME = {".pdf": "application/pdf", ".csv": "text/csv",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


def export_path(filename: str) -> Path:
    """A path inside the exports folder (the only folder downloads are served from)."""
    safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in filename)
    return get_settings().exports_dir / safe


def register(session: Session, kind: str, title: str, path: Path, conversation_id: str | None = None,
             meta: dict[str, Any] | None = None) -> m.Artifact:
    art = m.Artifact(id=new_id("ART"), kind=kind, title=title[:250], path=str(path),
                     mime_type=MIME.get(path.suffix.lower(), "application/octet-stream"),
                     conversation_id=conversation_id, meta=meta or {})
    session.add(art)
    session.flush()
    return art


def describe(art: m.Artifact) -> dict[str, Any]:
    return {"artifact_id": art.id, "kind": art.kind, "title": art.title, "filename": Path(art.path).name,
            "download_url": f"/api/artifacts/{art.id}/download", "meta": art.meta or {}}


def get(session: Session, artifact_id: str) -> m.Artifact:
    art = session.get(m.Artifact, artifact_id.strip().upper())
    if art is None:
        raise DomainError(f"Unknown artifact '{artifact_id}'.")
    return art


def list_for(session: Session, conversation_id: str | None = None, kind: str | None = None,
             limit: int = 50) -> list[dict[str, Any]]:
    q = select(m.Artifact).order_by(m.Artifact.created_at.desc(), m.Artifact.id).limit(limit)
    if conversation_id:
        q = q.where(m.Artifact.conversation_id == conversation_id)
    if kind:
        q = q.where(m.Artifact.kind == kind)
    return [describe(a) for a in session.scalars(q).all()]
