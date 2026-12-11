"""SQLAlchemy ORM models for the synthetic school database.

Design note: these tables imitate what a school ERP (like ONESAZ) would hold.
MCP servers are the ONLY components that write to the academic tables; the FastAPI
host writes only conversations, approvals decisions and tool-call logs.
"""

from __future__ import annotations

from datetime import date, datetime, time

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    Time,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------- school structure
class SchoolClass(Base):
    """A class *section*, e.g. "Class 10-B". The demo has three: 10-A, 10-B, 10-C."""

    __tablename__ = "classes"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)  # "10-B"
    grade: Mapped[int] = mapped_column(Integer)
    section: Mapped[str] = mapped_column(String(4))
    class_teacher_id: Mapped[str | None] = mapped_column(ForeignKey("teachers.id"))

    students: Mapped[list[Student]] = relationship(back_populates="school_class")


class Subject(Base):
    __tablename__ = "subjects"
    id: Mapped[str] = mapped_column(String(8), primary_key=True)  # "PHY"
    name: Mapped[str] = mapped_column(String(64))


class Teacher(Base):
    __tablename__ = "teachers"
    id: Mapped[str] = mapped_column(String(8), primary_key=True)  # "T01"
    name: Mapped[str] = mapped_column(String(128))
    email: Mapped[str] = mapped_column(String(128))
    phone: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[str] = mapped_column(ForeignKey("subjects.id"))


class TeachingAssignment(Base):
    """Which teacher teaches which subject to which class section."""

    __tablename__ = "teaching_assignments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    teacher_id: Mapped[str] = mapped_column(ForeignKey("teachers.id"))
    class_id: Mapped[str] = mapped_column(ForeignKey("classes.id"))
    subject_id: Mapped[str] = mapped_column(ForeignKey("subjects.id"))


class Student(Base):
    __tablename__ = "students"
    id: Mapped[str] = mapped_column(String(8), primary_key=True)  # "S0001"
    name: Mapped[str] = mapped_column(String(128))
    roll_no: Mapped[int] = mapped_column(Integer)
    class_id: Mapped[str] = mapped_column(ForeignKey("classes.id"))
    gender: Mapped[str] = mapped_column(String(8))

    school_class: Mapped[SchoolClass] = relationship(back_populates="students")
    parents: Mapped[list[Parent]] = relationship(back_populates="student")


class Parent(Base):
    __tablename__ = "parents"
    id: Mapped[str] = mapped_column(String(8), primary_key=True)  # "P0001"
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"))
    name: Mapped[str] = mapped_column(String(128))
    relation: Mapped[str] = mapped_column(String(16))
    phone: Mapped[str | None] = mapped_column(String(32))
    email: Mapped[str | None] = mapped_column(String(128))
    preferred_language: Mapped[str] = mapped_column(String(16), default="English")

    student: Mapped[Student] = relationship(back_populates="parents")


# ---------------------------------------------------------------- assessment
class Examination(Base):
    __tablename__ = "examinations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # "EXM-PHY10-MID"
    title: Mapped[str] = mapped_column(String(256))
    subject_id: Mapped[str] = mapped_column(ForeignKey("subjects.id"))
    grade: Mapped[int] = mapped_column(Integer)
    exam_type: Mapped[str] = mapped_column(String(32))  # unit_test / mid_term / generated
    exam_date: Mapped[date | None] = mapped_column(Date)
    total_marks: Mapped[float] = mapped_column(Float)
    duration_minutes: Mapped[int] = mapped_column(Integer, default=90)
    status: Mapped[str] = mapped_column(String(16), default="completed")  # draft/published/completed
    source: Mapped[str] = mapped_column(String(16), default="seed")  # seed / generated
    spec: Mapped[dict | None] = mapped_column(JSON)  # generation blueprint (chapters, marks, difficulty mix)
    parent_exam_id: Mapped[str | None] = mapped_column(String(32))  # previous version, if regenerated
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    questions: Mapped[list[ExamQuestion]] = relationship(
        back_populates="exam", order_by="ExamQuestion.number"
    )


class ExamQuestion(Base):
    __tablename__ = "exam_questions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exam_id: Mapped[str] = mapped_column(ForeignKey("examinations.id"))
    number: Mapped[int] = mapped_column(Integer)
    qtype: Mapped[str] = mapped_column(String(16))  # mcq / short / long
    text: Mapped[str] = mapped_column(Text)
    chapter: Mapped[str] = mapped_column(String(128))
    topic: Mapped[str] = mapped_column(String(128))
    difficulty: Mapped[str] = mapped_column(String(8))  # easy / medium / hard
    marks: Mapped[float] = mapped_column(Float)
    options: Mapped[list[str] | None] = mapped_column(JSON)
    correct_option: Mapped[str | None] = mapped_column(String(4))
    answer_key: Mapped[str | None] = mapped_column(Text)
    rubric: Mapped[list[dict] | None] = mapped_column(JSON)
    source_refs: Mapped[list[dict] | None] = mapped_column(JSON)

    exam: Mapped[Examination] = relationship(back_populates="questions")


class QuestionBankItem(Base):
    __tablename__ = "question_bank"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subject_id: Mapped[str] = mapped_column(ForeignKey("subjects.id"))
    grade: Mapped[int] = mapped_column(Integer)
    chapter: Mapped[str] = mapped_column(String(128))
    topic: Mapped[str] = mapped_column(String(128))
    qtype: Mapped[str] = mapped_column(String(16))
    difficulty: Mapped[str] = mapped_column(String(8))
    marks: Mapped[float] = mapped_column(Float)
    text: Mapped[str] = mapped_column(Text)
    options: Mapped[list[str] | None] = mapped_column(JSON)
    correct_option: Mapped[str | None] = mapped_column(String(4))
    answer_key: Mapped[str | None] = mapped_column(Text)


class Result(Base):
    """One student's total in one exam.

    NOTE: deliberately *no* unique constraint on (student_id, exam_id): the seed
    inserts a duplicate row as a realistic data-quality edge case, and the
    analytics service de-duplicates (keeping the latest row) and reports it.
    """

    __tablename__ = "results"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"))
    exam_id: Mapped[str] = mapped_column(ForeignKey("examinations.id"))
    marks_obtained: Mapped[float | None] = mapped_column(Float)  # None when absent
    absent: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="final")  # final / provisional / superseded
    batch_id: Mapped[str | None] = mapped_column(String(16))
    recorded_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class QuestionScore(Base):
    __tablename__ = "question_scores"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"))
    exam_id: Mapped[str] = mapped_column(ForeignKey("examinations.id"))
    question_id: Mapped[int] = mapped_column(ForeignKey("exam_questions.id"))
    marks_awarded: Mapped[float] = mapped_column(Float)
    answer_text: Mapped[str | None] = mapped_column(Text)
    auto_graded: Mapped[bool] = mapped_column(Boolean, default=True)
    feedback: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16), default="final")  # final / provisional / needs_review / superseded
    batch_id: Mapped[str | None] = mapped_column(String(16), index=True)  # evaluation batch, if any
    rubric_scores: Mapped[list[dict] | None] = mapped_column(JSON)  # per-criterion marks (descriptive)


# ---------------------------------------------------------------- documents / RAG
class Document(Base):
    __tablename__ = "documents"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)  # "DOC-xxxx"
    filename: Mapped[str] = mapped_column(String(256))
    stored_path: Mapped[str] = mapped_column(String(512))
    doc_type: Mapped[str] = mapped_column(String(16))  # pdf / csv / xlsx
    purpose: Mapped[str] = mapped_column(String(16), default="content")  # content / submissions
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    subject_id: Mapped[str | None] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(16), default="uploaded")  # uploaded/indexed/failed
    error: Mapped[str | None] = mapped_column(Text)
    page_count: Mapped[int | None] = mapped_column(Integer)
    chunk_count: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str | None] = mapped_column(String(256))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"))
    chunk_index: Mapped[int] = mapped_column(Integer)
    chapter: Mapped[str | None] = mapped_column(String(128))
    section: Mapped[str | None] = mapped_column(String(256))
    page: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)


class SubmissionBatch(Base):
    """One uploaded (or synthetic) set of answer sheets for one exam."""

    __tablename__ = "submission_batches"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)  # "SUB-xxxx"
    exam_id: Mapped[str] = mapped_column(ForeignKey("examinations.id"))
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"))
    conversation_id: Mapped[str | None] = mapped_column(String(64))
    synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    student_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="loaded")  # loaded / graded / finalised
    issues: Mapped[list[dict] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class SubmissionAnswer(Base):
    """Parsed answers from an uploaded submissions file (staging before evaluation)."""

    __tablename__ = "submission_answers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(16), index=True)  # "SUB-xxxx"
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"))
    exam_id: Mapped[str] = mapped_column(ForeignKey("examinations.id"))
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"))
    question_number: Mapped[int] = mapped_column(Integer)
    answer_text: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------- scheduling
class Classroom(Base):
    __tablename__ = "classrooms"
    id: Mapped[str] = mapped_column(String(8), primary_key=True)  # "R101"
    name: Mapped[str] = mapped_column(String(64))
    capacity: Mapped[int] = mapped_column(Integer)
    has_projector: Mapped[bool] = mapped_column(Boolean, default=False)


class TimetableSlot(Base):
    """Recurring weekly timetable. day_of_week: 0=Mon .. 5=Sat."""

    __tablename__ = "timetable_slots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    day_of_week: Mapped[int] = mapped_column(Integer)
    period: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    class_id: Mapped[str] = mapped_column(ForeignKey("classes.id"))
    subject_id: Mapped[str] = mapped_column(ForeignKey("subjects.id"))
    teacher_id: Mapped[str] = mapped_column(ForeignKey("teachers.id"))
    classroom_id: Mapped[str] = mapped_column(ForeignKey("classrooms.id"))


class CalendarEvent(Base):
    """Dated, one-off events (meetings, remedial classes, room bookings)."""

    __tablename__ = "calendar_events"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)  # "EVT-xxxx"
    title: Mapped[str] = mapped_column(String(256))
    event_date: Mapped[date] = mapped_column(Date)
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    teacher_id: Mapped[str | None] = mapped_column(ForeignKey("teachers.id"))
    classroom_id: Mapped[str | None] = mapped_column(ForeignKey("classrooms.id"))
    event_type: Mapped[str] = mapped_column(String(32))  # meeting / remedial / booking / leave
    student_ids: Mapped[list[str] | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="scheduled")
    approval_id: Mapped[str | None] = mapped_column(String(16))


# ---------------------------------------------------------------- approvals & outbox
class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)  # "APR-xxxx"
    conversation_id: Mapped[str | None] = mapped_column(String(64))
    action_type: Mapped[str] = mapped_column(String(32))  # schedule_session / send_notifications / finalise_marks
    title: Mapped[str] = mapped_column(String(256))
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    # pending / approved / rejected / superseded / cancelled / executed / failed
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    decided_by: Mapped[str | None] = mapped_column(String(64))
    executed_at: Mapped[datetime | None] = mapped_column(DateTime)
    result: Mapped[dict | None] = mapped_column(JSON)


class NotificationOutbox(Base):
    """Local outbox: nothing here is sent to a real phone or mailbox."""

    __tablename__ = "notification_outbox"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    approval_id: Mapped[str] = mapped_column(ForeignKey("approvals.id"))
    parent_id: Mapped[str] = mapped_column(ForeignKey("parents.id"))
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"))
    channel: Mapped[str] = mapped_column(String(16))  # sms / email / whatsapp
    recipient: Mapped[str] = mapped_column(String(128))
    subject: Mapped[str | None] = mapped_column(String(256))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="queued_local")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


# ---------------------------------------------------------------- learning artefacts
class RevisionPlan(Base):
    __tablename__ = "revision_plans"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)  # "PLN-xxxx"
    batch_id: Mapped[str | None] = mapped_column(String(16))
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"))
    exam_id: Mapped[str | None] = mapped_column(ForeignKey("examinations.id"))
    days: Mapped[int] = mapped_column(Integer)
    content: Mapped[dict] = mapped_column(JSON)
    artifact_id: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Worksheet(Base):
    __tablename__ = "worksheets"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)  # "WKS-xxxx"
    batch_id: Mapped[str | None] = mapped_column(String(16), index=True)  # one generation run
    conversation_id: Mapped[str | None] = mapped_column(String(64))
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"))
    exam_id: Mapped[str | None] = mapped_column(ForeignKey("examinations.id"))
    topics: Mapped[list[str]] = mapped_column(JSON)
    content: Mapped[dict] = mapped_column(JSON)
    artifact_id: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Artifact(Base):
    """Any generated downloadable file (PDF/XLSX/CSV)."""

    __tablename__ = "artifacts"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)  # "ART-xxxx"
    kind: Mapped[str] = mapped_column(String(32))  # question_paper / marks_report / ...
    title: Mapped[str] = mapped_column(String(256))
    path: Mapped[str] = mapped_column(String(512))
    mime_type: Mapped[str] = mapped_column(String(64))
    conversation_id: Mapped[str | None] = mapped_column(String(64))
    meta: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


# ---------------------------------------------------------------- host-side tables
class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(256), default="New conversation")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"))
    role: Mapped[str] = mapped_column(String(16))  # user / assistant
    content: Mapped[str] = mapped_column(Text)
    run_id: Mapped[str | None] = mapped_column(String(64))
    attachments: Mapped[list[dict] | None] = mapped_column(JSON)  # rendered cards
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class RunUsage(Base):
    """Measured LLM usage per chat run (for real cost reporting)."""

    __tablename__ = "run_usage"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64))
    conversation_id: Mapped[str | None] = mapped_column(String(64))
    models: Mapped[list[str] | None] = mapped_column(JSON)
    llm_calls: Mapped[int] = mapped_column(Integer)
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    estimated_cost_usd: Mapped[float] = mapped_column(Float)
    duration_ms: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class ToolCallLog(Base):
    __tablename__ = "tool_call_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[str | None] = mapped_column(String(64))
    run_id: Mapped[str | None] = mapped_column(String(64))
    agent: Mapped[str | None] = mapped_column(String(32))
    server: Mapped[str] = mapped_column(String(32))
    tool: Mapped[str] = mapped_column(String(64))
    arguments: Mapped[dict | None] = mapped_column(JSON)  # sanitised
    status: Mapped[str] = mapped_column(String(16))  # ok / error / timeout
    duration_ms: Mapped[int] = mapped_column(Integer)
    summary: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

