"""Deterministic rules of the Day-2 workflows (no LLM, no MCP transport).

Covers: document de-duplication/validation/retrieval, question-paper blueprint and
validation, personalised worksheets, scheduling conflicts and approvals, evaluation.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from backend.db import models as m
from backend.db.session import session_scope
from backend.services import approvals as apr
from backend.services import assessment, documents, evaluation, learning, scheduling
from backend.services.analytics import filter_students as _filter
from backend.services.analytics import resolve_exam
from backend.services.common import DomainError


def filter_students(s, subject: str, below_pct: float, class_ids: list[str] | None = None) -> dict:
    return _filter(s, resolve_exam(s, None, subject), max_pct=below_pct, class_ids=class_ids)

SAMPLE = Path(__file__).resolve().parents[1] / "sample_data" / "class10_physics_ch1_electricity.pdf"


# ----------------------------------------------------------------------------- documents
def test_duplicate_upload_returns_existing_document(tmp_path):
    copy = tmp_path / "renamed.pdf"
    copy.write_bytes(SAMPLE.read_bytes())
    with session_scope() as s:
        doc, dup = documents.register_file(s, copy, "renamed.pdf")
        assert dup is True and doc.filename == SAMPLE.name  # same SHA-256 -> the seeded document


def test_invalid_uploads_are_rejected(tmp_path):
    fake = tmp_path / "notes.pdf"
    fake.write_text("this is not a pdf")
    with session_scope() as s, pytest.raises(DomainError, match="does not look like a valid PDF"):
        documents.register_file(s, fake, "notes.pdf")
    exe = tmp_path / "virus.exe"
    exe.write_bytes(b"MZ....")
    with session_scope() as s, pytest.raises(DomainError, match="Unsupported file type"):
        documents.register_file(s, exe, "virus.exe")


def test_retrieval_returns_page_and_section_citations():
    with session_scope() as s:
        hits = documents.retrieve(s, "why are household appliances connected in parallel", top_k=3)
    assert hits and hits[0]["section"] == "Series and parallel circuits"
    assert {"document_id", "filename", "chapter", "page", "chunk_id"} <= set(hits[0])
    assert hits[0]["page"] >= 1


# ----------------------------------------------------------------------------- assessment
@pytest.mark.parametrize("total", [20, 30, 40, 50, 80])
def test_blueprint_totals_are_exact(total):
    bp = assessment.build_blueprint("Physics", ["Electricity"], total, "balanced")
    assert sum(s["marks"] for s in bp["slots"]) == total
    assert sum(bp["difficulty_marks"].values()) == pytest.approx(total)
    assert all(s["chapter"] == "Electricity" for s in bp["slots"])


def test_blueprint_rejects_inconsistent_counts():
    with pytest.raises(DomainError, match="not 30"):
        assessment.build_blueprint("Physics", None, 30, "balanced", mcq_count=4, short_count=3, long_count=1)
    with pytest.raises(DomainError, match="Physics only"):
        assessment.build_blueprint("Chemistry", None, 30)


def _valid_questions(bp: dict) -> list[dict]:
    """Distinct, well-formed questions for every slot (test data; distinct words avoid the duplicate check)."""
    out = []
    for i, slot in enumerate(bp["slots"]):
        w = " ".join(f"{part}{i}" for part in ("alpha", "beta", "gamma", "delta", "omega"))
        q = {"number": slot["number"], "text": f"Describe {w} in this physics situation."}
        if slot["qtype"] == "mcq":
            q |= {"options": [f"{w} a", f"{w} b", f"{w} c", f"{w} d"], "correct_option": "B"}
        else:
            q |= {"answer_key": f"A model answer describing {w} in enough detail.",
                  "rubric": [{"criterion": "concept", "marks": slot["marks"] - 1}, {"criterion": "example", "marks": 1}]}
        out.append(q)
    return out


def test_question_validation_and_versioning():
    with session_scope() as s:
        bp = assessment.build_blueprint("Physics", ["Electricity", "Light"], 20, "balanced")
        exam = assessment.create_draft(s, bp, "t-assess")
        qs = _valid_questions(bp)
        bad = dict(qs[-1], rubric=[{"criterion": "x", "marks": 1}])  # rubric does not add up
        res = assessment.save_questions(s, exam.id, [*qs[:-1], bad], "t-assess")
        assert res["status"] == "draft" and res["missing"] == [qs[-1]["number"]]
        assert "add up to 1" in res["issues"][0]["problems"][0]
        res = assessment.save_questions(s, exam.id, [qs[-1]], "t-assess")
        assert res["status"] == "ready" and len(res["artifacts"]) == 2
        for a in res["artifacts"]:
            assert Path(s.get(m.Artifact, a["artifact_id"]).path).is_file()
        # a near-duplicate replacement is refused; a new question creates version 2
        dup = dict(qs[1], number=1)
        with pytest.raises(DomainError, match="too similar"):
            assessment.replace_question(s, exam.id, 1, dup)
        new_q = {"text": "Which colour of light deviates the most in a glass prism experiment?",
                 "options": ["Red", "Violet", "Green", "Yellow"], "correct_option": "B"}
        res = assessment.replace_question(s, exam.id, 1, new_q, "t-assess") if bp["slots"][0]["qtype"] == "mcq" else None
        assert res and res["status"] == "ready" and res["previous_exam_id"] == exam.id
        v2 = s.get(m.Examination, res["exam_id"])
        assert v2.version == 2 and v2.parent_exam_id == exam.id and v2.questions[0].text == new_q["text"]


def test_harder_version_shifts_difficulty():
    with session_scope() as s:
        bp = assessment.build_blueprint("Physics", None, 30, "balanced")
        exam = assessment.create_draft(s, bp)
        harder, parent = assessment.derive_blueprint(s, exam.id, difficulty="harder")
    assert harder["difficulty"] == "hard" and parent.id == exam.id
    assert harder["difficulty_marks"]["hard"] > bp["difficulty_marks"]["hard"]


# ----------------------------------------------------------------------------- learning
def test_worksheets_are_personalised():
    with session_scope() as s:
        ids = [r["student_id"] for r in filter_students(s, subject="Physics", below_pct=40)["students"]][:6]
        gaps = learning.learning_gaps(s, ids)
        topic_sets = {tuple(t["topic"] for t in x["weak_topics"]) for x in gaps["students"]}
        assert len(topic_sets) > 1, "different students must get different focus topics"
        res = learning.create_worksheets(s, ids[:2], None, "Physics", conversation_id="t-learn")
        assert len(res["worksheets"]) == 2 and res["bundle"]["kind"] == "worksheet_bundle"
        rows = s.scalars(select(m.Worksheet).where(m.Worksheet.batch_id == res["batch_id"])).all()
        assert {r.student_id for r in rows} == set(ids[:2])
        assert all(Path(s.get(m.Artifact, r.artifact_id).path).is_file() for r in rows)
        assert learning.list_worksheets(s, "t-learn")["batch_id"] == res["batch_id"]


def test_note_number_guard():
    from backend.agents.skills.learning import check_note

    facts = "Asha: exam 35.0%, trend declining; weak: Ohm's law 20.0%"
    assert check_note("You scored 20% in Ohm's law; practise 2 numericals a day.", facts)
    assert not check_note("You scored 72% in Ohm's law, well done.", facts)  # invented number


# ----------------------------------------------------------------------------- scheduling & approvals
def _below_40_section_b(s) -> list[str]:
    return [r["student_id"] for r in filter_students(s, subject="Physics", below_pct=40, class_ids=["10-B"])["students"]]


def test_friday_conflict_keeps_existing_proposal():
    monday, _ = scheduling.next_week()
    with session_scope() as s:
        ids = _below_40_section_b(s)
        res = scheduling.propose_session(s, "t-sched", ids, "Physics", monday + timedelta(days=1), scheduling._t("15:00"))
        assert res["session"]["teacher_id"] == "T01" and len(res["approvals"]) == 2
        again = scheduling.propose_session(s, "t-sched", ids, "Physics", monday + timedelta(days=1), scheduling._t("15:00"))
        assert again["duplicate"] is True  # no duplicate approval rows
    with session_scope() as s, pytest.raises(DomainError, match="half-day leave") as err:
        scheduling.modify_session(s, "t-sched", new_day="Friday")
    assert "unchanged and still pending" in str(err.value) and "Free alternatives" in str(err.value)
    alternatives = str(err.value).split("Free alternatives:")[1]
    assert f"{monday + timedelta(days=1)} 15:00" not in alternatives  # the current slot is not an alternative
    with session_scope() as s:
        assert len(apr.open_for(s, "t-sched", ("schedule_session",))) == 1


def test_approval_lifecycle_is_idempotent():
    monday, _ = scheduling.next_week()
    with session_scope() as s:
        ids = _below_40_section_b(s)[:4]
        res = scheduling.propose_session(s, "t-appr", ids, "Physics", monday, scheduling._t("16:00"))
        sess, notif = (a["approval_id"] for a in res["approvals"])
    with session_scope() as s:
        apr.transition(s, notif, ("pending",), "approved")
        out = scheduling.execute(s, notif)  # parents cannot be told about an unscheduled class
        assert out["approval"]["status"] == "failed"
    with session_scope() as s:
        apr.transition(s, sess, ("pending",), "approved")
        with pytest.raises(DomainError, match="already approved"):
            apr.transition(s, sess, ("pending",), "approved")  # double click
        first = scheduling.execute(s, sess)
        second = scheduling.execute(s, sess)
        assert first["approval"]["status"] == "executed" and second["already_executed"] is True
        events = s.scalars(select(m.CalendarEvent).where(m.CalendarEvent.approval_id == sess)).all()
        assert len(events) == 1 and events[0].event_type == "remedial"


def test_cancel_notifications_only():
    monday, _ = scheduling.next_week()
    with session_scope() as s:
        ids = _below_40_section_b(s)[:3]
        scheduling.propose_session(s, "t-cancel", ids, "Physics", monday + timedelta(days=1), scheduling._t("15:00"))
        res = scheduling.cancel(s, "t-cancel", "notifications")
        assert [c["action_type"] for c in res["cancelled"]] == ["send_notifications"]
        assert len(apr.open_for(s, "t-cancel", ("schedule_session",))) == 1
        with pytest.raises(DomainError, match="no pending notifications"):
            scheduling.cancel(s, "t-cancel", "notifications")


def test_parent_drafts_are_templated_and_masked():
    with session_scope() as s:
        info = {"subject": "Physics", "when": "Monday", "room_name": "Room 101", "teacher": "Lakshmi Rao"}
        out = scheduling.draft_notifications(s, ["S0001", "S0042"], info, None)
    assert [x["student_id"] for x in out["skipped"]] == ["S0042"]  # seeded: no parent on file
    d = out["drafts"][0]
    assert d["recipient_masked"].startswith(("******", )) or "***@" in d["recipient_masked"]
    assert "Physics remedial class" in d["body"] and d["draft_language"] == "English"


def test_past_dates_and_sundays_are_conflicts():
    with session_scope() as s:
        ids = _below_40_section_b(s)[:2]
        sunday = date.today() + timedelta(days=(6 - date.today().weekday()) or 7)
        issues = scheduling.conflicts(s, sunday, scheduling._t("15:00"), scheduling._t("16:00"), "T01", "R101", ids)
        assert any("Sunday" in i["detail"] for i in issues)
        past = scheduling.conflicts(s, date.today() - timedelta(days=3), scheduling._t("15:00"),
                                    scheduling._t("16:00"), "T01", "R101", ids)
        assert any("past" in i["detail"] for i in past)


# ----------------------------------------------------------------------------- evaluation
def _ready_paper(s) -> m.Examination:
    bp = assessment.build_blueprint("Physics", ["Electricity"], 20, "balanced")
    exam = assessment.create_draft(s, bp, "t-eval")
    assessment.save_questions(s, exam.id, _valid_questions(bp), "t-eval")
    return exam


def test_evaluation_pipeline_rules():
    with session_scope() as s:
        exam = _ready_paper(s)
        syn = evaluation.synthetic_submissions(s, exam.id, "10-C")
        assert syn["synthetic"] and syn["filename"].startswith("SYNTHETIC_")
        batch = evaluation.load_submissions(s, syn["document_id"], exam.id, "t-eval")
        assert batch["synthetic"] and batch["students"] == 33
        g = evaluation.grade_objective(s, batch["batch_id"])
        assert g["mcq_answers_graded"] > 0
        desc = next(q for q in exam.questions if q.qtype != "mcq")
        answers = evaluation.descriptive_answers(s, batch["batch_id"], desc.number)["answers"]
        good, bad = answers[0]["student_id"], answers[1]["student_id"]
        res = evaluation.record_rubric_scores(s, batch["batch_id"], desc.number, [
            {"student_id": good, "criteria": [1, 1], "feedback": "ok", "confidence": 0.9},
            {"student_id": bad, "criteria": [99, 0], "feedback": "too many", "confidence": 0.9},  # > criterion max
        ])
        assert res["accepted"] == 1 and res["rejected"][0]["student_id"] == bad
        summary = evaluation.summarise(s, batch["batch_id"], "t-eval")
        assert summary["needs_review"], "ungraded answers must be flagged, never scored silently"
        with pytest.raises(DomainError, match="need manual review"):
            evaluation.propose_finalise(s, batch["batch_id"], "t-eval")
        # analytics ignores provisional results
        assert s.scalars(select(m.Result).where(m.Result.batch_id == batch["batch_id"])).first().status == "provisional"


def test_upload_validation_reports_problems(tmp_path):
    with session_scope() as s:
        exam = _ready_paper(s)
        n = len(exam.questions)
        lines = ["student_id," + ",".join(f"Q{i}" for i in range(1, n + 2)),
                 "S0001," + ",".join(["A"] * (n + 1)),
                 "S0001," + ",".join(["B"] * (n + 1)),
                 "S9999," + ",".join(["C"] * (n + 1))]
        f = tmp_path / "answers.csv"
        f.write_text("\n".join(lines), encoding="utf-8")
        doc, _ = documents.register_file(s, f, "answers.csv")
        res = evaluation.load_submissions(s, doc.id, exam.id, "t-up")
    kinds = {i["type"] for i in res["issues"]}
    assert {"unknown_questions", "duplicate_students", "unknown_students"} <= kinds
    assert res["students"] == 1


def _finalise_batch(s, exam: m.Examination, students: list[str], correct: bool, tmp: Path) -> str:
    qs = sorted(exam.questions, key=lambda q: q.number)
    lines = ["student_id," + ",".join(f"Q{q.number}" for q in qs)]
    for sid in students:
        lines.append(sid + "," + ",".join(("B" if correct else "A") if q.qtype == "mcq" else "Some answer text" for q in qs))
    tmp.write_text("\n".join(lines), encoding="utf-8")
    doc, _ = documents.register_file(s, tmp, tmp.name)
    b = evaluation.load_submissions(s, doc.id, exam.id, "t-refinal")["batch_id"]
    evaluation.grade_objective(s, b)
    for q in qs:
        if q.qtype != "mcq":
            evaluation.record_rubric_scores(s, b, q.number, [
                {"student_id": sid, "criteria": [c["marks"] if correct else 0 for c in q.rubric],
                 "feedback": "-", "confidence": 0.9} for sid in students])
    appr = evaluation.propose_finalise(s, b, "t-refinal")["approval"]["approval_id"]
    apr.transition(s, appr, ("pending",), "approved")
    evaluation.execute_finalise(s, appr)
    return b


def test_re_evaluation_supersedes_earlier_final_marks(tmp_path):
    """Finalising a second batch must replace, not add to, the first batch's marks."""
    from backend.services.analytics import load_results, topic_performance

    students = ["S0001", "S0002"]
    with session_scope() as s:
        exam = _ready_paper(s)
        _finalise_batch(s, exam, students, True, tmp_path / "first.csv")
        second = _finalise_batch(s, exam, students, False, tmp_path / "second.csv")
        topics = topic_performance(s, exam, student_ids=students)
        possible = sum(i["questions"] for i in topics["items"])
        assert possible == len(exam.questions)
        assert all(i["average_pct"] == 0 for i in topics["items"]), "only the latest (all-wrong) batch may count"
        df = load_results(s, exam, student_ids=students).df
        assert len(df) == 2 and (df["marks"] == 0).all()
        old = s.scalars(select(m.Result).where(m.Result.exam_id == exam.id, m.Result.status == "superseded")).all()
        assert len(old) == 2 and all(r.batch_id != second for r in old)


def test_newer_grading_run_supersedes_pending_finalise(tmp_path):
    students = ["S0003", "S0004"]
    with session_scope() as s:
        exam = _ready_paper(s)
        batches = []
        for name in ("a.csv", "b.csv"):
            qs = sorted(exam.questions, key=lambda q: q.number)
            f = tmp_path / name
            f.write_text("student_id," + ",".join(f"Q{q.number}" for q in qs) + "\n" + "\n".join(
                sid + "," + ",".join("B" if q.qtype == "mcq" else f"answer {name}" for q in qs) for sid in students),
                encoding="utf-8")
            doc, _ = documents.register_file(s, f, name)
            b = evaluation.load_submissions(s, doc.id, exam.id, "t-sup")["batch_id"]
            evaluation.grade_objective(s, b)
            for q in qs:
                if q.qtype != "mcq":
                    evaluation.record_rubric_scores(s, b, q.number, [
                        {"student_id": sid, "criteria": [0 for _ in q.rubric], "feedback": "-", "confidence": 0.9}
                        for sid in students])
            batches.append(evaluation.propose_finalise(s, b, "t-sup")["approval"]["approval_id"])
        first, second = (apr.get(s, a) for a in batches)
        assert first.status == "superseded" and second.status == "pending"
