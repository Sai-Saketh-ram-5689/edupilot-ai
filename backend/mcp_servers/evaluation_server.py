"""Answer Evaluation MCP server (stdio).

Loads and validates answer files, grades MCQs deterministically, validates and stores
rubric scores produced by the host's LLM step, computes provisional results, and
finalises marks only through an approved `finalise_marks` action (host-only tool).
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, Field

from backend.db.session import session_scope
from backend.mcp_servers.common import (
    ToolOutput,
    configure_server_logging,
    domain_errors_as_tool_errors,
)
from backend.services import evaluation as svc

log = configure_server_logging("evaluation")

mcp = MCPServer(
    name="evaluation",
    title="Answer Evaluation",
    instructions="Load answer sheets, grade them against the answer key and rubric, and finalise marks after approval.",
)


class RubricScore(BaseModel):
    student_id: str
    criteria: list[float] = Field(description="Marks per rubric criterion, in rubric order.")
    feedback: str = ""
    confidence: float = Field(default=0.5, ge=0, le=1)


def _eval_summary(res: dict[str, Any]) -> str:
    tag = " [SYNTHETIC submissions]" if res["synthetic"] else ""
    text = (f"Batch {res['batch_id']}{tag}: {len(res['students'])} students graded for {res['exam_id']}, "
            f"average {res['average_percentage']}% (status: {res['status']}, marks are provisional until approved).")
    if res["needs_review"]:
        text += f" {len(res['needs_review'])} answers need manual review."
    return text


@mcp.tool()
@domain_errors_as_tool_errors
def create_synthetic_submissions(
    exam_id: str,
    class_id: Annotated[str, Field(description="Section whose students 'sit' the exam, e.g. '10-A'.")] = "10-A",
) -> ToolOutput:
    """Create a SYNTHETIC answer-sheet CSV for an exam (demo data, clearly labelled)."""
    with session_scope() as s:
        res = svc.synthetic_submissions(s, exam_id, class_id)
    return ToolOutput(summary=f"Created SYNTHETIC answer file {res['filename']} ({res['document_id']}) for "
                              f"{res['students']} students of {res['class_id']}.", data=res)


@mcp.tool()
@domain_errors_as_tool_errors
def load_submissions(document_id: str, exam_id: str, conversation_id: str | None = None) -> ToolOutput:
    """Parse and validate an uploaded CSV/XLSX of answers (student_id, Q1..Qn) into a submission batch."""
    with session_scope() as s:
        res = svc.load_submissions(s, document_id, exam_id, conversation_id)
    issues = "; ".join(i["detail"] for i in res["issues"]) or "no issues"
    return ToolOutput(summary=f"Loaded batch {res['batch_id']}: {res['students']} students x {res['questions']} questions"
                              f"{' (SYNTHETIC)' if res['synthetic'] else ''}. Validation: {issues}.",
                      data=res, context_updates={"current_submission_batch_id": res["batch_id"]})


@mcp.tool()
@domain_errors_as_tool_errors
def grade_mcq_answers(batch_id: str) -> ToolOutput:
    """Deterministically grade MCQs against the answer key (and score blank descriptive answers 0)."""
    with session_scope() as s:
        res = svc.grade_objective(s, batch_id)
    return ToolOutput(summary=f"Graded {res['mcq_answers_graded']} MCQ answers ({res['mcq_correct']} correct); "
                              f"{res['blank_descriptive_scored_zero']} blank descriptive answers scored 0.", data=res)


@mcp.tool()
@domain_errors_as_tool_errors
def get_descriptive_answers(batch_id: str, question_number: int) -> ToolOutput:
    """The question, model answer, rubric and all non-blank student answers for one descriptive question."""
    with session_scope() as s:
        res = svc.descriptive_answers(s, batch_id, question_number)
    return ToolOutput(summary=f"Q{question_number}: {len(res['answers'])} answers to grade.", data=res)


@mcp.tool()
@domain_errors_as_tool_errors
def record_rubric_scores(
    batch_id: str,
    question_number: int,
    scores: list[RubricScore],
    grader: str = "llm",
) -> ToolOutput:
    """Validate and store per-criterion scores (0..criterion max). Invalid entries are rejected and stay ungraded;
    confidence below 0.6 is stored as 'needs_review'."""
    with session_scope() as s:
        res = svc.record_rubric_scores(s, batch_id, question_number, [x.model_dump() for x in scores], grader)
    text = f"Q{question_number}: stored {res['accepted']} scores"
    if res["rejected"]:
        text += f", rejected {len(res['rejected'])} invalid"
    if res["ungraded_student_ids"]:
        text += f", {len(res['ungraded_student_ids'])} still ungraded"
    return ToolOutput(summary=text + f" ({res['low_confidence']} low-confidence).", data=res)


@mcp.tool()
@domain_errors_as_tool_errors
def summarise_evaluation(batch_id: str, conversation_id: str | None = None) -> ToolOutput:
    """Provisional per-student totals, question-wise statistics, review list and an XLSX marks report."""
    with session_scope() as s:
        res = svc.summarise(s, batch_id, conversation_id)
    return ToolOutput(summary=_eval_summary(res), data=res, display="evaluation",
                      context_updates={"current_submission_batch_id": res["batch_id"],
                                       "generated_artifact_ids": [res["report"]["artifact_id"]]})


@mcp.tool()
@domain_errors_as_tool_errors
def get_evaluation_results(
    batch_id: Annotated[str, Field(description="Submission batch ID, e.g. 'SUB-1A2B3C'.")],
    student_id: Annotated[str | None, Field(description="Show question-wise feedback for one student.")] = None,
) -> ToolOutput:
    """Results of an evaluated batch, or one student's question-wise marks and feedback."""
    with session_scope() as s:
        if student_id:
            res = svc.student_feedback(s, batch_id, student_id)
            total = sum(q["awarded"] for q in res["questions"])
            return ToolOutput(summary=f"{res['student_id']}: {total:g} marks across {len(res['questions'])} questions"
                                      f"{' (SYNTHETIC)' if res['synthetic'] else ''}.", data=res, display="table")
        res = svc.summarise(s, batch_id, None, export=False)
    return ToolOutput(summary=_eval_summary(res), data=res, display="evaluation")


@mcp.tool()
@domain_errors_as_tool_errors
def set_manual_score(
    batch_id: str,
    student_id: str,
    question_number: int,
    marks: Annotated[float, Field(ge=0)],
    feedback: str | None = None,
) -> ToolOutput:
    """Teacher override: set the marks for one student's answer (e.g. after manual review)."""
    with session_scope() as s:
        res = svc.set_manual_score(s, batch_id, student_id, question_number, marks, feedback)
    summary = (f"Set {res['student_id']} Q{question_number} to {marks:g} marks (teacher). Marks stay provisional; "
               f"class average is now {res['average_percentage']}%.")
    if res["refreshed_approvals"]:
        summary += f" Updated the pending approval {', '.join(res['refreshed_approvals'])} to this average."
    return ToolOutput(summary=summary, data=res)


@mcp.tool()
@domain_errors_as_tool_errors
def list_submission_batches(conversation_id: str | None = None) -> ToolOutput:
    """Answer-sheet batches loaded in this conversation."""
    with session_scope() as s:
        rows = svc.list_batches(s, conversation_id)
    return ToolOutput(summary=f"{len(rows)} batches.", data={"batches": rows}, display="table")


@mcp.tool()
@domain_errors_as_tool_errors
def propose_finalise_marks(batch_id: str, conversation_id: str | None = None) -> ToolOutput:
    """Ask the teacher to approve the provisional marks of a batch (creates a pending approval)."""
    with session_scope() as s:
        res = svc.propose_finalise(s, batch_id, conversation_id)
    a = res["approval"]
    text = (f"An identical approval already exists ({a['approval_id']}, {a['status']})." if res["duplicate"] else
            f"Proposed {a['approval_id']}: {a['title']}. Marks stay provisional until the teacher approves.")
    return ToolOutput(summary=text, data={"approvals": [a]}, display="approvals",
                      context_updates={"pending_approval_ids": [a["approval_id"]]})


@mcp.tool()
@domain_errors_as_tool_errors
def execute_approved_action(approval_id: str) -> ToolOutput:
    """HOST-ONLY. Finalise marks for an approved batch. Idempotent."""
    with session_scope() as s:
        res = svc.execute_finalise(s, approval_id)
    a = res["approval"]
    text = (f"{a['approval_id']} was already executed." if res["already_executed"] else
            f"{a['approval_id']} {a['status']}: {a['result']}.")
    return ToolOutput(summary=text, data=res)


if __name__ == "__main__":
    log.info("starting evaluation MCP server (stdio)")
    mcp.run("stdio")
