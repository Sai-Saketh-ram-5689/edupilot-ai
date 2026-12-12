"""Read-only teacher views backed by the same records used by the agents."""
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from backend.db import models as m
from backend.db.session import session_scope
from backend.services import analytics
from backend.services.common import DomainError

router = APIRouter(prefix="/api/workspace")


@router.get("/exams")
def exams():
    with session_scope() as session:
        return analytics.list_examinations(session)


@router.get("/analytics/{exam_id}")
def exam_analytics(exam_id: str, threshold: float = Query(40, ge=0, le=100)):
    with session_scope() as session:
        exam = session.get(m.Examination, exam_id)
        if exam is None:
            raise HTTPException(404, "Exam not found")
        try:
            results = analytics.load_results(session, exam).df
        except DomainError as err:  # e.g. only provisional marks: "This exam has no finalised marks yet: ..."
            return {"statistics": None, "students": [], "topics": [], "notice": str(err)}
        if results.empty:
            return {"statistics": None, "students": [], "topics": [], "notice": None}
        try:
            topics = analytics.topic_performance(session, exam)["items"][:5]
        except DomainError:
            topics = []
        return {
            "notice": None,
            "topics": topics,
            "statistics": analytics.class_statistics(session, exam, threshold=threshold)["overall"],
            "students": analytics.filter_students(session, exam, max_pct=threshold)["students"],
        }


@router.get("/learning")
def learning():
    with session_scope() as session:
        rows = session.execute(
            select(m.Worksheet, m.Student.name)
            .join(m.Student, m.Student.id == m.Worksheet.student_id)
            .order_by(m.Worksheet.created_at.desc(), m.Worksheet.id)
            .limit(100)
        )
        return [
            {"id": item.id, "student": name, "exam": item.exam_id,
             "topics": item.topics, "artifact": item.artifact_id}
            for item, name in rows
        ]
