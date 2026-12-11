"""Human-in-the-loop approvals.

The LLM can only *propose* an external action: a row in `approvals` with status
"pending". The decision is made by the teacher through the REST API (never by
the model), and execution happens in the owning MCP server's host-only
`execute_approved_action` tool, which re-checks the status. Status changes use
conditional UPDATEs, so double-clicks and retries cannot execute an action twice.

    pending -> approved -> executed | failed
    pending -> rejected | cancelled | superseded
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.db import models as m
from backend.services.common import DomainError, new_id

# Which MCP server executes which action type (used by the REST approval endpoint).
EXECUTING_SERVER = {"schedule_session": "coordination", "send_notifications": "coordination",
                    "finalise_marks": "evaluation"}
OPEN_STATUSES = ("pending", "approved")


def _key(conversation_id: str | None, action_type: str, payload: dict[str, Any]) -> str:
    raw = json.dumps({"c": conversation_id, "a": action_type, "p": payload}, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def propose(session: Session, conversation_id: str | None, action_type: str, title: str,
            payload: dict[str, Any], dedupe_fields: dict[str, Any] | None = None) -> tuple[m.Approval, bool]:
    """Create a pending approval, or return the identical open one (duplicate prevention).

    `dedupe_fields` = the part of the payload that defines "the same action" (defaults to all of it).
    Returns (approval, is_duplicate).
    """
    key = _key(conversation_id, action_type, dedupe_fields if dedupe_fields is not None else payload)
    existing = session.scalars(select(m.Approval).where(m.Approval.idempotency_key.like(f"{key}%"))
                               .order_by(m.Approval.created_at.desc())).all()
    for ex in existing:
        if ex.status in (*OPEN_STATUSES, "executed"):
            return ex, True
    appr = m.Approval(id=new_id("APR"), conversation_id=conversation_id, action_type=action_type, title=title,
                      payload=payload, status="pending",
                      idempotency_key=key if not existing else f"{key}:{len(existing)}")
    session.add(appr)
    session.flush()
    return appr, False


def get(session: Session, approval_id: str) -> m.Approval:
    appr = session.get(m.Approval, approval_id.strip().upper())
    if appr is None:
        raise DomainError(f"Unknown approval '{approval_id}'.")
    return appr


def transition(session: Session, approval_id: str, from_statuses: tuple[str, ...], to_status: str,
               by: str | None = None) -> m.Approval:
    """Atomic compare-and-set status change. Raises DomainError if the approval is not in `from_statuses`."""
    values: dict[str, Any] = {"status": to_status}
    if to_status in ("approved", "rejected", "cancelled"):
        values.update(decided_at=datetime.now(), decided_by=by)
    res = session.execute(update(m.Approval)
                          .where(m.Approval.id == approval_id, m.Approval.status.in_(from_statuses))
                          .values(**values))
    appr = get(session, approval_id)
    session.refresh(appr)
    if res.rowcount == 0:
        raise DomainError(f"Approval {appr.id} is already {appr.status}; nothing was changed.")
    return appr


def mark_result(session: Session, appr: m.Approval, ok: bool, result: dict[str, Any]) -> None:
    appr.status = "executed" if ok else "failed"
    appr.executed_at = datetime.now()
    appr.result = result
    session.flush()


def open_for(session: Session, conversation_id: str | None, action_types: tuple[str, ...] | None = None,
             statuses: tuple[str, ...] = ("pending",)) -> list[m.Approval]:
    q = (select(m.Approval).where(m.Approval.conversation_id == conversation_id, m.Approval.status.in_(statuses))
         .order_by(m.Approval.created_at.desc(), m.Approval.id))
    if action_types:
        q = q.where(m.Approval.action_type.in_(action_types))
    return list(session.scalars(q).all())


def describe(appr: m.Approval) -> dict[str, Any]:
    return {"approval_id": appr.id, "action_type": appr.action_type, "title": appr.title, "status": appr.status,
            "payload": appr.payload, "result": appr.result,
            "created_at": str(appr.created_at) if appr.created_at else None,
            "decided_at": str(appr.decided_at) if appr.decided_at else None}
