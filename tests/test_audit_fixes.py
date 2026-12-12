"""Regressions for the five-workflow audit (2026-12-12).

1. An exam with only provisional marks says "This exam has no finalised marks yet" instead of "0 students".
2. The reply mentions approvals only when a real pending approval exists.
3. Worksheets are reused when the exam, students and final marks are unchanged.
4. Proposing a remedial class warns when students already have a booked one.
5. Approval-card average follows teacher changes; final XLSX note; simulated wording; MCQ option labels.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import openpyxl
import pytest
from sqlalchemy import select

from backend.agents.supervisor import finalise_reply
from backend.db import models as m
from backend.db.session import session_scope
from backend.services import approvals as apr
from backend.services import documents, evaluation, learning, scheduling
from backend.services.analytics import filter_students, resolve_exam, topic_performance
from backend.services.common import NO_FINAL_MARKS, DomainError
from tests.test_workflow_services import _ready_paper


def _graded_batch(s, exam: m.Examination, students: list[str], tmp: Path) -> str:
    """Load and fully grade a small answer-sheet batch; marks stay provisional."""
    qs = sorted(exam.questions, key=lambda q: q.number)
    lines = ["student_id," + ",".join(f"Q{q.number}" for q in qs)]
    for i, sid in enumerate(students):
        lines.append(sid + "," + ",".join(("B" if i % 2 else "A") if q.qtype == "mcq" else "Some answer" for q in qs))
    tmp.write_text("\n".join(lines), encoding="utf-8")
    doc, _ = documents.register_file(s, tmp, tmp.name)
    b = evaluation.load_submissions(s, doc.id, exam.id, "t-audit")["batch_id"]
    evaluation.grade_objective(s, b)
    for q in qs:
        if q.qtype != "mcq":
            evaluation.record_rubric_scores(s, b, q.number, [
                {"student_id": sid, "criteria": [0 for _ in q.rubric], "feedback": "-", "confidence": 0.9}
                for sid in students])
    evaluation.summarise(s, b, "t-audit", export=False)
    return b


# ----------------------------------------------------------------------------- 1. provisional marks
def test_provisional_only_exam_says_no_finalised_marks(tmp_path):
    with session_scope() as s:
        exam = _ready_paper(s)
        b = _graded_batch(s, exam, ["S0011", "S0012"], tmp_path / "prov.csv")
        appr = evaluation.propose_finalise(s, b, "t-audit")["approval"]["approval_id"]
        for call in (lambda: filter_students(s, exam, max_pct=40), lambda: topic_performance(s, exam),
                     lambda: learning.learning_gaps(s, ["S0011"], exam.id)):
            with pytest.raises(DomainError) as err:
                call()
            assert str(err.value).startswith(NO_FINAL_MARKS) and appr in str(err.value)
        apr.transition(s, appr, ("pending",), "approved")
        evaluation.execute_finalise(s, appr)
        assert filter_students(s, exam, max_pct=101)["count"] == 2  # once final, analytics works


def test_reply_leads_with_the_notice_verbatim():
    text = finalise_reply("No students were found below 40%.", ["This exam has no finalised marks yet."], [])
    assert text.startswith("This exam has no finalised marks yet.")
    already = finalise_reply("This exam has no finalised marks yet: approve first.", [f"{NO_FINAL_MARKS}."], [])
    assert already.count(NO_FINAL_MARKS) == 1
    buried = finalise_reply("Remediation update\n\nStep 1: This exam has no finalised marks yet.", [f"{NO_FINAL_MARKS}."], [])
    assert buried.startswith(NO_FINAL_MARKS)  # the notice always leads the reply


# ----------------------------------------------------------------------------- 2. approvals only when real
REPLY = """Remediation analysis

Pending Approvals:

Approval required for the proposed remediation study plan.
- APR-D93C8C: remedial class booking needs your approval.
Marks were approved earlier (APR-769190 executed).
Please also approve APR-ABC123."""


def test_no_pending_approval_means_no_approval_request():
    out = finalise_reply(REPLY, [], [])
    assert "Pending Approvals" not in out and "study plan" not in out and "APR-D93C8C" not in out
    assert "APR-ABC123" not in out
    assert "APR-769190 executed" in out  # describing a decision already made is fine


def test_only_real_pending_approvals_are_kept():
    pending = [{"approval_id": "APR-D93C8C", "action_type": "schedule_session", "title": "Remedial class"}]
    out = finalise_reply(REPLY, [], pending)
    assert "APR-D93C8C" in out and "Pending Approvals:" in out
    assert "study plan" not in out and "APR-ABC123" not in out


# ----------------------------------------------------------------------------- 3. worksheet reuse
def test_worksheets_reused_only_when_exam_students_and_marks_unchanged():
    with session_scope() as s:
        exam = resolve_exam(s, None, "Physics")
        ids = [r["student_id"] for r in filter_students(s, exam, max_pct=40)["students"]][:3]
        res = learning.create_worksheets(s, ids, exam.id, "Physics", conversation_id="t-reuse")
        assert learning.learning_gaps(s, ids, exam.id, conversation_id="t-reuse")["reusable_batch_id"] == res["batch_id"]
        assert learning.learning_gaps(s, ids[:2], exam.id, conversation_id="t-reuse")["reusable_batch_id"] is None
        assert learning.learning_gaps(s, ids, exam.id, conversation_id="t-other")["reusable_batch_id"] is None
        assert learning.list_worksheets(s, batch_id=res["batch_id"])["exam_id"] == exam.id
        # a changed final mark anywhere in the exam makes the worksheets out of date
        score = s.scalars(select(m.QuestionScore).where(m.QuestionScore.exam_id == exam.id,
                                                        m.QuestionScore.status == "final")).first()
        score.marks_awarded = 0 if score.marks_awarded else 1
        s.flush()
        assert learning.learning_gaps(s, ids, exam.id, conversation_id="t-reuse")["reusable_batch_id"] is None
        s.rollback()


# ----------------------------------------------------------------------------- 4. already-booked warning
def test_existing_remedial_class_is_reported_before_proposing_another():
    from backend.mcp_servers.coordination_server import (
        find_available_slots,
        propose_remedial_session,
    )

    monday, _ = scheduling.next_week()
    with session_scope() as s:
        exam = resolve_exam(s, None, "Physics")
        ids = [r["student_id"] for r in filter_students(s, exam, max_pct=40, class_ids=["10-A"])["students"]][:3]
        assert len(ids) >= 2
        res = scheduling.propose_session(s, "t-booked", ids, "Physics", monday + timedelta(days=2),
                                         scheduling._t("16:00"))
        sess = res["approvals"][0]["approval_id"]
        apr.transition(s, sess, ("pending",), "approved")
        scheduling.execute(s, sess)
        booked = scheduling.existing_remedial_classes(s, ids, "Physics")
        mine = next(b for b in booked if b["approval_id"] == sess)  # other tests may have booked some of them too
        assert mine["students_already_booked"] == len(ids) and mine["student_ids"] == sorted(ids)
        assert scheduling.existing_remedial_classes(s, ids, "Chemistry") == []
    slots = find_available_slots(student_ids=ids, subject="Physics")  # suggesting a time warns too
    assert slots.summary.startswith("Warning:") and sorted(ids) == slots.data["already_booked"]["students"]
    out = propose_remedial_session(student_ids=ids, subject="Physics", conversation_id="t-booked-2")
    assert out.display == "notice" and out.data["proposed"] is False
    assert out.summary.startswith(f"Warning - no new class proposed: {len(ids)} of these {len(ids)} students "
                                  "already have")
    with session_scope() as s:
        assert not apr.open_for(s, "t-booked-2", ("schedule_session",))
    out = propose_remedial_session(student_ids=ids, subject="Physics", allow_additional_class=True,
                                   conversation_id="t-booked-2")
    assert out.display == "approvals" and "SIMULATED delivery: nothing is sent" in out.summary


# ----------------------------------------------------------------------------- 5. smaller fixes
def test_teacher_change_updates_pending_average_and_final_report(tmp_path):
    with session_scope() as s:
        exam = _ready_paper(s)
        b = _graded_batch(s, exam, ["S0013", "S0014"], tmp_path / "avg.csv")
        appr = evaluation.propose_finalise(s, b, "t-audit")["approval"]["approval_id"]
        before = s.get(m.Approval, appr).payload["average_percentage"]
        desc = next(q for q in exam.questions if q.qtype != "mcq")
        out = evaluation.set_manual_score(s, b, "S0013", desc.number, desc.marks)
        after = s.get(m.Approval, appr).payload["average_percentage"]
        assert out["refreshed_approvals"] == [appr] and after == out["average_percentage"] > before
        result = s.scalars(select(m.Result).where(m.Result.batch_id == b, m.Result.student_id == "S0013")).one()
        assert result.marks_obtained == pytest.approx(sum(
            x.marks_awarded for x in s.scalars(select(m.QuestionScore).where(
                m.QuestionScore.batch_id == b, m.QuestionScore.student_id == "S0013"))))
        apr.transition(s, appr, ("pending",), "approved")
        evaluation.execute_finalise(s, appr)
        report = s.get(m.Approval, appr).result["report"]
        about = list(openpyxl.load_workbook(s.get(m.Artifact, report["artifact_id"]).path)["About"].values)
        note = about[1][about[0].index("note")]
        assert about[1][0] == "FINAL" and "provisional" not in note.lower() and note.startswith("Final marks")


@pytest.mark.parametrize("raw,letter,clean", [("A. I", "A", "I"), ("(B) I^2", "B", "I^2"), ("c) 1/I", "C", "1/I"),
                                               ("3.6 x 10^6 J", "A", "3.6 x 10^6 J"), ("Ammeter", "A", "Ammeter"),
                                               ("A.C. supply", "B", "A.C. supply")])
def test_mcq_option_labels_are_not_doubled(raw, letter, clean):
    assert learning.strip_option_label(raw, letter) == clean


# 6. Students at exactly the threshold are described as not included (the filter is strict).
BOUNDARY = [{"threshold": 40.0, "count": 2}]


@pytest.mark.parametrize("reply, expected", [
    # the wording seen in the browser run (2026-12-12)
    (("Analytics: 20 students scored strictly below 40% in exam EXM-PHY10-MID, excluding 3 absent students "
      "and keeping 2 at the 40% threshold."),
     "excluding 3 absent students and leaving out 2 who scored exactly 40%."),
    ("- 2 students at exactly 40% were also included in the group.",
     "- 2 students who scored exactly 40% are not included in the group."),
    ("Found 20 students below 40%.",
     ('Found 20 students below 40%. 2 students scored exactly 40% and are not included, because "below 40%" '
      "means strictly less than 40%.")),
])
def test_boundary_students_are_described_as_not_included(reply, expected):
    out = finalise_reply(reply, [], [], BOUNDARY)
    assert expected in out
    assert "keeping" not in out and "also included" not in out


def test_boundary_wording_left_alone_when_already_right():
    right = "Found 20 students below 40%. 2 students scored exactly 40% and are not included."
    assert finalise_reply(right, [], [], BOUNDARY) == right
    assert finalise_reply("Found 20 students below 40%.", [], []) == "Found 20 students below 40%."
