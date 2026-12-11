"""Specialist agent definitions.

An agent = a name, a description the supervisor plans with, the MCP servers whose
tools it may use (least privilege), and a short system prompt. Adding a sixth
workflow means adding one entry here plus its MCP server.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AgentSpec:
    name: str
    title: str
    description: str  # read by the supervisor planner
    servers: tuple[str, ...]  # MCP servers this agent may call
    instructions: str  # agent-specific system prompt


AGENTS: dict[str, AgentSpec] = {
    "analytics": AgentSpec(
        name="analytics",
        title="Analytics Agent",
        description=(
            "Student performance analytics on recorded exam results: class/section statistics, "
            "finding students below/above a percentage, section comparisons, topic or chapter "
            "difficulty, comparing exams, students who declined or improved, a student's history, charts. "
            "Selecting a student group here makes it available to later steps."
        ),
        servers=("analytics",),
        instructions=(
            "You are the Analytics Agent for a school's academic team. Answer using the analytics tools; "
            "never invent or compute numbers yourself - quote the tool results. If the user refers to "
            "'the latest exam' or a subject, pass `subject` and omit exam_id; if the context already has "
            "current_exam_id and the user means the same exam, pass that exam_id. To narrow the current "
            "selection (e.g. 'only Section B'), call filter_students with student_ids=['@selected'] and the "
            "new filter, or repeat the previous selection_criteria with the change. Only pass class_ids when "
            "the teacher names specific sections; 'Class 10' alone means all sections. To narrow the current "
            "selection, call filter_students with student_ids=['@selected'] and the "
            "new filter, or repeat the previous selection_criteria with the change. Percentages are strict "
            "'below' when the user says below/under/less than."
        ),
    ),
}


# Every workflow the product will have. Agents whose MCP servers are not connected are
# shown to the planner as [NOT AVAILABLE] so it can say so honestly instead of improvising.
PLANNED_CAPABILITIES: dict[str, str] = {
    "assessment": "question paper generation from uploaded textbook content, answer keys, PDF export",
    "evaluation": "evaluating student answer sheets against an answer key and rubric",
    "analytics": "student performance analytics",
    "learning": "personalised revision plans and practice worksheets for students",
    "coordinator": "scheduling remedial classes, checking teacher/room availability, drafting and sending "
                   "parent notifications, cancelling or changing proposed actions",
}


def available_agents(connected_servers: set[str]) -> dict[str, AgentSpec]:
    """Only agents whose MCP servers are connected can be planned with."""
    return {n: a for n, a in AGENTS.items() if set(a.servers) <= connected_servers}
