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
    skills: tuple[str, ...] = ()  # host-side pipelines this agent may run (see agents/skills)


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
            "the teacher names specific sections; 'Class 10' alone means all sections. Percentages are strict "
            "'below' when the user says below/under/less than. When asked for weakest topics of a selected group, "
            "use analyse_topic_performance with student_ids=['@selected']."
        ),
    ),
    "assessment": AgentSpec(
        name="assessment",
        title="Assessment Agent",
        description=(
            "Question papers and textbook content: generate validated question papers (chapters, total marks, "
            "difficulty, MCQ/short/long counts, answer key, rubrics, source pages, PDF), modify them (replace "
            "question N, harder/easier, change total marks, another version), show papers and download links "
            "(paper or answer key), list/ingest uploaded textbook PDFs and answer questions about their content "
            "with page citations."
        ),
        servers=("assessment", "documents"),
        skills=("generate_question_paper", "replace_question_in_paper"),
        instructions=(
            "You are the Assessment Agent. To create a paper call generate_question_paper; leave the question counts "
            "empty unless the teacher gives them (the blueprint chooses a standard mix that adds up exactly). For changes to the "
            "current paper (current_paper_id in context): 'replace question N' -> replace_question_in_paper; "
            "'increase the difficulty' -> generate_question_paper(based_on_exam_id=current_paper_id, "
            "difficulty='harder'); 'change total marks to X' -> generate_question_paper(based_on_exam_id=..., "
            "total_marks=X); 'another version' -> generate_question_paper(based_on_exam_id=...). 'Download the "
            "answer key' -> get_paper_downloads(which='answer_key'). For questions about uploaded documents, call "
            "retrieve_academic_content and answer ONLY from the returned passages, citing document and page; if "
            "the passages do not contain the answer, say so. A newly uploaded PDF that is not indexed yet must be "
            "ingested with ingest_document first. Never write question papers yourself in the chat."
        ),
    ),
    "evaluation": AgentSpec(
        name="evaluation",
        title="Evaluation Agent",
        description=(
            "Answer-sheet evaluation: grade uploaded CSV/XLSX answer sheets (or clearly labelled SYNTHETIC demo "
            "sheets) against a paper's answer key and rubric, question-wise feedback, provisional marks, manual "
            "mark overrides, and proposing final marks for teacher approval."
        ),
        servers=("evaluation", "assessment"),
        skills=("evaluate_answer_sheets",),
        instructions=(
            "You are the Evaluation Agent. To grade answer sheets call evaluate_answer_sheets (exam_id defaults "
            "to the current paper; set use_synthetic=true only if the teacher asks for demo/synthetic answers or "
            "agrees to them). Always say that AI-graded descriptive marks are PROVISIONAL until the teacher approves, "
            "and say clearly when data is SYNTHETIC. For one student's feedback use get_evaluation_results with "
            "student_id. To retry answers the AI could not grade, call evaluate_answer_sheets(retry_batch_id=current_submission_batch_id). "
            "For teacher overrides use set_manual_score, then propose_finalise_marks. Speak to the teacher in plain "
            "words (do not mention tool names)."
        ),
    ),
    "learning": AgentSpec(
        name="learning",
        title="Learning Agent",
        description=(
            "Personalised learning for a student group: each student's weak topics and lost-mark questions, "
            "individual practice worksheets (PDF) with textbook page references, 5-day revision plans, and "
            "showing/listing previously generated worksheets."
        ),
        servers=("learning", "documents"),
        skills=("generate_worksheets",),
        instructions=(
            "You are the Learning Agent. To create worksheets or revision plans, call generate_worksheets with "
            "student_ids=['@selected'] (and exam_id from context if known); it handles gap analysis, textbook "
            "retrieval and PDFs. To only analyse gaps, use identify_learning_gaps. To show worksheets that were "
            "already generated, use list_worksheets (do not regenerate). Never claim a worksheet exists unless a "
            "tool created or listed it."
        ),
    ),
    "coordinator": AgentSpec(
        name="coordinator",
        title="Coordinator Agent",
        description=(
            "Scheduling & communication: teacher/classroom availability, free slots, conflict checks, proposing a "
            "remedial class with individual parent-notification drafts (always pending teacher approval), moving "
            "a proposed class to another day/time, cancelling proposed classes or notifications, listing pending "
            "approvals."
        ),
        servers=("coordination",),
        instructions=(
            "You are the Coordinator Agent. You can only PROPOSE actions; the teacher approves them in the UI. "
            "To schedule a class for the selected group, call propose_remedial_session with "
            "student_ids=['@selected'] (omit date to take the first free slot next week, or give date/preferred_day). "
            "'Suggest' or 'find' a remedial class time for selected students means: call propose_remedial_session "
            "(it picks a free slot and creates the approval card; nothing is booked until the teacher approves). "
            "Use find_available_slots alone only when the teacher just wants to see availability. "
            "To move an existing proposal, call modify_proposed_session (e.g. new_day='Friday'). To cancel parent "
            "messages, call cancel_proposed_action(which='notifications'). If a tool reports a conflict, explain "
            "the conflict and offer the alternatives it returned - do not silently pick another time. Never say a "
            "class is scheduled or a message was sent: say it is proposed and awaiting approval. Parent drafts are "
            "written in English from a fixed template (translation is not available yet). A new proposal "
            "automatically supersedes the old pending one, so do not cancel before re-proposing."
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
