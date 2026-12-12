"""Personalised learning: learning-gap analysis and individual worksheets.

Everything here is deterministic (SQL + Python): which topics a student is weak in,
which questions they lost marks on, their score history, which practice questions
and textbook pages to give them. The only optional AI part, a short personal study
note, is produced by the host's LLM step and passed in; when it is missing, a
factual template note is used instead.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db import models as m
from backend.services import artifacts
from backend.services.analytics import require_final_marks, resolve_exam
from backend.services.common import DomainError, new_id
from backend.services.pdf import Block, build_pdf

WEAK_TOPIC_PCT = 60.0
DIFFICULTY_ORDER = {"easy": 0, "medium": 1, "hard": 2}


def _history(session: Session, student_id: str, subject_id: str) -> list[dict[str, Any]]:
    rows = session.execute(
        select(m.Examination.id, m.Examination.exam_date, m.Examination.total_marks, m.Result.marks_obtained,
               m.Result.absent, m.Result.id)
        .join(m.Result, m.Result.exam_id == m.Examination.id)
        .where(m.Result.student_id == student_id, m.Examination.subject_id == subject_id,
               m.Examination.status == "completed", m.Result.status == "final")
        .order_by(m.Examination.exam_date, m.Result.id)
    ).all()
    latest: dict[str, dict[str, Any]] = {}
    for exam_id, exam_date, total, marks, absent, _ in rows:  # later rows win (duplicate-row rule)
        latest[exam_id] = {"exam_id": exam_id, "date": str(exam_date),
                           "percentage": None if absent or marks is None else round(marks / total * 100, 1)}
    return list(latest.values())


def _trend(history: list[dict[str, Any]]) -> str:
    pts = [h["percentage"] for h in history if h["percentage"] is not None]
    if len(pts) < 2:
        return "not enough data"
    delta = pts[-1] - pts[0]
    return "declining" if delta <= -10 else "improving" if delta >= 10 else "stable"


def results_fingerprint(session: Session, exam_id: str) -> str:
    """Hash of every final mark of an exam. Worksheets show each student's marks and the class averages,
    so any change to the exam's final marks makes earlier worksheets out of date."""
    scores = session.execute(
        select(m.QuestionScore.student_id, m.QuestionScore.question_id, m.QuestionScore.marks_awarded)
        .where(m.QuestionScore.exam_id == exam_id, m.QuestionScore.status == "final")
        .order_by(m.QuestionScore.student_id, m.QuestionScore.question_id, m.QuestionScore.id)).all()
    results = session.execute(
        select(m.Result.student_id, m.Result.marks_obtained, m.Result.absent)
        .where(m.Result.exam_id == exam_id, m.Result.status == "final")
        .order_by(m.Result.student_id, m.Result.id)).all()
    raw = json.dumps([[list(r) for r in scores], [list(r) for r in results]], default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def reusable_worksheet_batch(session: Session, conversation_id: str | None, exam_id: str,
                             student_ids: list[str]) -> str | None:
    """A worksheet batch in this conversation for the same exam, the same students and unchanged final marks."""
    if not conversation_id or not student_ids:
        return None
    fingerprint = results_fingerprint(session, exam_id)
    bundles = session.scalars(select(m.Artifact).where(m.Artifact.kind == "worksheet_bundle",
                                                       m.Artifact.conversation_id == conversation_id)
                              .order_by(m.Artifact.created_at.desc(), m.Artifact.id)).all()
    for b in bundles:
        meta = b.meta or {}
        if (meta.get("exam_id") == exam_id and meta.get("students") == sorted(student_ids)
                and meta.get("results_fingerprint") == fingerprint):
            return meta.get("batch_id")
    return None


def learning_gaps(session: Session, student_ids: list[str], exam_id: str | None = None,
                  subject: str | None = "Physics", max_topics: int = 3,
                  conversation_id: str | None = None) -> dict[str, Any]:
    """Per-student weak topics, lost-mark questions and history for one exam."""
    if not student_ids:
        raise DomainError("No students given. Select a student group first (e.g. students below 40%).")
    exam = resolve_exam(session, exam_id, subject)
    require_final_marks(session, exam)
    students = {s.id: s for s in session.scalars(select(m.Student).where(m.Student.id.in_(student_ids))).all()}
    unknown = [s for s in student_ids if s not in students]
    if unknown:
        raise DomainError(f"Unknown student IDs: {', '.join(unknown[:5])}.")

    rows = session.execute(
        select(m.QuestionScore.student_id, m.QuestionScore.marks_awarded, m.ExamQuestion.number,
               m.ExamQuestion.topic, m.ExamQuestion.chapter, m.ExamQuestion.marks, m.ExamQuestion.qtype,
               m.ExamQuestion.text, m.ExamQuestion.id)
        .join(m.ExamQuestion, m.ExamQuestion.id == m.QuestionScore.question_id)
        .where(m.QuestionScore.exam_id == exam.id, m.QuestionScore.status == "final")
    ).all()
    # cohort topic averages (whole exam cohort) for comparison
    cohort: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    per_student: dict[str, list[Any]] = defaultdict(list)
    for r in rows:
        cohort[r.topic][0] += r.marks_awarded
        cohort[r.topic][1] += r.marks
        if r.student_id in students:
            per_student[r.student_id].append(r)
    cohort_pct = {t: round(a / b * 100, 1) for t, (a, b) in cohort.items() if b}

    out, no_data = [], []
    for sid in student_ids:
        st = students[sid]
        scores = per_student.get(sid, [])
        if not scores:
            no_data.append({"student_id": sid, "name": st.name, "class_id": st.class_id,
                            "reason": "no question-level marks for this exam (absent or not evaluated)"})
            continue
        topic_tot: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
        chapter_of: dict[str, str] = {}
        for r in scores:
            topic_tot[r.topic][0] += r.marks_awarded
            topic_tot[r.topic][1] += r.marks
            chapter_of[r.topic] = r.chapter
        # weakest first; ties broken by marks lost, then by how far below the cohort the student is
        topics = sorted(({"topic": t, "chapter": chapter_of[t], "percentage": round(a / b * 100, 1),
                          "marks": f"{a:g}/{b:g}", "cohort_percentage": cohort_pct.get(t), "_lost": b - a}
                         for t, (a, b) in topic_tot.items()),
                        key=lambda x: (x["percentage"], -x["_lost"],
                                       x["percentage"] - (x["cohort_percentage"] or 0), x["topic"]))
        for t in topics:
            t.pop("_lost")
        weak = [t for t in topics if t["percentage"] < WEAK_TOPIC_PCT][:max_topics] or topics[:1]
        weak_names = {t["topic"] for t in weak}
        lost = sorted((r for r in scores if r.marks_awarded < r.marks * 0.5),
                      key=lambda r: (r.topic not in weak_names, r.marks_awarded / r.marks, r.number))
        total = sum(r.marks_awarded for r in scores)
        history = _history(session, sid, exam.subject_id)
        out.append({
            "student_id": sid, "name": st.name, "class_id": st.class_id,
            "exam_percentage": round(total / exam.total_marks * 100, 1),
            "weak_topics": weak, "all_topics": topics,
            "lost_mark_questions": [{"question_id": r.id, "number": r.number, "topic": r.topic, "qtype": r.qtype,
                                     "awarded": r.marks_awarded, "marks": r.marks, "text": r.text}
                                    for r in lost[:6]],
            "history": history, "trend": _trend(history),
        })
    common = Counter(t["topic"] for s in out for t in s["weak_topics"]).most_common(6)
    return {"exam_id": exam.id, "exam_title": exam.title, "subject_id": exam.subject_id,
            "students": out, "no_data": no_data,
            "reusable_batch_id": reusable_worksheet_batch(session, conversation_id, exam.id,
                                                          [s["student_id"] for s in out]),
            "common_weak_topics": [{"topic": t, "students": n} for t, n in common]}


def template_note(s: dict[str, Any]) -> str:
    weak = s["weak_topics"]
    first = weak[0]
    note = (f"You scored {s['exam_percentage']}% in this exam. Your biggest gap is {first['topic']} "
            f"({first['percentage']}%")
    note += f" vs class average {first['cohort_percentage']}%)." if first.get("cohort_percentage") is not None else ")."
    if len(weak) > 1:
        note += f" Also revise {', '.join(t['topic'] for t in weak[1:])}."
    if s["trend"] == "declining":
        note += " Your scores have dropped compared with earlier tests, so start with the reading tasks."
    elif s["trend"] == "improving":
        note += " Your scores are improving - keep going."
    return note


def _bank_questions(session: Session, topic: str) -> list[m.QuestionBankItem]:
    items = session.scalars(select(m.QuestionBankItem).where(m.QuestionBankItem.topic == topic)).all()
    return sorted(items, key=lambda q: (DIFFICULTY_ORDER.get(q.difficulty, 1), q.id))


def _plan(weak: list[dict[str, Any]], reading: dict[str, list[dict[str, Any]]], days: int = 5) -> list[dict[str, Any]]:
    plan = []
    for d in range(days):
        if d < days - 1:
            t = weak[d % len(weak)]
            pages = ", ".join(f"p.{p['page']}" for p in reading.get(t["topic"], [])[:2]) or "class notes"
            task = (f"Read {t['topic']} ({pages}); attempt its practice questions"
                    if d < len(weak) else f"Re-attempt the questions you got wrong in {t['topic']}")
            plan.append({"day": d + 1, "topic": t["topic"], "task": task})
        else:
            plan.append({"day": d + 1, "topic": "Mixed", "task": "Mixed revision and self-check with the answer key"})
    return plan


def create_worksheets(session: Session, student_ids: list[str], exam_id: str | None, subject: str | None,
                      references: dict[str, list[int]] | None = None, notes: dict[str, str] | None = None,
                      conversation_id: str | None = None, max_topics: int = 3) -> dict[str, Any]:
    """Build one worksheet (+ 5-day revision plan) per student, as PDFs, and persist them."""
    gaps = learning_gaps(session, student_ids, exam_id, subject, max_topics)
    if not gaps["students"]:
        raise DomainError("None of the selected students have question-level marks for this exam, "
                          "so no worksheet can be personalised.")
    # textbook passages chosen by the host via semantic retrieval (validated here: they must exist)
    chunk_ids = {cid for ids in (references or {}).values() for cid in ids}
    chunks = {c.id: c for c in session.scalars(select(m.DocumentChunk).where(m.DocumentChunk.id.in_(chunk_ids))).all()}
    doc_names = {d.id: d.filename for d in session.scalars(select(m.Document)).all()}
    reading: dict[str, list[dict[str, Any]]] = {}
    for topic, ids in (references or {}).items():
        reading[topic] = [{"chunk_id": c.id, "document": doc_names.get(c.document_id), "page": c.page,
                           "section": c.section, "excerpt": c.text[:420]}
                          for c in (chunks.get(i) for i in ids) if c is not None]

    batch_id = new_id("WSB")
    exam_label = f"{gaps['exam_title']} ({gaps['exam_id']})"
    bundle: list[Block] = []
    results = []
    for s in gaps["students"]:
        wid = new_id("WKS")
        note_source = "ai" if notes and notes.get(s["student_id"]) else "template"
        note = (notes or {}).get(s["student_id"]) or template_note(s)
        topics = [t["topic"] for t in s["weak_topics"]]
        practice = []
        for t in s["weak_topics"]:
            for q in _bank_questions(session, t["topic"]):
                practice.append({"topic": t["topic"], "qtype": q.qtype, "difficulty": q.difficulty, "marks": q.marks,
                                 "text": q.text, "options": q.options, "correct_option": q.correct_option,
                                 "answer_key": q.answer_key})
        retry = [q for q in s["lost_mark_questions"] if q["topic"] in topics][:4]
        plan = _plan(s["weak_topics"], reading)
        content = {"student": {k: s[k] for k in ("student_id", "name", "class_id", "exam_percentage", "trend")},
                   "exam_id": gaps["exam_id"], "weak_topics": s["weak_topics"], "note": note,
                   "note_source": note_source, "reading": {t: reading.get(t, []) for t in topics},
                   "practice": practice, "retry_questions": retry, "plan": plan, "history": s["history"]}

        blocks = _worksheet_blocks(content, exam_label)
        path = build_pdf(artifacts.export_path(f"{wid}_{s['student_id']}_worksheet.pdf"), blocks,
                         footer=f"EduPilot worksheet {wid} - {s['name']} ({s['class_id']}) - generated {date.today()}")
        art = artifacts.register(session, "worksheet", f"Worksheet - {s['name']} ({s['class_id']})", path,
                                 conversation_id, {"student_id": s["student_id"], "worksheet_id": wid,
                                                   "batch_id": batch_id, "topics": topics})
        session.add(m.Worksheet(id=wid, batch_id=batch_id, conversation_id=conversation_id,
                                student_id=s["student_id"], exam_id=gaps["exam_id"], topics=topics,
                                content=content, artifact_id=art.id))
        session.add(m.RevisionPlan(id=new_id("PLN"), batch_id=batch_id, student_id=s["student_id"],
                                   exam_id=gaps["exam_id"], days=len(plan), content={"plan": plan},
                                   artifact_id=art.id))
        bundle += [*blocks, ("pagebreak", None)]
        results.append({"worksheet_id": wid, "student_id": s["student_id"], "name": s["name"],
                        "class_id": s["class_id"], "exam_percentage": s["exam_percentage"],
                        "weak_topics": ", ".join(f"{t['topic']} ({t['percentage']}%)" for t in s["weak_topics"]),
                        "practice_questions": len(practice), "retry_questions": len(retry),
                        "textbook_refs": sum(len(reading.get(t, [])) for t in topics),
                        "note_source": note_source, **artifacts.describe(art)})
    bundle_path = build_pdf(artifacts.export_path(f"{batch_id}_all_worksheets.pdf"), bundle[:-1],
                            footer=f"EduPilot worksheet bundle {batch_id} - {len(results)} students")
    bundle_art = artifacts.register(session, "worksheet_bundle", f"All worksheets ({len(results)} students)",
                                    bundle_path, conversation_id,
                                    {"batch_id": batch_id, "exam_id": gaps["exam_id"],
                                     "students": sorted(s["student_id"] for s in gaps["students"]),
                                     "results_fingerprint": results_fingerprint(session, gaps["exam_id"])})
    session.flush()
    return {"batch_id": batch_id, "exam_id": gaps["exam_id"], "worksheets": results,
            "bundle": artifacts.describe(bundle_art), "skipped": gaps["no_data"],
            "common_weak_topics": gaps["common_weak_topics"]}


def strip_option_label(option: str, letter: str) -> str:
    """Bank options are stored as 'A. text'; the PDF adds its own '(A)' label, so drop the stored one
    (only when it is this option's own letter, so text such as 'A.C. supply' under (B) is kept)."""
    return re.sub(rf"^\s*\(?[{letter.upper()}{letter.lower()}][.)]\s+", "", option, count=1)


def _worksheet_blocks(c: dict[str, Any], exam_label: str) -> list[Block]:
    st = c["student"]
    blocks: list[Block] = [
        ("h1", f"Practice worksheet - {st['name']} ({st['class_id']})"),
        ("small", f"Based on {exam_label}. Score: {st['exam_percentage']}%. Trend: {st['trend']}."),
        ("h2", "Your focus topics"),
        ("table", [["Topic", "Your score", "Class average"]] +
         [[t["topic"], f"{t['percentage']}% ({t['marks']})",
           "-" if t.get("cohort_percentage") is None else f"{t['cohort_percentage']}%"] for t in c["weak_topics"]]),
        ("h3", "Note for you" + (" (AI-generated, based on your marks)" if c["note_source"] == "ai" else "")),
        ("p", c["note"]),
        ("h2", "Read first"),
    ]
    any_reading = False
    shown: set[int] = set()
    for topic, refs in c["reading"].items():
        for r in refs[:2]:
            if r["chunk_id"] in shown:  # the same passage can match two topics; print it once
                continue
            shown.add(r["chunk_id"])
            any_reading = True
            blocks += [("h3", f"{topic} - {r['document']}, page {r['page']} ({r['section'] or 'section'})"),
                       ("quote", r["excerpt"] + ("..." if len(r["excerpt"]) >= 420 else ""))]
    if not any_reading:
        blocks.append(("p", "No textbook passages were available; revise these topics from your class notes."))
    blocks.append(("h2", "Practice questions"))
    for i, q in enumerate(c["practice"], start=1):
        lines: list[tuple[str, str]] = [("p", f"Q{i}. [{q['topic']} - {q['difficulty']}, {q['marks']:g} marks] {q['text']}")]
        for label, opt in zip("ABCD", q.get("options") or [], strict=False):
            lines.append(("small", f"    ({label}) {strip_option_label(opt, label)}"))
        blocks.append(("keep", lines))
    if c["retry_questions"]:
        blocks.append(("h2", "Try again: questions you lost marks on"))
        blocks.append(("olist", [f"[{q['topic']}] {q['text']} (you scored {q['awarded']:g}/{q['marks']:g})"
                                 for q in c["retry_questions"]]))
    blocks.append(("h2", "Your 5-day revision plan"))
    blocks.append(("table", [["Day", "Topic", "Task"]] + [[str(p["day"]), p["topic"], p["task"]] for p in c["plan"]]))
    blocks.append(("h2", "Answers for self-check"))
    blocks.append(("olist", [f"({q['correct_option']}) {q['answer_key'] or ''}".strip() if q["qtype"] == "mcq"
                             else (q["answer_key"] or "See your teacher.") for q in c["practice"]]))
    return blocks


def list_worksheets(session: Session, conversation_id: str | None = None, batch_id: str | None = None,
                    student_ids: list[str] | None = None) -> dict[str, Any]:
    q = select(m.Worksheet).order_by(m.Worksheet.created_at.desc(), m.Worksheet.id)
    if batch_id:
        q = q.where(m.Worksheet.batch_id == batch_id)
    elif conversation_id:
        latest = session.scalars(select(m.Worksheet.batch_id).where(m.Worksheet.conversation_id == conversation_id)
                                 .order_by(m.Worksheet.created_at.desc())).first()
        if latest is None:
            raise DomainError("No worksheets have been generated in this conversation yet.")
        q = q.where(m.Worksheet.batch_id == latest)
    if student_ids:
        q = q.where(m.Worksheet.student_id.in_(student_ids))
    rows = session.scalars(q.limit(200)).all()
    if not rows:
        raise DomainError("No matching worksheets found.")
    names = {s.id: (s.name, s.class_id) for s in session.scalars(
        select(m.Student).where(m.Student.id.in_([w.student_id for w in rows]))).all()}
    arts = {a.id: a for a in session.scalars(select(m.Artifact).where(
        m.Artifact.id.in_([w.artifact_id for w in rows if w.artifact_id]))).all()}
    out = []
    for w in rows:
        name, cls = names.get(w.student_id, ("?", "?"))
        art = arts.get(w.artifact_id or "")
        out.append({"worksheet_id": w.id, "student_id": w.student_id, "name": name, "class_id": cls,
                    "weak_topics": ", ".join(w.topics), "batch_id": w.batch_id,
                    **(artifacts.describe(art) if art else {})})
    bundle = session.scalars(select(m.Artifact).where(m.Artifact.kind == "worksheet_bundle")
                             .order_by(m.Artifact.created_at.desc())).all()
    bundle_desc = next((artifacts.describe(b) for b in bundle if (b.meta or {}).get("batch_id") == rows[0].batch_id), None)
    return {"batch_id": rows[0].batch_id, "exam_id": rows[0].exam_id, "worksheets": out, "bundle": bundle_desc}
