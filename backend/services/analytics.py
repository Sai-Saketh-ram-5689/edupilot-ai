"""Deterministic academic analytics (Pandas over SQLite).

Every number the assistant reports comes from these functions; the LLM only
chooses which function to call and explains the output.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.db import models as m
from backend.services.common import (
    NO_FINAL_MARKS,
    DomainError,
    normalise_class_ids,
    normalise_subject,
)

DEFAULT_PASS_MARK = 33.0  # CBSE-style pass percentage


# ---------------------------------------------------------------------------- exams
def list_examinations(session: Session, subject: str | None = None) -> list[dict[str, Any]]:
    subj = normalise_subject(subject)
    q = select(m.Examination).order_by(m.Examination.exam_date.desc().nulls_first(), m.Examination.id)
    if subj:
        q = q.where(m.Examination.subject_id == subj)
    rows = session.scalars(q).all()
    return [
        {
            "exam_id": e.id, "title": e.title, "subject": e.subject_id,
            "exam_type": e.exam_type, "date": e.exam_date.isoformat() if e.exam_date else None,
            "total_marks": e.total_marks, "status": e.status,
        }
        for e in rows
    ]


def resolve_exam(session: Session, exam_id: str | None, subject: str | None,
                 which: Literal["latest", "previous"] = "latest") -> m.Examination:
    """Find an exam by ID, or the latest/previous *completed* exam for a subject."""
    if exam_id:
        exam = session.get(m.Examination, exam_id.strip().upper())
        if exam is None:
            subj = exam_id.split("-")[1][:3] if "-" in exam_id else None
            options = [e["exam_id"] for e in list_examinations(session, subj if subj in {"PHY", "CHE", "MAT", "BIO", "ENG"} else None)][:8]
            raise DomainError(f"Unknown exam_id '{exam_id}'. Available exams include: {', '.join(options)}.")
        return exam
    subj = normalise_subject(subject)
    if not subj:
        raise DomainError("Specify either exam_id or subject (e.g. subject='Physics' for the latest Physics exam).")
    exams = session.scalars(
        select(m.Examination)
        .where(m.Examination.subject_id == subj, m.Examination.status == "completed")
        .order_by(m.Examination.exam_date.desc())
    ).all()
    idx = 0 if which == "latest" else 1
    if len(exams) <= idx:
        raise DomainError(f"No {which} completed {subj} examination found.")
    return exams[idx]


def previous_exam(session: Session, exam: m.Examination) -> m.Examination | None:
    return session.scalars(
        select(m.Examination)
        .where(m.Examination.subject_id == exam.subject_id, m.Examination.status == "completed",
               m.Examination.exam_date < exam.exam_date)
        .order_by(m.Examination.exam_date.desc())
    ).first()


# ---------------------------------------------------------------------------- results frame
@dataclass
class ResultsFrame:
    exam: m.Examination
    df: pd.DataFrame  # one row per student: student_id, name, class_id, roll_no, marks, pct, absent
    duplicates_removed: int


def require_final_marks(session: Session, exam: m.Examination) -> None:
    """Analytics count only teacher-approved marks. If an exam has marks but none are final yet,
    say so plainly instead of reporting an empty (and misleading) result such as "0 students below 40%"."""
    if session.scalar(select(m.Result.id).where(m.Result.exam_id == exam.id, m.Result.status == "final").limit(1)):
        return
    provisional = session.scalar(select(func.count()).select_from(m.Result).where(
        m.Result.exam_id == exam.id, m.Result.status == "provisional")) or 0
    if not provisional:
        return
    pending = [a.id for a in session.scalars(select(m.Approval).where(
        m.Approval.action_type == "finalise_marks", m.Approval.status == "pending")).all()
        if (a.payload or {}).get("exam_id") == exam.id]
    raise DomainError(
        f"{NO_FINAL_MARKS}: the marks of {provisional} students for {exam.title} ({exam.id}) are provisional and "
        "waiting for teacher approval" + (f" ({', '.join(pending)})" if pending else "") + ". Only final marks "
        "are analysed, so no students were selected and nothing was calculated. Approve the 'Finalise marks' "
        "card first.")


def load_results(session: Session, exam: m.Examination, class_ids: list[str] | None = None,
                 student_ids: list[str] | None = None) -> ResultsFrame:
    require_final_marks(session, exam)
    q = (
        select(m.Result.id, m.Result.student_id, m.Student.name, m.Student.class_id, m.Student.roll_no,
               m.Result.marks_obtained, m.Result.absent, m.Result.status)
        .join(m.Student, m.Student.id == m.Result.student_id)
        .where(m.Result.exam_id == exam.id, m.Result.status == "final")  # provisional marks never count
    )
    classes = normalise_class_ids(session, class_ids)
    if classes:
        q = q.where(m.Student.class_id.in_(classes))
    if student_ids:
        q = q.where(m.Result.student_id.in_(student_ids))
    raw = pd.DataFrame(session.execute(q).all(),
                       columns=["result_id", "student_id", "name", "class_id", "roll_no", "marks", "absent", "status"])
    before = len(raw)
    # Data-quality rule: if a student has several rows for one exam, keep the latest.
    df = raw.sort_values("result_id").drop_duplicates(["student_id"], keep="last")
    df = df.drop(columns=["result_id"]).reset_index(drop=True)
    df["pct"] = (df["marks"] / exam.total_marks * 100).round(1)
    return ResultsFrame(exam=exam, df=df, duplicates_removed=before - len(df))


def _student_rows(df: pd.DataFrame) -> list[dict[str, Any]]:
    out = []
    for r in df.itertuples(index=False):
        out.append({
            "student_id": r.student_id, "name": r.name, "class_id": r.class_id, "roll_no": int(r.roll_no),
            "marks": None if pd.isna(r.marks) else float(r.marks),
            "percentage": None if pd.isna(r.pct) else float(r.pct),
            "absent": bool(r.absent),
        })
    return out


# ---------------------------------------------------------------------------- statistics
def class_statistics(session: Session, exam: m.Examination, class_ids: list[str] | None = None,
                     group_by_class: bool = False, pass_mark: float = DEFAULT_PASS_MARK,
                     threshold: float = 40.0, top_n: int = 5) -> dict[str, Any]:
    rf = load_results(session, exam, class_ids)
    if rf.df.empty:
        raise DomainError("No results found for that exam and class selection.")

    def _stats(df: pd.DataFrame) -> dict[str, Any]:
        present = df[~df["absent"]]
        p = present["pct"]
        return {
            "students": len(df), "present": len(present), "absent": int(df["absent"].sum()),
            "average_pct": round(float(p.mean()), 1) if len(p) else None,
            "median_pct": round(float(p.median()), 1) if len(p) else None,
            "std_dev": round(float(p.std(ddof=0)), 1) if len(p) else None,
            "highest_pct": float(p.max()) if len(p) else None,
            "lowest_pct": float(p.min()) if len(p) else None,
            "pass_pct": round(float((p >= pass_mark).mean() * 100), 1) if len(p) else None,
            f"below_{threshold:g}_count": int((p < threshold).sum()),
        }

    result: dict[str, Any] = {
        "exam_id": exam.id, "exam_title": exam.title, "total_marks": exam.total_marks,
        "pass_mark_pct": pass_mark, "threshold_pct": threshold,
        "overall": _stats(rf.df),
        "duplicates_removed": rf.duplicates_removed,
    }
    if group_by_class:
        result["by_class"] = {cid: _stats(g) for cid, g in rf.df.groupby("class_id")}
    present = rf.df[~rf.df["absent"]].sort_values("pct", ascending=False)
    result["top_performers"] = _student_rows(present.head(top_n))
    return result


def filter_students(session: Session, exam: m.Examination, max_pct: float | None = None,
                    min_pct: float | None = None, class_ids: list[str] | None = None,
                    student_ids: list[str] | None = None, include_absent: bool = False,
                    sort: Literal["asc", "desc"] = "asc") -> dict[str, Any]:
    """Students with min_pct <= pct < max_pct (max is exclusive: 'below 40%')."""
    if max_pct is not None and min_pct is not None and min_pct >= max_pct:
        raise DomainError("min_pct must be lower than max_pct.")
    rf = load_results(session, exam, class_ids, student_ids)
    df = rf.df
    mask = pd.Series(True, index=df.index)
    if max_pct is not None:
        mask &= df["pct"] < max_pct
    if min_pct is not None:
        mask &= df["pct"] >= min_pct
    present = df[mask & ~df["absent"]].sort_values("pct", ascending=(sort == "asc"))
    absent = df[df["absent"]]
    at_boundary = df[(df["pct"] == max_pct)] if max_pct is not None else df.iloc[0:0]
    criteria = {"exam_id": exam.id, "max_pct_exclusive": max_pct, "min_pct_inclusive": min_pct,
                "class_ids": normalise_class_ids(session, class_ids), "include_absent": include_absent}
    rows = _student_rows(present)
    if include_absent:
        rows += _student_rows(absent)
    return {
        "criteria": criteria,
        "exam_title": exam.title,
        "count": len(rows),
        "students": rows,
        "excluded_absent": [] if include_absent else _student_rows(absent),
        "at_threshold_not_included": _student_rows(at_boundary),
        "duplicates_removed": rf.duplicates_removed,
    }


# ---------------------------------------------------------------------------- topics
def topic_performance(session: Session, exam: m.Examination, class_ids: list[str] | None = None,
                      student_ids: list[str] | None = None,
                      level: Literal["topic", "chapter"] = "topic") -> dict[str, Any]:
    require_final_marks(session, exam)
    q = (
        select(m.ExamQuestion.chapter, m.ExamQuestion.topic, m.ExamQuestion.number, m.ExamQuestion.marks,
               m.ExamQuestion.difficulty, m.QuestionScore.marks_awarded, m.QuestionScore.student_id)
        .join(m.QuestionScore, m.QuestionScore.question_id == m.ExamQuestion.id)
        .join(m.Student, m.Student.id == m.QuestionScore.student_id)
        .where(m.ExamQuestion.exam_id == exam.id, m.QuestionScore.status == "final")  # never provisional
    )
    classes = normalise_class_ids(session, class_ids)
    if classes:
        q = q.where(m.Student.class_id.in_(classes))
    if student_ids:
        q = q.where(m.QuestionScore.student_id.in_(student_ids))
    df = pd.DataFrame(session.execute(q).all(),
                      columns=["chapter", "topic", "number", "marks", "difficulty", "awarded", "student_id"])
    if df.empty:
        raise DomainError(f"No question-level scores are stored for {exam.id}; topic analysis needs them.")
    key = "topic" if level == "topic" else "chapter"
    agg = (
        df.groupby([key] + (["chapter"] if key == "topic" else []))
        .agg(awarded=("awarded", "sum"), possible=("marks", "sum"), questions=("number", "nunique"),
             students=("student_id", "nunique"))
        .reset_index()
    )
    agg["average_pct"] = (agg["awarded"] / agg["possible"] * 100).round(1)
    agg = agg.sort_values("average_pct")
    items = [
        {key: r[key], **({"chapter": r["chapter"]} if key == "topic" else {}),
         "average_pct": float(r["average_pct"]), "questions": int(r["questions"]), "students": int(r["students"])}
        for _, r in agg.iterrows()
    ]
    return {"exam_id": exam.id, "level": level, "weakest": items[0] if items else None,
            "strongest": items[-1] if items else None, "items": items}


# ---------------------------------------------------------------------------- comparisons
def compare_exams(session: Session, exam: m.Examination, baseline: m.Examination,
                  class_ids: list[str] | None = None, min_change_pct: float | None = None,
                  direction: Literal["decline", "improve", "any"] = "any") -> dict[str, Any]:
    cur = load_results(session, exam, class_ids).df
    base = load_results(session, baseline, class_ids).df
    merged = cur.merge(base[["student_id", "pct", "absent"]], on="student_id", suffixes=("", "_base"))
    both = merged[~merged["absent"] & ~merged["absent_base"]].copy()
    both["change"] = (both["pct"] - both["pct_base"]).round(1)

    def _summary(df: pd.DataFrame, col: str) -> dict[str, Any]:
        p = df[col]
        return {"average_pct": round(float(p.mean()), 1), "pass_pct": round(float((p >= DEFAULT_PASS_MARK).mean() * 100), 1),
                "below_40_count": int((p < 40).sum())}

    result: dict[str, Any] = {
        "exam": {"exam_id": exam.id, "title": exam.title, **_summary(cur[~cur["absent"]], "pct")},
        "baseline": {"exam_id": baseline.id, "title": baseline.title, **_summary(base[~base["absent"]], "pct")},
        "average_change_pct": round(float(both["change"].mean()), 1),
        "students_compared": len(both),
    }
    by_class = []
    for cid, g in both.groupby("class_id"):
        by_class.append({"class_id": cid, "current_avg": round(float(g["pct"].mean()), 1),
                         "baseline_avg": round(float(g["pct_base"].mean()), 1),
                         "change": round(float(g["change"].mean()), 1)})
    result["by_class"] = by_class

    if min_change_pct is not None:
        if direction == "decline":
            sel = both[both["change"] <= -abs(min_change_pct)].sort_values("change")
        elif direction == "improve":
            sel = both[both["change"] >= abs(min_change_pct)].sort_values("change", ascending=False)
        else:
            sel = both[both["change"].abs() >= abs(min_change_pct)].sort_values("change")
        result["criteria"] = {"exam_id": exam.id, "baseline_exam_id": baseline.id,
                              "min_change_pct": min_change_pct, "direction": direction,
                              "class_ids": normalise_class_ids(session, class_ids)}
        result["count"] = len(sel)
        result["students"] = [
            {"student_id": r.student_id, "name": r.name, "class_id": r.class_id,
             "baseline_pct": float(r.pct_base), "current_pct": float(r.pct), "change": float(r.change)}
            for r in sel.itertuples(index=False)
        ]
    return result


# ---------------------------------------------------------------------------- student history
def student_history(session: Session, student_ids: list[str], subject: str | None = None) -> list[dict[str, Any]]:
    subj = normalise_subject(subject)
    students = session.scalars(select(m.Student).where(m.Student.id.in_(student_ids))).all()
    found = {s.id for s in students}
    missing = [sid for sid in student_ids if sid not in found]
    if missing:
        raise DomainError(f"Unknown student IDs: {', '.join(missing[:10])}.")
    q = (
        select(m.Result.id, m.Result.student_id, m.Examination.id, m.Examination.title, m.Examination.subject_id,
               m.Examination.exam_date, m.Examination.total_marks, m.Result.marks_obtained, m.Result.absent)
        .join(m.Examination, m.Examination.id == m.Result.exam_id)
        .where(m.Result.student_id.in_(student_ids))
        .order_by(m.Examination.exam_date)
    )
    if subj:
        q = q.where(m.Examination.subject_id == subj)
    df = pd.DataFrame(session.execute(q).all(),
                      columns=["rid", "student_id", "exam_id", "title", "subject", "date", "total", "marks", "absent"])
    df = df.sort_values("rid").drop_duplicates(["student_id", "exam_id"], keep="last").sort_values("date")
    out = []
    for st in students:
        rows = df[df["student_id"] == st.id]
        out.append({
            "student_id": st.id, "name": st.name, "class_id": st.class_id,
            "exams": [
                {"exam_id": r.exam_id, "title": r.title, "subject": r.subject,
                 "date": r.date.isoformat() if r.date else None,
                 "percentage": None if r.absent or pd.isna(r.marks) else round(float(r.marks) / float(r.total) * 100, 1),
                 "absent": bool(r.absent)}
                for r in rows.itertuples(index=False)
            ],
        })
    return out


# ---------------------------------------------------------------------------- charts
def chart_data(session: Session, exam: m.Examination, chart: Literal[
        "score_distribution", "class_comparison", "topic_performance", "exam_trend"],
        class_ids: list[str] | None = None) -> dict[str, Any]:
    """Return chart-ready data (the frontend renders it; numbers stay deterministic)."""
    if chart == "score_distribution":
        df = load_results(session, exam, class_ids).df
        p = df[~df["absent"]]["pct"]
        bins = list(range(0, 101, 10))
        counts = pd.cut(p, bins=bins, right=False, include_lowest=True).value_counts(sort=False)
        data = [{"range": f"{int(iv.left)}-{int(iv.right)}%", "students": int(c)} for iv, c in counts.items()]
        # put 100% scores into last bucket
        data[-1]["students"] += int((p == 100).sum())
        return {"chart_type": "bar", "title": f"Score distribution - {exam.title}", "x_key": "range",
                "series": [{"key": "students", "label": "Students"}], "data": data}
    if chart == "class_comparison":
        stats = class_statistics(session, exam, class_ids, group_by_class=True)
        data = [{"class": cid, "average": s["average_pct"], "pass_rate": s["pass_pct"]}
                for cid, s in stats["by_class"].items()]
        return {"chart_type": "bar", "title": f"Class comparison - {exam.title}", "x_key": "class",
                "series": [{"key": "average", "label": "Average %"}, {"key": "pass_rate", "label": "Pass %"}],
                "data": data}
    if chart == "topic_performance":
        tp = topic_performance(session, exam, class_ids)
        data = [{"topic": i["topic"], "average": i["average_pct"]} for i in tp["items"]]
        return {"chart_type": "bar_horizontal", "title": f"Topic performance - {exam.title}", "x_key": "topic",
                "series": [{"key": "average", "label": "Average %"}], "data": data}
    if chart == "exam_trend":
        exams = session.scalars(
            select(m.Examination).where(m.Examination.subject_id == exam.subject_id,
                                        m.Examination.status == "completed",
                                        m.Examination.exam_date <= exam.exam_date)
            .order_by(m.Examination.exam_date)
        ).all()
        data = []
        for e in exams:
            stats = class_statistics(session, e, class_ids, group_by_class=True)
            row: dict[str, Any] = {"exam": e.title.split(" - ")[-1], "overall": stats["overall"]["average_pct"]}
            for cid, s in stats["by_class"].items():
                row[cid] = s["average_pct"]
            data.append(row)
        keys = [k for k in data[-1] if k != "exam"] if data else []
        return {"chart_type": "line", "title": f"Average trend - {exam.subject_id}", "x_key": "exam",
                "series": [{"key": k, "label": k} for k in keys], "data": data}
    raise DomainError(f"Unknown chart type '{chart}'.")
