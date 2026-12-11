"""Structured conversation state ("working memory") shared by all agents.

Chat history alone is not enough for follow-ups like "generate worksheets for
them": the model would have to re-read a table and re-type IDs. Instead, tools
propose `context_updates` and this reducer applies only whitelisted keys.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class AcademicContext(BaseModel):
    current_class_ids: list[str] = Field(default_factory=list)
    current_subject: str | None = None
    current_exam_id: str | None = None
    previous_exam_id: str | None = None
    selected_student_ids: list[str] = Field(default_factory=list)
    selection_description: str | None = None
    selection_criteria: dict[str, Any] | None = None
    document_ids: list[str] = Field(default_factory=list)
    generated_artifact_ids: list[str] = Field(default_factory=list)
    pending_approval_ids: list[str] = Field(default_factory=list)
    # refreshed from the database by the host at the start of every turn (never set by tools)
    pending_approvals: list[dict[str, Any]] = Field(default_factory=list)
    # teacher decisions made with the Approve / Reject buttons (outside the chat), newest first
    recent_decisions: list[dict[str, Any]] = Field(default_factory=list)
    worksheet_batch_id: str | None = None
    current_paper_id: str | None = None  # latest generated question paper
    current_submission_batch_id: str | None = None  # latest evaluated answer-sheet batch
    uploaded_files: list[dict[str, Any]] = Field(default_factory=list)
    active_workflow: str | None = None

    def for_prompt(self) -> str:
        """Compact JSON for prompts: IDs are summarised, not dumped."""
        d = self.model_dump(exclude_none=True)
        ids = d.pop("selected_student_ids", [])
        if ids:
            d["selected_students"] = {"count": len(ids), "first_ids": ids[:5],
                                      "reference_token": "@selected"}
        return str({k: v for k, v in d.items() if v not in ([], {}, "")})


ALLOWED_UPDATE_KEYS = {
    "current_subject", "current_exam_id", "previous_exam_id", "selected_student_ids",
    "selection_description", "selection_criteria", "current_class_ids", "worksheet_batch_id",
    "current_paper_id", "current_submission_batch_id",
}
APPEND_KEYS = {"document_ids", "generated_artifact_ids", "pending_approval_ids"}


def apply_updates(ctx: AcademicContext, updates: dict[str, Any] | None) -> list[str]:
    """Apply tool-proposed updates; returns the keys that changed."""
    changed: list[str] = []
    for key, value in (updates or {}).items():
        if key in ALLOWED_UPDATE_KEYS:
            if getattr(ctx, key) != value:
                setattr(ctx, key, value)
                changed.append(key)
        elif key in APPEND_KEYS:
            current: list[str] = getattr(ctx, key)
            new = [v for v in (value if isinstance(value, list) else [value]) if v not in current]
            if new:
                current.extend(new)
                changed.append(key)
        elif key == "remove_pending_approval_ids":
            ctx.pending_approval_ids = [a for a in ctx.pending_approval_ids if a not in value]
            changed.append("pending_approval_ids")
    return changed
