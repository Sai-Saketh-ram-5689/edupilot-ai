"""Assessment & Question Papers MCP server (stdio).

Blueprints (marks/difficulty/topic per question) are computed deterministically here;
generated questions are validated here (MCQ shape, rubric sums, totals, difficulty
shares, near-duplicates) before they are stored. Ready papers are exported as PDFs.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, Field

from backend.db.session import session_scope
from backend.mcp_servers.common import (
    ToolOutput,
    configure_server_logging,
    domain_errors_as_tool_errors,
)
from backend.services import assessment as svc

log = configure_server_logging("assessment")

mcp = MCPServer(
    name="assessment",
    title="Assessment & Question Papers",
    instructions="Build question-paper blueprints, validate and store generated questions, export papers and answer keys.",
)


class RubricItem(BaseModel):
    criterion: str
    marks: float


class GeneratedQuestion(BaseModel):
    number: int
    text: str
    options: list[str] = Field(default_factory=list, description="MCQ only: exactly 4 options (A-D order).")
    correct_option: str = Field(default="", description="MCQ only: A, B, C or D.")
    answer_key: str = Field(default="", description="Model answer (descriptive) or explanation (MCQ).")
    rubric: list[RubricItem] = Field(default_factory=list, description="Descriptive only; marks must sum to the question's marks.")
    source_chunk_ids: list[int] = Field(default_factory=list, description="Textbook chunk IDs the question is based on.")


Difficulty = Literal["easy", "balanced", "hard", "harder", "easier"]


def _paper_summary(res: dict[str, Any], verb: str) -> str:
    if res.get("status") == "ready":
        return (f"{verb} {res['exam_id']}: all questions passed validation; paper and answer key exported as PDFs.")
    parts = [f"{verb} {res['exam_id']} is still a draft: {len(res.get('missing', []))} question(s) missing."]
    if res.get("issues"):
        parts.append("Rejected: " + "; ".join(f"Q{i['number']}: {', '.join(i['problems'])}" for i in res["issues"]))
    if res.get("paper_problems"):
        parts.append("Paper checks failed: " + "; ".join(res["paper_problems"]))
    return " ".join(parts)


@mcp.tool()
@domain_errors_as_tool_errors
def create_paper_blueprint(
    total_marks: Annotated[int | None, Field(ge=10, le=100, description="Default 50 for a new paper; "
                                                                        "unchanged for a new version.")] = None,
    chapters: Annotated[list[str] | None, Field(description="Chapter names; omit for the full syllabus.")] = None,
    difficulty: Annotated[Difficulty | None, Field(description="Default 'balanced'; 'harder'/'easier' shift an "
                                                               "existing paper's mix.")] = None,
    mcq_count: Annotated[int | None, Field(ge=0, le=60)] = None,
    short_count: Annotated[int | None, Field(ge=0, le=30)] = None,
    long_count: Annotated[int | None, Field(ge=0, le=15)] = None,
    marks_per_type: Annotated[dict[str, float] | None, Field(description="e.g. {'mcq': 1, 'short': 3, 'long': 5}")] = None,
    based_on_exam_id: Annotated[str | None, Field(description="Derive from an existing generated paper (new version).")] = None,
    subject: str = "Physics",
    conversation_id: str | None = None,
) -> ToolOutput:
    """Create a draft exam with a deterministic blueprint: question slots with type, marks, difficulty,
    chapter and topic. 'harder'/'easier' shift the difficulty mix of `based_on_exam_id`."""
    with session_scope() as s:
        parent = None
        avoid = False
        if based_on_exam_id:
            bp, parent = svc.derive_blueprint(s, based_on_exam_id, total_marks, difficulty, chapters,
                                              {"mcq": mcq_count, "short": short_count, "long": long_count})
            avoid = (bp["total_marks"] == parent.spec["total_marks"] and bp["difficulty"] == parent.spec["difficulty"]
                     and bp["chapters"] == parent.spec["chapters"])  # "another version": must not repeat questions
        else:
            level = {"harder": "hard", "easier": "easy", None: "balanced"}.get(difficulty, difficulty)
            bp = svc.build_blueprint(subject, chapters, total_marks or 50, level, mcq_count, short_count,
                                     long_count, marks_per_type)
        exam = svc.create_draft(s, bp, conversation_id, parent, avoid)
        exam_id, version = exam.id, exam.version
    c = bp["counts"]
    return ToolOutput(
        summary=(f"Draft {exam_id} (v{version}): {bp['total_marks']} marks = {c['mcq']} MCQ + {c['short']} short + "
                 f"{c['long']} long; difficulty marks {bp['difficulty_marks']}; chapters: {', '.join(bp['chapters'])}."
                 + (f" {bp['note']}" if bp.get("note") else "")),
        data={"exam_id": exam_id, "version": version, "avoid_previous_questions": avoid, **bp},
        context_updates={"current_paper_id": exam_id})


@mcp.tool()
@domain_errors_as_tool_errors
def save_question_paper(
    exam_id: str,
    questions: list[GeneratedQuestion],
    conversation_id: str | None = None,
) -> ToolOutput:
    """Validate generated questions against the draft's blueprint and store the valid ones.
    Returns per-question problems for the rejected ones. When every slot is valid the paper
    becomes 'ready' and the question paper + answer key PDFs are exported."""
    with session_scope() as s:
        res = svc.save_questions(s, exam_id, [q.model_dump() for q in questions], conversation_id)
    return ToolOutput(summary=_paper_summary(res, "Paper"), data=res,
                      context_updates={"current_paper_id": res["exam_id"],
                                       **({"generated_artifact_ids": [a["artifact_id"] for a in res["artifacts"]]}
                                          if res.get("artifacts") else {})})


@mcp.tool()
@domain_errors_as_tool_errors
def replace_question(
    exam_id: str,
    number: int,
    question: GeneratedQuestion,
    conversation_id: str | None = None,
) -> ToolOutput:
    """Create a new version of a paper with question `number` replaced (same marks, type and difficulty)."""
    with session_scope() as s:
        res = svc.replace_question(s, exam_id, number, question.model_dump(), conversation_id)
    return ToolOutput(summary=_paper_summary(res, f"Replaced Q{number}; new version"), data=res,
                      context_updates={"current_paper_id": res["exam_id"]})


@mcp.tool()
@domain_errors_as_tool_errors
def get_question_paper(
    exam_id: Annotated[str, Field(description="Generated exam ID, e.g. 'EXM-GEN-1A2B3C'.")],
    include_answers: bool = False,
) -> ToolOutput:
    """Show a question paper (questions, marks, difficulty, sources, download links)."""
    with session_scope() as s:
        view = svc.paper_view(s, exam_id, include_answers)
    return ToolOutput(summary=f"{view['exam_id']} '{view['title']}' ({view['status']}, v{view['version']}): "
                              f"{len(view['questions'])} questions, {view['total_marks']:g} marks.",
                      data=view, display="exam")


@mcp.tool()
@domain_errors_as_tool_errors
def get_paper_downloads(
    exam_id: Annotated[str, Field(description="Generated exam ID.")],
    which: Literal["both", "question_paper", "answer_key"] = "both",
) -> ToolOutput:
    """Download links for a generated paper's PDF and/or its answer key."""
    with session_scope() as s:
        arts = svc.paper_artifacts(s, svc.get_exam(s, exam_id).id)
    if which != "both":
        arts = [a for a in arts if a["kind"] == which]
    seen, unique = set(), []
    for a in arts:  # latest per kind
        if a["kind"] not in seen:
            seen.add(a["kind"])
            unique.append(a)
    if not unique:
        raise svc.DomainError(f"No exported files for {exam_id} yet (the paper may still be a draft).")
    return ToolOutput(summary="Downloads: " + ", ".join(f"{a['kind']} ({a['filename']})" for a in unique) + ".",
                      data={"artifacts": unique}, display="downloads")


@mcp.tool()
@domain_errors_as_tool_errors
def list_generated_papers(conversation_id: str | None = None) -> ToolOutput:
    """Recently generated question papers with their versions and status."""
    with session_scope() as s:
        rows = svc.list_generated(s, conversation_id)
    return ToolOutput(summary=f"{len(rows)} generated papers.", data={"papers": rows}, display="table")


if __name__ == "__main__":
    log.info("starting assessment MCP server (stdio)")
    mcp.run("stdio")
