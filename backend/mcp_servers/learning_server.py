"""Personalised Learning MCP server (stdio).

Deterministic learning-gap analysis from question-level marks, and worksheet /
revision-plan generation as PDFs. `create_worksheets` is called by the host's
worksheet skill (which first retrieves textbook passages from the documents server).
"""

from __future__ import annotations

from typing import Annotated

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from backend.db.session import session_scope
from backend.mcp_servers.common import (
    ToolOutput,
    configure_server_logging,
    domain_errors_as_tool_errors,
)
from backend.services import learning as svc

log = configure_server_logging("learning")

mcp = MCPServer(
    name="learning",
    title="Personalised Learning",
    instructions="Find each student's weak topics and build individual worksheets and revision plans.",
)

StudentIds = Annotated[list[str], Field(
    description="Student IDs. Pass ['@selected'] to use the currently selected student group.")]
ExamId = Annotated[str | None, Field(description="Exam ID, e.g. 'EXM-PHY10-MID'. Omit for the latest exam of the subject.")]
Subject = Annotated[str | None, Field(description="Subject name, e.g. 'Physics'.")]


@mcp.tool()
@domain_errors_as_tool_errors
def identify_learning_gaps(
    student_ids: StudentIds,
    exam_id: ExamId = None,
    subject: Subject = "Physics",
    max_topics: Annotated[int, Field(ge=1, le=5, description="Weak topics to report per student.")] = 3,
    conversation_id: str | None = None,
) -> ToolOutput:
    """Each student's weakest topics (from question-level marks), the questions they lost
    marks on, and their score history/trend across the subject's exams."""
    with session_scope() as s:
        res = svc.learning_gaps(s, student_ids, exam_id, subject, max_topics, conversation_id)
    common = ", ".join(f"{t['topic']} ({t['students']})" for t in res["common_weak_topics"][:4])
    summary = (f"Learning gaps for {len(res['students'])} students in {res['exam_id']}. "
               f"Most common weak topics: {common or 'none'}.")
    if res["no_data"]:
        summary += f" {len(res['no_data'])} student(s) had no question-level marks (absent/not evaluated)."
    if res["reusable_batch_id"]:
        summary += (f" Worksheets for exactly these students already exist in this conversation "
                    f"(batch {res['reusable_batch_id']}) and the exam's final marks are unchanged since then.")
    table = [{"student_id": x["student_id"], "name": x["name"], "class_id": x["class_id"],
              "exam_percentage": x["exam_percentage"], "trend": x["trend"],
              "weak_topics": ", ".join(f"{t['topic']} ({t['percentage']}%)" for t in x["weak_topics"])}
             for x in res["students"]]
    return ToolOutput(summary=summary, display="table",
                      data={"exam_id": res["exam_id"], "students": table, "details": res["students"],
                            "no_data": res["no_data"], "common_weak_topics": res["common_weak_topics"],
                            "reusable_batch_id": res["reusable_batch_id"]},
                      context_updates={"current_exam_id": res["exam_id"]})


@mcp.tool()
@domain_errors_as_tool_errors
def create_worksheets(
    student_ids: StudentIds,
    exam_id: ExamId = None,
    subject: Subject = "Physics",
    references: Annotated[dict[str, list[int]] | None, Field(
        description="Textbook chunk IDs per topic (from retrieve_academic_content) to cite as reading.")] = None,
    notes: Annotated[dict[str, str] | None, Field(
        description="Optional personal note per student ID; a factual template is used when missing.")] = None,
    conversation_id: str | None = None,
) -> ToolOutput:
    """Create one personalised worksheet PDF (focus topics, textbook reading with page numbers,
    practice questions, retry questions, 5-day plan) per student, plus a combined PDF."""
    with session_scope() as s:
        res = svc.create_worksheets(s, student_ids, exam_id, subject, references, notes, conversation_id)
    n = len(res["worksheets"])
    summary = f"Created {n} personalised worksheets (batch {res['batch_id']}) from {res['exam_id']}."
    if res["skipped"]:
        summary += f" Skipped {len(res['skipped'])} student(s) without question-level marks."
    return ToolOutput(summary=summary, display="worksheets", data=res,
                      context_updates={"generated_artifact_ids": [w["artifact_id"] for w in res["worksheets"]]
                                       + [res["bundle"]["artifact_id"]],
                                       "worksheet_batch_id": res["batch_id"]})


@mcp.tool()
@domain_errors_as_tool_errors
def list_worksheets(
    student_ids: Annotated[list[str] | None, Field(
        description="Optional filter: student IDs or ['@selected'].")] = None,
    batch_id: Annotated[str | None, Field(description="Worksheet batch ID; omit for the latest batch in this conversation.")] = None,
    conversation_id: str | None = None,
) -> ToolOutput:
    """Show previously generated worksheets with download links (latest batch by default)."""
    with session_scope() as s:
        res = svc.list_worksheets(s, conversation_id, batch_id, student_ids)
    return ToolOutput(summary=f"{len(res['worksheets'])} worksheets in batch {res['batch_id']}.",
                      display="worksheets", data=res)


if __name__ == "__main__":
    log.info("starting learning MCP server (stdio)")
    mcp.run("stdio")
