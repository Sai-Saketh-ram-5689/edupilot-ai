"""Scheduling & Communication MCP server (stdio).

Availability, conflict detection, remedial-session proposals and parent-notification
drafts. Nothing is ever sent: proposals become *pending approvals*; the teacher decides
in the UI, and only then does the host call `execute_approved_action` (host-only, never
offered to an LLM), which writes to the LOCAL calendar and outbox tables.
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
from backend.services import approvals as apr
from backend.services import scheduling as svc

log = configure_server_logging("coordination")

mcp = MCPServer(
    name="coordination",
    title="Scheduling & Communication",
    instructions="Check availability and propose remedial classes and parent notifications for teacher approval.",
)

StudentIds = Annotated[list[str], Field(description="Student IDs, or ['@selected'] for the currently selected group.")]
DateStr = Annotated[str | None, Field(description="Date as YYYY-MM-DD.")]
TimeStr = Annotated[str | None, Field(description="Start time as HH:MM (24h), e.g. '15:00'.")]
Duration = Annotated[int, Field(ge=30, le=120, description="Length in minutes.")]


def _approval_output(res: dict, verb: str) -> ToolOutput:
    s = res["session"]
    if res["duplicate"]:
        summary = (f"An identical proposal already exists ({res['approvals'][0]['approval_id']}, "
                   f"status {res['approvals'][0]['status']}); no duplicate was created.")
    else:
        summary = (f"{verb} remedial {s['subject']} class on {s['when']} with {s['teacher']} in {s['room_name']} "
                   f"for {s['student_count']} students. Pending teacher approval: "
                   + ", ".join(f"{a['approval_id']} ({a['action_type']})" for a in res["approvals"]) + ".")
        notif = next((a for a in res["approvals"] if a["action_type"] == "send_notifications"), None)
        if notif:
            skipped = notif["payload"].get("skipped") or []
            summary += f" {len(notif['payload']['drafts'])} parent messages drafted"
            summary += f"; {len(skipped)} student(s) have no parent contact." if skipped else "."
            summary += (" Approving the messages only queues them in the local outbox (SIMULATED delivery: "
                        "nothing is sent).")
        if res["superseded"]:
            summary += f" Superseded older pending proposals: {', '.join(res['superseded'])}."
    return ToolOutput(summary=summary, display="approvals", data=res,
                      context_updates={"pending_approval_ids": [a["approval_id"] for a in res["approvals"]],
                                       "remove_pending_approval_ids": res["superseded"]})


@mcp.tool()
@domain_errors_as_tool_errors
def get_teacher_availability(
    teacher: Annotated[str, Field(description="Teacher ID (e.g. 'T01') or name.")],
    date: Annotated[str, Field(description="Date as YYYY-MM-DD.")],
) -> ToolOutput:
    """A teacher's busy periods (timetable, meetings, leave) on a date."""
    with session_scope() as s:
        res = svc.teacher_day(s, teacher, svc._d(date))
    busy = "; ".join(f"{b['start']}-{b['end']} {b['what']}" for b in res["busy"]) or "free all day"
    return ToolOutput(summary=f"{res['teacher']} on {res['day']} {res['date']}: {busy}.", data=res, display="table")


@mcp.tool()
@domain_errors_as_tool_errors
def get_classroom_availability(
    date: Annotated[str, Field(description="Date as YYYY-MM-DD.")],
    start_time: Annotated[str, Field(description="HH:MM")],
    duration_minutes: Duration = 60,
    min_capacity: Annotated[int, Field(ge=1, le=200)] = 1,
) -> ToolOutput:
    """Which classrooms are free for a time window."""
    with session_scope() as s:
        start = svc._t(start_time)
        rows = svc.rooms_free(s, svc._d(date), start, svc._add(start, duration_minutes), min_capacity)
    free = [r["classroom_id"] for r in rows if r["available"]]
    return ToolOutput(summary=f"{len(free)} of {len(rows)} rooms free: {', '.join(free) or 'none'}.",
                      data={"rooms": rows}, display="table")


@mcp.tool()
@domain_errors_as_tool_errors
def find_available_slots(
    student_ids: StudentIds,
    subject: Annotated[str | None, Field(description="Subject, e.g. 'Physics'.")] = "Physics",
    date_from: DateStr = None,
    date_to: DateStr = None,
    duration_minutes: Duration = 60,
    teacher: Annotated[str | None, Field(description="Teacher ID or name; default = the subject teacher of most selected students.")] = None,
    preferred_day: Annotated[str | None, Field(description="e.g. 'Friday' to rank that day first.")] = None,
) -> ToolOutput:
    """After-school slots where the teacher, a big-enough room and all the students are free.
    Defaults to next week (Mon-Sat). Also explains why other slots are unavailable."""
    with session_scope() as s:
        lo, hi = svc.next_week()
        res = svc.find_slots(s, student_ids, subject, svc._d(date_from) if date_from else lo,
                             svc._d(date_to) if date_to else hi, duration_minutes, teacher, preferred_day)
        booked = svc.existing_remedial_classes(s, student_ids, subject)
    top = "; ".join(f"{x['day']} {x['date']} {x['start']} ({x['classroom_id']})" for x in res["free_slots"][:3])
    summary = (f"{res['free_slot_count']} free slots for {res['teacher']} and {res['group_size']} "
               f"students. Earliest: {top or 'none'}. {len(res['unavailable'])} slots unavailable.")
    if booked:
        already = sorted({sid for b in booked for sid in b["student_ids"]})
        res["already_booked"] = {"students": already, "classes": booked}
        summary = (f"Warning: {len(already)} of these {res['group_size']} students already have a booked remedial class ("
                   + "; ".join(f"{b['title']} on {b['when']}, {b['event_id']}" for b in booked)
                   + "). Tell the teacher before suggesting another one. " + summary)
    return ToolOutput(summary=summary, data=res, display="slots")


@mcp.tool()
@domain_errors_as_tool_errors
def check_schedule_conflicts(
    student_ids: StudentIds,
    date: Annotated[str, Field(description="YYYY-MM-DD")],
    start_time: Annotated[str, Field(description="HH:MM")],
    duration_minutes: Duration = 60,
    teacher: Annotated[str | None, Field(description="Teacher ID or name.")] = None,
    classroom_id: Annotated[str | None, Field(description="Room ID, e.g. 'R101'.")] = None,
    subject: Annotated[str | None, Field(description="Subject.")] = "Physics",
) -> ToolOutput:
    """Check one proposed time for teacher, room, student and calendar conflicts."""
    with session_scope() as s:
        t = svc._teacher(s, teacher) if teacher else svc.default_teacher(s, student_ids, svc.normalise_subject(subject) or "PHY")
        start = svc._t(start_time)
        on = svc._d(date)
        issues = svc.conflicts(s, on, start, svc._add(start, duration_minutes), t.id,
                               classroom_id.upper() if classroom_id else None, student_ids)
    text = "; ".join(i["detail"] for i in issues)
    return ToolOutput(summary=(f"Conflicts: {text}." if issues else f"No conflicts for {t.name} at that time."),
                      data={"conflicts": issues, "teacher": t.name})


@mcp.tool()
@domain_errors_as_tool_errors
def propose_remedial_session(
    student_ids: StudentIds,
    subject: Annotated[str | None, Field(description="Subject, e.g. 'Physics'.")] = "Physics",
    date: Annotated[str | None, Field(description="YYYY-MM-DD. Omit to use the first free slot next week.")] = None,
    start_time: TimeStr = None,
    duration_minutes: Duration = 60,
    preferred_day: Annotated[str | None, Field(description="Used when date is omitted, e.g. 'Thursday'.")] = None,
    teacher: Annotated[str | None, Field(description="Teacher ID or name; default = subject teacher of most students.")] = None,
    classroom_id: Annotated[str | None, Field(description="Room ID; default = first free room that fits.")] = None,
    topics: Annotated[list[str] | None, Field(description="Focus topics for the class (ignored when the group has worksheets: their most common weak topics are used).")] = None,
    exam_id: Annotated[str | None, Field(description="Exam the class follows up on.")] = None,
    notify_parents: Annotated[bool, Field(description="Also draft individual parent notifications.")] = True,
    allow_additional_class: Annotated[bool, Field(description=(
        "Set true ONLY after the teacher has confirmed they want another class although some of these students "
        "already have a booked remedial class."))] = False,
    conversation_id: str | None = None,
) -> ToolOutput:
    """Propose a remedial class (and personalised parent-notification drafts) for TEACHER APPROVAL.
    Validates conflicts first; on a conflict it returns the reasons and free alternatives instead.
    If students already have a booked remedial class, it warns and proposes nothing (ask the teacher first).
    Nothing is scheduled or sent until the teacher approves in the UI."""
    with session_scope() as s:
        booked = [] if allow_additional_class else svc.existing_remedial_classes(s, student_ids, subject)
        if booked:
            already = sorted({sid for b in booked for sid in b["student_ids"]})
            classes = "; ".join(f"{b['title']} on {b['when']} ({b['event_id']}, {b['students_already_booked']} of "
                                f"these students)" for b in booked)
            return ToolOutput(
                summary=(f"Warning - no new class proposed: {len(already)} of these {len(set(student_ids))} students "
                         f"already have a booked remedial class: {classes}. Ask the teacher whether they want "
                         "another class anyway; only if they confirm, call again with allow_additional_class=true."),
                display="notice",
                data={"warning": "students_already_booked", "existing_classes": booked,
                      "students_already_booked": already, "proposed": False,
                      "message": (f"{len(already)} of these {len(set(student_ids))} students already have a booked "
                                  "remedial class, so no new class was proposed. Ask again (e.g. 'propose another "
                                  "class anyway') if you want a second one.")})
        if date:
            on = svc._d(date)
            start = svc._t(start_time) if start_time else svc.CANDIDATE_STARTS.get(on.weekday(), [svc._t("15:00")])[0]
        else:
            lo, hi = svc.next_week()
            slots = svc.find_slots(s, student_ids, subject, lo, hi, duration_minutes, teacher, preferred_day, limit=1)
            if not slots["free_slots"]:
                raise svc.DomainError("No free after-school slot next week for this teacher and group.")
            first = slots["free_slots"][0]
            on, start = svc._d(first["date"]), svc._t(start_time or first["start"])
        res = svc.propose_session(s, conversation_id, student_ids, subject, on, start, duration_minutes, teacher,
                                  classroom_id, topics, exam_id, None, notify_parents)
    return _approval_output(res, "Proposed")


@mcp.tool()
@domain_errors_as_tool_errors
def modify_proposed_session(
    new_day: Annotated[str | None, Field(description="Move to this weekday of the same week, e.g. 'Friday'.")] = None,
    new_date: DateStr = None,
    new_start_time: TimeStr = None,
    duration_minutes: Annotated[int | None, Field(ge=30, le=120)] = None,
    approval_id: Annotated[str | None, Field(description="Proposal to change; default = latest pending class proposal.")] = None,
    conversation_id: str | None = None,
) -> ToolOutput:
    """Change the pending remedial-class proposal (day/date/time). Re-checks conflicts; if the new
    time conflicts, the old proposal stays pending and free alternatives are returned."""
    with session_scope() as s:
        res = svc.modify_session(s, conversation_id, approval_id, new_date, new_day, new_start_time, duration_minutes)
    out = _approval_output(res, f"Moved (was {res['previous']['when']}):")
    out.context_updates["remove_pending_approval_ids"] = res["superseded"]
    return out


@mcp.tool()
@domain_errors_as_tool_errors
def cancel_proposed_action(
    which: Annotated[Literal["notifications", "session", "all"], Field(
        description="'notifications' = only the parent messages; 'session' = the class (and its messages); 'all'.")] = "notifications",
    approval_id: Annotated[str | None, Field(description="A specific approval ID to cancel.")] = None,
    conversation_id: str | None = None,
) -> ToolOutput:
    """Cancel pending proposals (nothing has been sent or scheduled for pending items)."""
    with session_scope() as s:
        res = svc.cancel(s, conversation_id, which, approval_id)
    ids = [c["approval_id"] for c in res["cancelled"]]
    return ToolOutput(summary=f"Cancelled {', '.join(f'{c['approval_id']} ({c['action_type']})' for c in res['cancelled'])}.",
                      data=res, display="approvals", context_updates={"remove_pending_approval_ids": ids})


@mcp.tool()
@domain_errors_as_tool_errors
def list_pending_approvals(conversation_id: str | None = None) -> ToolOutput:
    """Proposals in this conversation that are waiting for the teacher's decision."""
    with session_scope() as s:
        rows = [apr.describe(a) for a in apr.open_for(s, conversation_id, None, ("pending",))]
    return ToolOutput(summary=f"{len(rows)} pending approvals: " + (", ".join(f"{r['approval_id']} {r['title']}" for r in rows) or "none") + ".",
                      data={"approvals": rows}, display="approvals" if rows else None)


@mcp.tool()
@domain_errors_as_tool_errors
def execute_approved_action(
    approval_id: Annotated[str, Field(description="An APPROVED approval ID.")],
) -> ToolOutput:
    """HOST-ONLY. Execute an action the teacher approved (local calendar event / local outbox).
    Idempotent: an already executed approval returns its stored result."""
    with session_scope() as s:
        res = svc.execute(s, approval_id)
    a = res["approval"]
    if res["already_executed"]:
        summary = f"{a['approval_id']} was already executed; nothing was repeated."
    elif a["status"] == "executed":
        summary = f"Executed {a['approval_id']} ({a['action_type']}): {a['result']}."
    else:
        summary = f"{a['approval_id']} could not be executed: {a['result']}."
    return ToolOutput(summary=summary, data=res)


if __name__ == "__main__":
    log.info("starting coordination MCP server (stdio)")
    mcp.run("stdio")
