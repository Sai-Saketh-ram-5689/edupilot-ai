"""Academic Records & Analytics MCP server (stdio).

Run standalone:   uv run python -m backend.mcp_servers.analytics_server
Inspect:          npx @modelcontextprotocol/inspector uv run python -m backend.mcp_servers.analytics_server
"""

from __future__ import annotations

from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from backend.db.session import session_scope
from backend.mcp_servers.common import (
    ToolOutput,
    configure_server_logging,
    domain_errors_as_tool_errors,
)
from backend.services import analytics as svc

log = configure_server_logging("analytics")

mcp = MCPServer(
    name="analytics",
    title="Academic Records & Analytics",
    instructions=(
        "Read-only academic analytics over the school database. All numbers are computed "
        "deterministically with Pandas. Exams can be referenced by exam_id, or by subject "
        "(the latest completed exam of that subject is used)."
    ),
)

# ---- reusable parameter annotations (become JSON Schema in tools/list) -------------
ExamId = Annotated[str | None, Field(
    description="Exam ID such as 'EXM-PHY10-MID'. Omit to use the latest completed exam of `subject`.")]
Subject = Annotated[str | None, Field(
    description="Subject name, e.g. 'Physics'. Used when exam_id is omitted.")]
ClassIds = Annotated[list[str] | None, Field(
    description="Restrict to class sections, e.g. ['10-B'] or ['10-A','10-B']. Omit for all sections.")]
StudentIds = Annotated[list[str] | None, Field(
    description="Restrict to these student IDs (e.g. the currently selected group).")]


@mcp.tool()
@domain_errors_as_tool_errors
def list_examinations(subject: Subject = None) -> ToolOutput:
    """List examinations (newest first) with IDs, dates and status. Use to find exam IDs."""
    with session_scope() as s:
        exams = svc.list_examinations(s, subject)
    return ToolOutput(summary=f"{len(exams)} examinations found.", data={"examinations": exams}, display="table")


@mcp.tool()
@domain_errors_as_tool_errors
def calculate_class_statistics(
    exam_id: ExamId = None,
    subject: Subject = None,
    class_ids: ClassIds = None,
    compare_sections: Annotated[bool, Field(
        description="True to also return separate statistics per class section (use for 'compare Section A and B').")] = False,
    threshold_pct: Annotated[float, Field(ge=0, le=100, description="Report how many students fall below this percentage.")] = 40.0,
    pass_mark_pct: Annotated[float, Field(ge=0, le=100, description="Pass mark percentage.")] = svc.DEFAULT_PASS_MARK,
) -> ToolOutput:
    """Class-level statistics for one exam: average, median, pass rate, highest/lowest,
    absentees, count below a threshold, and top performers. Optionally per section."""
    # Deterministic guard: several sections requested -> always break them down, so a
    # model can never present combined numbers as if they were per-section.
    compare_sections = compare_sections or bool(class_ids and len(class_ids) > 1)
    with session_scope() as s:
        exam = svc.resolve_exam(s, exam_id, subject)
        stats = svc.class_statistics(s, exam, class_ids, compare_sections, pass_mark_pct, threshold_pct)
    o = stats["overall"]
    scope = "all sections combined" if not class_ids else ", ".join(stats.get("by_class", {}) or class_ids) + " combined"
    summary = (f"{exam.title} ({scope}): average {o['average_pct']}%, pass rate {o['pass_pct']}%, "
               f"{o[f'below_{threshold_pct:g}_count']} below {threshold_pct:g}%, {o['absent']} absent.")
    if compare_sections:
        summary += " By section: " + "; ".join(f"{c} avg {v['average_pct']}%" for c, v in stats["by_class"].items()) + "."
    return ToolOutput(summary=summary, data=stats, display="stats",
                      context_updates={"current_exam_id": exam.id, "current_subject": exam.subject_id})


@mcp.tool()
@domain_errors_as_tool_errors
def filter_students(
    exam_id: ExamId = None,
    subject: Subject = None,
    below_pct: Annotated[float | None, Field(ge=0, le=100, description=(
        "Return students scoring strictly BELOW this percentage (e.g. 40 for 'below 40%').")) ] = None,
    at_or_above_pct: Annotated[float | None, Field(ge=0, le=100, description=(
        "Return students scoring AT OR ABOVE this percentage (e.g. 90 for 'top scorers').")) ] = None,
    class_ids: ClassIds = None,
    student_ids: StudentIds = None,
    include_absent: Annotated[bool, Field(description="Include absent students in the list.")] = False,
) -> ToolOutput:
    """Find students in an exam by percentage range and/or section. The returned group
    becomes the conversation's *selected students* for follow-up requests
    (e.g. 'only Section B', 'generate worksheets for them')."""
    with session_scope() as s:
        exam = svc.resolve_exam(s, exam_id, subject)
        res = svc.filter_students(s, exam, below_pct, at_or_above_pct, class_ids, student_ids, include_absent)
    parts = []
    if below_pct is not None:
        parts.append(f"below {below_pct:g}%")
    if at_or_above_pct is not None:
        parts.append(f"at/above {at_or_above_pct:g}%")
    if res["criteria"]["class_ids"]:
        parts.append("in " + ", ".join(res["criteria"]["class_ids"]))
    description = f"{exam.title}: students " + (" ".join(parts) if parts else "(all)")
    summary = f"{res['count']} students found ({description})."
    if res["excluded_absent"]:
        n = len(res['excluded_absent'])
        summary += f" {n} absent student{'s' if n != 1 else ''} excluded."
    if res["at_threshold_not_included"]:
        n = len(res['at_threshold_not_included'])
        summary += f" {n} student{'s' if n != 1 else ''} scored exactly {below_pct:g}% and {'are' if n != 1 else 'is'} not included."
    return ToolOutput(
        summary=summary, data=res, display="student_table",
        context_updates={
            "current_exam_id": exam.id, "current_subject": exam.subject_id,
            "selected_student_ids": [r["student_id"] for r in res["students"]],
            "selection_description": description,
            "selection_criteria": res["criteria"],
        },
    )


@mcp.tool()
@domain_errors_as_tool_errors
def analyse_topic_performance(
    exam_id: ExamId = None,
    subject: Subject = None,
    class_ids: ClassIds = None,
    student_ids: StudentIds = None,
    level: Annotated[Literal["topic", "chapter"], Field(
        description="Aggregate by 'topic' (fine-grained) or 'chapter'.")] = "topic",
) -> ToolOutput:
    """Average score per topic or chapter for an exam, weakest first. Use for 'most
    difficult topic/chapter', 'where are students struggling', or a group's learning gaps."""
    with session_scope() as s:
        exam = svc.resolve_exam(s, exam_id, subject)
        res = svc.topic_performance(s, exam, class_ids, student_ids, level)
    w, b = res["weakest"], res["strongest"]
    summary = (f"Weakest {level}: {w[level]} ({w['average_pct']}%). "
               f"Strongest: {b[level]} ({b['average_pct']}%). {len(res['items'])} {level}s analysed.")
    return ToolOutput(summary=summary, data=res, display="topic_chart",
                      context_updates={"current_exam_id": exam.id, "current_subject": exam.subject_id})


@mcp.tool()
@domain_errors_as_tool_errors
def compare_exams(
    exam_id: ExamId = None,
    subject: Subject = None,
    baseline_exam_id: Annotated[str | None, Field(
        description="Exam to compare against. Omit to use the exam immediately before `exam_id`.")] = None,
    class_ids: ClassIds = None,
    min_change_pct: Annotated[float | None, Field(ge=0, le=100, description=(
        "If set, also list students whose percentage changed by at least this many points "
        "(e.g. 15 for 'declined by 15%'). The list becomes the selected group.")) ] = None,
    direction: Annotated[Literal["decline", "improve", "any"], Field(
        description="Which change to list when min_change_pct is set.")] = "decline",
) -> ToolOutput:
    """Compare an exam with a previous one: overall and per-section averages, pass rates,
    and optionally students who declined or improved by a given number of points."""
    with session_scope() as s:
        exam = svc.resolve_exam(s, exam_id, subject)
        baseline = (svc.resolve_exam(s, baseline_exam_id, None) if baseline_exam_id
                    else svc.previous_exam(s, exam))
        if baseline is None:
            raise svc.DomainError(f"No earlier exam found to compare with {exam.id}.")
        res = svc.compare_exams(s, exam, baseline, class_ids, min_change_pct, direction)
    summary = (f"{exam.title} avg {res['exam']['average_pct']}% vs {baseline.title} "
               f"avg {res['baseline']['average_pct']}% (change {res['average_change_pct']:+} points).")
    updates: dict = {"current_exam_id": exam.id, "previous_exam_id": baseline.id, "current_subject": exam.subject_id}
    if min_change_pct is not None:
        summary += f" {res['count']} students with {direction} of at least {min_change_pct:g} points."
        updates |= {
            "selected_student_ids": [r["student_id"] for r in res["students"]],
            "selection_description": (f"Students whose {exam.subject_id} score changed ({direction}) by "
                                      f">= {min_change_pct:g} points from {baseline.id} to {exam.id}"),
            "selection_criteria": res["criteria"],
        }
    return ToolOutput(summary=summary, data=res, display="comparison", context_updates=updates)


@mcp.tool()
@domain_errors_as_tool_errors
def get_student_results(
    student_ids: Annotated[list[str], Field(min_length=1, max_length=120, description="Student IDs, e.g. ['S0041'].")],
    subject: Subject = None,
) -> ToolOutput:
    """Exam history (percentage per exam, chronological) for specific students."""
    with session_scope() as s:
        hist = svc.student_history(s, student_ids, subject)
    return ToolOutput(summary=f"Exam history for {len(hist)} students.", data={"students": hist},
                      display="student_history")


@mcp.tool()
@domain_errors_as_tool_errors
def generate_performance_chart(
    chart_type: Annotated[Literal["score_distribution", "class_comparison", "topic_performance", "exam_trend"],
                          Field(description="Which chart to build.")],
    exam_id: ExamId = None,
    subject: Subject = None,
    class_ids: ClassIds = None,
) -> ToolOutput:
    """Build chart data (rendered by the UI): score distribution, section comparison,
    topic performance, or the average trend across exams."""
    with session_scope() as s:
        exam = svc.resolve_exam(s, exam_id, subject)
        chart = svc.chart_data(s, exam, chart_type, class_ids)
    return ToolOutput(summary=f"Chart ready: {chart['title']}.", data={"chart": chart}, display="chart")


if __name__ == "__main__":
    log.info("starting analytics MCP server (stdio)")
    mcp.run("stdio")
