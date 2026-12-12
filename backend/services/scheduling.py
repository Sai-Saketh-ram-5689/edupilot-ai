"""Scheduling & communication: availability, conflicts, remedial-session proposals,
parent-notification drafts and approved-action execution (local calendar + outbox only).

All conflict logic is deterministic. Parent messages are filled from a fixed template
with facts from the database; the LLM never writes parent-facing text.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db import models as m
from backend.security.redaction import mask_contact
from backend.services import approvals as apr
from backend.services.common import DomainError, new_id, normalise_subject

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
# After-school windows for extra classes (school ends 14:45; Saturday ends 11:45).
CANDIDATE_STARTS = {0: [time(15, 0), time(16, 0)], 1: [time(15, 0), time(16, 0)], 2: [time(15, 0), time(16, 0)],
                    3: [time(15, 0), time(16, 0)], 4: [time(15, 0), time(16, 0)], 5: [time(12, 0), time(13, 0)]}
LATEST_END = time(17, 30)
SCHOOL_NAME = "EduPilot Demo School"


# ----------------------------------------------------------------------------- helpers
def _t(value: str | time) -> time:
    if isinstance(value, time):
        return value
    v = value.strip().lower().replace(".", ":")
    for fmt in ("%H:%M", "%I:%M %p", "%I %p", "%I:%M%p", "%I%p", "%H"):
        try:
            return datetime.strptime(v.upper() if "m" in v else v, fmt).time()
        except ValueError:
            continue
    raise DomainError(f"Could not understand the time '{value}'. Use HH:MM, e.g. 15:00.")


def _d(value: str | date) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise DomainError(f"Could not understand the date '{value}'. Use YYYY-MM-DD.") from exc


def _add(t: time, minutes: int) -> time:
    return (datetime.combine(date.today(), t) + timedelta(minutes=minutes)).time()


def _overlap(a1: time, a2: time, b1: time, b2: time) -> bool:
    return a1 < b2 and b1 < a2


def next_week(today: date | None = None) -> tuple[date, date]:
    today = today or date.today()
    monday = today + timedelta(days=7 - today.weekday())
    return monday, monday + timedelta(days=5)


def day_in_week(day_name: str, week_start: date) -> date:
    key = day_name.strip().lower()[:3]
    for i, d in enumerate(DAYS):
        if d.lower().startswith(key):
            if i > 5:
                raise DomainError("School is closed on Sunday.")
            return week_start + timedelta(days=i)
    raise DomainError(f"Unknown day '{day_name}'.")


def _fmt(d: date, start: time, end: time) -> str:
    return f"{DAYS[d.weekday()]} {d:%d %b %Y}, {start:%H:%M}-{end:%H:%M}"


def _teacher(session: Session, teacher: str) -> m.Teacher:
    t = session.get(m.Teacher, teacher.strip().upper())
    if t:
        return t
    hits = [x for x in session.scalars(select(m.Teacher)).all() if teacher.strip().lower() in x.name.lower()]
    if len(hits) == 1:
        return hits[0]
    raise DomainError(f"Unknown teacher '{teacher}'." if not hits else
                      f"'{teacher}' matches several teachers: {', '.join(h.name for h in hits)}.")


def default_teacher(session: Session, student_ids: list[str], subject_id: str) -> m.Teacher:
    """The subject teacher who teaches most of the selected students."""
    classes = Counter(s.class_id for s in session.scalars(select(m.Student).where(m.Student.id.in_(student_ids))).all())
    rows = session.execute(select(m.TeachingAssignment.class_id, m.TeachingAssignment.teacher_id)
                           .where(m.TeachingAssignment.subject_id == subject_id)).all()
    load: Counter[str] = Counter()
    for cls, tid in rows:
        load[tid] += classes.get(cls, 0)
    if not load or max(load.values()) == 0:
        raise DomainError(f"No {subject_id} teacher found for these students.")
    return session.get(m.Teacher, max(sorted(load), key=lambda k: load[k]))


# ----------------------------------------------------------------------------- availability
def busy(session: Session, on: date, teacher_id: str | None = None, classroom_id: str | None = None,
         class_ids: set[str] | None = None, student_ids: set[str] | None = None,
         ignore_approval: str | None = None) -> list[dict[str, Any]]:
    """Everything that occupies the teacher / room / classes / students on a date."""
    out: list[dict[str, Any]] = []
    slots = session.scalars(select(m.TimetableSlot).where(m.TimetableSlot.day_of_week == on.weekday())).all()
    for s in slots:
        who = []
        if teacher_id and s.teacher_id == teacher_id:
            who.append("teacher")
        if classroom_id and s.classroom_id == classroom_id:
            who.append("classroom")
        if class_ids and s.class_id in class_ids:
            who.append("students")
        for w in who:
            out.append({"type": w, "start": s.start_time, "end": s.end_time,
                        "detail": f"timetable: {s.class_id} {s.subject_id} period {s.period}"})
    events = session.scalars(select(m.CalendarEvent).where(m.CalendarEvent.event_date == on,
                                                           m.CalendarEvent.status == "scheduled")).all()
    for e in events:
        if ignore_approval and e.approval_id == ignore_approval:
            continue
        if teacher_id and e.teacher_id == teacher_id:
            out.append({"type": "teacher", "start": e.start_time, "end": e.end_time, "detail": e.title})
        if classroom_id and e.classroom_id == classroom_id:
            out.append({"type": "classroom", "start": e.start_time, "end": e.end_time, "detail": e.title})
        if student_ids and e.student_ids and set(e.student_ids) & student_ids:
            out.append({"type": "students", "start": e.start_time, "end": e.end_time,
                        "detail": f"{len(set(e.student_ids) & student_ids)} students already in '{e.title}'"})
    return out


def conflicts(session: Session, on: date, start: time, end: time, teacher_id: str, classroom_id: str | None,
              student_ids: list[str], ignore_approval: str | None = None) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if on.weekday() == 6:
        found.append({"type": "calendar", "detail": "School is closed on Sunday."})
    if on < date.today():
        found.append({"type": "calendar", "detail": f"{on} is in the past."})
    if end > LATEST_END:
        found.append({"type": "calendar", "detail": f"Sessions must end by {LATEST_END:%H:%M}."})
    classes = {s.class_id for s in session.scalars(select(m.Student).where(m.Student.id.in_(student_ids))).all()}
    for b in busy(session, on, teacher_id, classroom_id, classes, set(student_ids), ignore_approval):
        if _overlap(start, end, b["start"], b["end"]):
            found.append({"type": b["type"], "detail": f"{b['detail']} ({b['start']:%H:%M}-{b['end']:%H:%M})"})
    if classroom_id:
        room = session.get(m.Classroom, classroom_id)
        if room is None:
            found.append({"type": "classroom", "detail": f"Unknown classroom {classroom_id}."})
        elif room.capacity < len(student_ids):
            found.append({"type": "classroom", "detail": f"{room.name} seats {room.capacity}, group has {len(student_ids)}."})
    return found


def free_room(session: Session, on: date, start: time, end: time, size: int, preferred: str | None = None) -> str | None:
    rooms = session.scalars(select(m.Classroom).where(m.Classroom.capacity >= size)
                            .order_by(m.Classroom.capacity, m.Classroom.id)).all()
    rooms = sorted(rooms, key=lambda r: (r.id != preferred, r.id.startswith(("LAB", "SEM")), r.capacity))
    for r in rooms:
        if not any(_overlap(start, end, b["start"], b["end"]) for b in busy(session, on, classroom_id=r.id)):
            return r.id
    return None


def find_slots(session: Session, student_ids: list[str], subject: str | None, date_from: date, date_to: date,
               duration: int = 60, teacher_id: str | None = None, preferred_day: str | None = None,
               limit: int = 5, ignore_approval: str | None = None) -> dict[str, Any]:
    if not student_ids:
        raise DomainError("No students selected. Select a student group first.")
    subj = normalise_subject(subject) or "PHY"
    teacher = _teacher(session, teacher_id) if teacher_id else default_teacher(session, student_ids, subj)
    free, rejected = [], []
    d = date_from
    while d <= date_to:
        for start in CANDIDATE_STARTS.get(d.weekday(), []):
            end = _add(start, duration)
            room = free_room(session, d, start, end, len(student_ids))
            issues = conflicts(session, d, start, end, teacher.id, room, student_ids, ignore_approval)
            if room is None:
                issues.append({"type": "classroom", "detail": "no free room large enough"})
            row = {"date": str(d), "day": DAYS[d.weekday()], "start": f"{start:%H:%M}", "end": f"{end:%H:%M}",
                   "teacher_id": teacher.id, "teacher": teacher.name, "classroom_id": room}
            if issues:
                rejected.append({**row, "reasons": "; ".join(sorted({i["detail"] for i in issues}))})
            else:
                free.append(row)
        d += timedelta(days=1)
    if preferred_day:
        pref = preferred_day.strip().lower()[:3]
        free.sort(key=lambda r: (not r["day"].lower().startswith(pref), r["date"], r["start"]))
    return {"teacher_id": teacher.id, "teacher": teacher.name, "group_size": len(student_ids),
            "free_slots": free[:limit], "free_slot_count": len(free), "unavailable": rejected}


def teacher_day(session: Session, teacher: str, on: date) -> dict[str, Any]:
    t = _teacher(session, teacher)
    items = sorted(busy(session, on, teacher_id=t.id), key=lambda b: b["start"])
    return {"teacher_id": t.id, "teacher": t.name, "date": str(on), "day": DAYS[on.weekday()],
            "busy": [{"start": f"{b['start']:%H:%M}", "end": f"{b['end']:%H:%M}", "what": b["detail"]} for b in items]}


def rooms_free(session: Session, on: date, start: time, end: time, min_capacity: int = 1) -> list[dict[str, Any]]:
    out = []
    for r in session.scalars(select(m.Classroom).order_by(m.Classroom.id)).all():
        clash = [b for b in busy(session, on, classroom_id=r.id) if _overlap(start, end, b["start"], b["end"])]
        out.append({"classroom_id": r.id, "name": r.name, "capacity": r.capacity,
                    "available": not clash and r.capacity >= min_capacity,
                    "reason": "; ".join(b["detail"] for b in clash) or
                              ("too small" if r.capacity < min_capacity else "")})
    return out


# ----------------------------------------------------------------------------- notifications
def _student_topics(session: Session, student_id: str, conversation_id: str | None) -> list[str]:
    q = select(m.Worksheet).where(m.Worksheet.student_id == student_id).order_by(m.Worksheet.created_at.desc())
    if conversation_id:
        q = q.where(m.Worksheet.conversation_id == conversation_id)
    ws = session.scalars(q).first()
    return list(ws.topics) if ws else []


def draft_notifications(session: Session, student_ids: list[str], info: dict[str, Any],
                        conversation_id: str | None) -> dict[str, Any]:
    drafts, skipped = [], []
    students = {s.id: s for s in session.scalars(select(m.Student).where(m.Student.id.in_(student_ids))).all()}
    for sid in student_ids:
        st = students[sid]
        parents = sorted(st.parents, key=lambda p: (p.phone is None, p.id))
        parent = next((p for p in parents if p.phone or p.email), None)
        if parent is None:
            skipped.append({"student_id": sid, "name": st.name, "reason": "no parent contact on file"})
            continue
        channel = "whatsapp" if parent.phone else "email"
        topics = _student_topics(session, sid, conversation_id) or info.get("topics") or []
        first = st.name.split()[0]
        body = (f"Dear {parent.name}, {first} ({st.class_id}) is invited to a {info['subject']} remedial class on "
                f"{info['when']} in {info['room_name']} with {info['teacher']}. ")
        if topics:
            body += f"We will focus on: {', '.join(topics[:3])}. "
        if info.get("worksheets"):
            body += f"{first} has also been given a personalised practice worksheet. "
        body += f"Please make sure {first} attends. - {SCHOOL_NAME}"
        drafts.append({"student_id": sid, "student_name": st.name, "parent_id": parent.id,
                       "parent_name": parent.name, "channel": channel,
                       "recipient_masked": mask_contact(parent.phone or parent.email or ""),
                       "draft_language": "English",
                       "parent_preferred_language": parent.preferred_language, "body": body})
    return {"drafts": drafts, "skipped": skipped}


# ----------------------------------------------------------------------------- proposals
def existing_remedial_classes(session: Session, student_ids: list[str], subject: str | None) -> list[dict[str, Any]]:
    """Booked (approved) upcoming remedial classes of this subject that already include any of these students."""
    subj = normalise_subject(subject) or "PHY"
    wanted = set(student_ids)
    out = []
    events = session.scalars(select(m.CalendarEvent).where(
        m.CalendarEvent.event_type == "remedial", m.CalendarEvent.status == "scheduled",
        m.CalendarEvent.event_date >= date.today()).order_by(m.CalendarEvent.event_date, m.CalendarEvent.start_time)).all()
    for e in events:
        appr = session.get(m.Approval, e.approval_id) if e.approval_id else None
        if appr is not None and (appr.payload or {}).get("subject_id") not in (None, subj):
            continue
        overlap = sorted(wanted & set(e.student_ids or []))
        if overlap:
            out.append({"event_id": e.id, "title": e.title, "when": _fmt(e.event_date, e.start_time, e.end_time),
                        "approval_id": e.approval_id, "students_already_booked": len(overlap),
                        "student_ids": overlap})
    return out


def _session_payload(session: Session, student_ids: list[str], subj: str, on: date, start: time, duration: int,
                     teacher: m.Teacher, room_id: str, topics: list[str], exam_id: str | None,
                     selection: str | None) -> dict[str, Any]:
    end = _add(start, duration)
    room = session.get(m.Classroom, room_id)
    subject_name = session.get(m.Subject, subj).name
    return {"subject_id": subj, "subject": subject_name, "date": str(on), "day": DAYS[on.weekday()],
            "start": f"{start:%H:%M}", "end": f"{end:%H:%M}", "duration_minutes": duration,
            "when": _fmt(on, start, end), "teacher_id": teacher.id, "teacher": teacher.name,
            "classroom_id": room_id, "room_name": room.name if room else room_id,
            "student_ids": list(student_ids), "student_count": len(student_ids), "topics": topics,
            "exam_id": exam_id, "selection_description": selection}


def _alternatives(session: Session, student_ids: list[str], subj: str, on: date, duration: int, teacher_id: str,
                  ignore: str | None = None) -> list[dict[str, Any]]:
    monday = on - timedelta(days=on.weekday())
    res = find_slots(session, student_ids, subj, max(monday, date.today()), monday + timedelta(days=5), duration,
                     teacher_id, DAYS[on.weekday()], limit=3, ignore_approval=ignore)
    return res["free_slots"]


def propose_session(session: Session, conversation_id: str | None, student_ids: list[str], subject: str | None,
                    on: date, start: time, duration: int = 60, teacher: str | None = None,
                    classroom_id: str | None = None, topics: list[str] | None = None, exam_id: str | None = None,
                    selection: str | None = None, notify_parents: bool = True,
                    replaces: m.Approval | None = None) -> dict[str, Any]:
    if not student_ids:
        raise DomainError("No students selected. Select a student group first.")
    subj = normalise_subject(subject) or "PHY"
    t = _teacher(session, teacher) if teacher else default_teacher(session, student_ids, subj)
    end = _add(start, duration)
    room = classroom_id.upper() if classroom_id else free_room(session, on, start, end, len(student_ids))
    issues = conflicts(session, on, start, end, t.id, room, student_ids)
    if room is None:
        issues.append({"type": "classroom", "detail": "no free room large enough"})
    if issues:
        alts = _alternatives(session, student_ids, subj, on, duration, t.id)
        if replaces:  # the slot already proposed is not an "alternative"
            alts = [a for a in alts if (str(a["date"]), str(a["start"])[:5])
                    != (str(replaces.payload["date"]), str(replaces.payload["start"])[:5])]
        alt_text = "; ".join(f"{a['day']} {a['date']} {a['start']}-{a['end']} in {a['classroom_id']}" for a in alts)
        keep = f" The current proposal ({replaces.payload['when']}) is unchanged and still pending." if replaces else ""
        raise DomainError(
            f"Cannot schedule on {_fmt(on, start, end)} with {t.name}: "
            + "; ".join(i["detail"] for i in issues) + "." + keep
            + (f" Free alternatives: {alt_text}." if alts else " No free alternative slot found that week."))

    # Facts over model text: if these students have worksheets, the class covers their most common weak topics.
    weak = Counter(tp for sid in student_ids for tp in _student_topics(session, sid, conversation_id)).most_common(3)
    if weak:
        topics = [tp for tp, _ in weak]
    payload = _session_payload(session, student_ids, subj, on, start, duration, t, room, topics or [], exam_id, selection)
    payload["worksheets"] = bool(session.scalars(select(m.Worksheet.id).where(
        m.Worksheet.conversation_id == conversation_id, m.Worksheet.student_id.in_(student_ids))).first())
    dedupe = {k: payload[k] for k in ("date", "start", "end", "teacher_id", "classroom_id")} | {
        "students": sorted(student_ids)}

    # An identical open proposal -> return it instead of creating a duplicate.
    sess_appr, dup = apr.propose(session, conversation_id, "schedule_session",
                                 f"Remedial {payload['subject']} class - {payload['when']} ({len(student_ids)} students)",
                                 payload, dedupe)
    superseded: list[str] = []
    if not dup:
        # Only one open remedial proposal per conversation: older pending ones are superseded.
        for old in apr.open_for(session, conversation_id, ("schedule_session", "send_notifications")):
            if old.id != sess_appr.id:
                old.status = "superseded"
                superseded.append(old.id)
    created = [sess_appr]
    notif_appr = None
    if notify_parents and not dup:
        drafts = draft_notifications(session, student_ids, payload, conversation_id)
        notif_payload = {"session_approval_id": sess_appr.id, "when": payload["when"], **drafts}
        notif_appr, _ = apr.propose(session, conversation_id, "send_notifications",
                                    f"Parent notifications for {payload['when']} ({len(drafts['drafts'])} drafts)",
                                    notif_payload)
        created.append(notif_appr)
    elif dup:
        notif_appr = next((a for a in apr.open_for(session, conversation_id, ("send_notifications",))
                           if a.payload.get("session_approval_id") == sess_appr.id), None)
        if notif_appr:
            created.append(notif_appr)
    session.flush()
    return {"duplicate": dup, "superseded": superseded, "approvals": [apr.describe(a) for a in created],
            "session": payload}


def latest_session_approval(session: Session, conversation_id: str | None, approval_id: str | None = None) -> m.Approval:
    if approval_id:
        a = apr.get(session, approval_id)
        if a.action_type != "schedule_session":
            raise DomainError(f"{a.id} is not a class-scheduling proposal.")
        return a
    open_ = apr.open_for(session, conversation_id, ("schedule_session",), ("pending",))
    if not open_:
        raise DomainError("There is no pending class proposal in this conversation to change.")
    return open_[0]


def modify_session(session: Session, conversation_id: str | None, approval_id: str | None = None,
                   new_date: str | None = None, new_day: str | None = None, new_start: str | None = None,
                   duration: int | None = None) -> dict[str, Any]:
    old = latest_session_approval(session, conversation_id, approval_id)
    if old.status != "pending":
        raise DomainError(f"Proposal {old.id} is already {old.status}; only pending proposals can be changed.")
    p = old.payload
    cur = _d(p["date"])
    on = _d(new_date) if new_date else day_in_week(new_day, cur - timedelta(days=cur.weekday())) if new_day else cur
    start = _t(new_start) if new_start else _t(p["start"])
    if new_day and not new_start and on.weekday() in CANDIDATE_STARTS and start not in CANDIDATE_STARTS[on.weekday()]:
        start = CANDIDATE_STARTS[on.weekday()][0]  # e.g. moving to Saturday: use the Saturday window
    notif_was_cancelled = not any(a.payload.get("session_approval_id") == old.id
                                  for a in apr.open_for(session, conversation_id, ("send_notifications",)))
    res = propose_session(session, conversation_id, p["student_ids"], p["subject_id"], on, start,
                          duration or p["duration_minutes"], p["teacher_id"], None, p.get("topics"),
                          p.get("exam_id"), p.get("selection_description"),
                          notify_parents=not notif_was_cancelled, replaces=old)
    res["previous"] = {"approval_id": old.id, "when": p["when"]}
    return res


def cancel(session: Session, conversation_id: str | None, which: str = "notifications",
           approval_id: str | None = None) -> dict[str, Any]:
    """Cancel pending proposals. Cancelling a class also cancels its parent notifications."""
    targets: list[m.Approval] = []
    if approval_id:
        targets = [apr.get(session, approval_id)]
    else:
        types = {"notifications": ("send_notifications",), "session": ("schedule_session",),
                 "all": ("schedule_session", "send_notifications")}.get(which)
        if types is None:
            raise DomainError("`which` must be 'notifications', 'session' or 'all'.")
        targets = apr.open_for(session, conversation_id, types, ("pending",))
        if which == "notifications":
            targets = targets[:1]  # the latest notification proposal
    if not targets:
        executed = apr.open_for(session, conversation_id, None, ("executed",))
        hint = (" Already-approved actions: " + ", ".join(f"{a.id} ({a.action_type})" for a in executed[:3])
                if executed else "")
        raise DomainError(f"There is no pending {which} proposal to cancel in this conversation.{hint}")
    cancelled = []
    for t in targets:
        if t.status != "pending":
            raise DomainError(f"{t.id} is {t.status}; only pending proposals can be cancelled here.")
        apr.transition(session, t.id, ("pending",), "cancelled", by="teacher (chat)")
        cancelled.append(apr.describe(t))
        if t.action_type == "schedule_session":
            for n in apr.open_for(session, conversation_id, ("send_notifications",)):
                if n.payload.get("session_approval_id") == t.id:
                    apr.transition(session, n.id, ("pending",), "cancelled", by="teacher (chat)")
                    cancelled.append(apr.describe(n))
    return {"cancelled": cancelled}


# ----------------------------------------------------------------------------- execution (host-only tool)
def execute(session: Session, approval_id: str) -> dict[str, Any]:
    """Run an approved action exactly once. Re-checks status and conflicts at execution time."""
    a = apr.get(session, approval_id)
    if a.status == "executed":
        return {"approval": apr.describe(a), "already_executed": True}
    if a.status != "approved":
        raise DomainError(f"Approval {a.id} is {a.status}; only approved actions can be executed.")
    p = a.payload
    if a.action_type == "schedule_session":
        on, start, end = _d(p["date"]), _t(p["start"]), _t(p["end"])
        issues = conflicts(session, on, start, end, p["teacher_id"], p["classroom_id"], p["student_ids"])
        if issues:
            apr.mark_result(session, a, False, {"error": "conflict at execution time",
                                                "conflicts": [i["detail"] for i in issues]})
            return {"approval": apr.describe(a), "already_executed": False}
        ev = m.CalendarEvent(id=new_id("EVT"), title=f"Remedial {p['subject']} class ({p['student_count']} students)",
                             event_date=on, start_time=start, end_time=end, teacher_id=p["teacher_id"],
                             classroom_id=p["classroom_id"], event_type="remedial", student_ids=p["student_ids"],
                             status="scheduled", approval_id=a.id)
        session.add(ev)
        apr.mark_result(session, a, True, {"calendar_event_id": ev.id, "when": p["when"],
                                           "calendar": "LOCAL (EduPilot calendar table)"})
    elif a.action_type == "send_notifications":
        parent = apr.get(session, p["session_approval_id"])
        if parent.status != "executed":
            apr.mark_result(session, a, False, {"error": f"the class proposal {parent.id} is {parent.status}, "
                                                         "so parents were not notified"})
            return {"approval": apr.describe(a), "already_executed": False}
        n = 0
        for d in p["drafts"]:
            par = session.get(m.Parent, d["parent_id"])
            if par is None:
                continue
            session.add(m.NotificationOutbox(approval_id=a.id, parent_id=par.id, student_id=d["student_id"],
                                             channel=d["channel"], recipient=par.phone or par.email or "",
                                             subject="Remedial class invitation", body=d["body"],
                                             status="queued_local"))
            n += 1
        apr.mark_result(session, a, True, {"queued_local": n, "delivery": "SIMULATED - stored in the local outbox; "
                                                                          "nothing was sent to real phones or mailboxes"})
    else:
        raise DomainError(f"The coordination server cannot execute '{a.action_type}'.")
    return {"approval": apr.describe(a), "already_executed": False}
