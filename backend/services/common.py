"""Shared helpers for domain services: errors, normalisers, ID generation."""

from __future__ import annotations

import re
import secrets

from sqlalchemy.orm import Session

from backend.db import models as m

# Exact wording the chat shows when an exam only has provisional (not yet approved) marks.
NO_FINAL_MARKS = "This exam has no finalised marks yet"


class DomainError(Exception):
    """A business-rule error whose message is safe and useful to show the LLM/user.

    MCP servers convert it into a ToolError so the model can read the message and
    correct its next call (e.g. "Unknown exam_id 'X'. Available: ...").
    """


_SUBJECT_ALIASES = {
    "phy": "PHY", "physics": "PHY",
    "che": "CHE", "chem": "CHE", "chemistry": "CHE",
    "mat": "MAT", "math": "MAT", "maths": "MAT", "mathematics": "MAT",
    "bio": "BIO", "biology": "BIO",
    "eng": "ENG", "english": "ENG",
}


def normalise_subject(subject: str | None) -> str | None:
    if subject is None or not subject.strip():
        return None
    key = subject.strip().lower()
    if key in _SUBJECT_ALIASES:
        return _SUBJECT_ALIASES[key]
    raise DomainError(
        f"Unknown subject '{subject}'. Valid subjects: Physics, Chemistry, Mathematics, Biology, English."
    )


def normalise_class_ids(session: Session, class_ids: list[str] | None) -> list[str] | None:
    """Accept '10-B', '10B', 'B', 'Section B', 'class 10 b' -> '10-B'."""
    if not class_ids:
        return None
    valid = {c.id for c in session.query(m.SchoolClass).all()}
    out: list[str] = []
    for raw in class_ids:
        token = re.sub(r"(?i)\b(class|section|grade)\b", " ", raw).strip().upper()
        token = re.sub(r"[\s_]+", "", token)
        if re.fullmatch(r"[A-Z]", token):
            token = f"10-{token}"
        elif re.fullmatch(r"\d{1,2}[A-Z]", token):
            token = f"{token[:-1]}-{token[-1]}"
        if token not in valid:
            raise DomainError(f"Unknown class/section '{raw}'. Valid: {', '.join(sorted(valid))}.")
        if token not in out:
            out.append(token)
    return out


def new_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(3).upper()}"
