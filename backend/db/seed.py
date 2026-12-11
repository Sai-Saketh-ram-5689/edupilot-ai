"""Deterministic synthetic school data generator.

Run:  uv run python -m backend.db.seed --reset

Everything is driven by `random.Random(SEED)` and a fixed-seed Faker, so two runs
produce identical students, marks and timetables. The only date-relative data is
the calendar for "next week" (so scheduling demos always look ahead).

Deliberate edge cases (documented so tests and the demo can rely on them):
  * 3 students ABSENT for the Physics mid-term (marks NULL)
  * 2 students scoring EXACTLY 40.0% in the Physics mid-term (threshold boundary)
  * 1 DUPLICATE result row (stale + corrected) for one student in the mid-term
  * ~10% of students DECLINE by >15 points between Unit Test 2 and Mid-term
  * Section 10-B is weaker on average than 10-A (makes comparisons meaningful)
  * every student has 1-2 individual weak Physics topics (different learning gaps)
  * 1 student with NO parent contact, 2 parents with email only (no phone)
  * next-week calendar conflicts: Physics teacher meeting (Wed), on leave Fri
    afternoon; Physics lab booked Thu; seminar hall booked Tue
"""

from __future__ import annotations

import argparse
import random
from datetime import date, time, timedelta

from faker import Faker

from backend.config import get_settings
from backend.db import models as m
from backend.db.curriculum import (
    PHYSICS_CHAPTERS,
    PHYSICS_QUESTION_BANK,
    SEEDED_PHYSICS_EXAMS,
    SUBJECTS,
)
from backend.db.session import get_engine, session_scope

SEED = 42
SECTIONS = {"10-A": 34, "10-B": 33, "10-C": 33}
SECTION_OFFSET = {"10-A": 5.0, "10-B": -6.0, "10-C": 0.0}
DIFFICULTY_OFFSET = {"easy": 14.0, "medium": 0.0, "hard": -16.0}
PERIODS = [  # (period, start, end)
    (1, time(8, 30), time(9, 15)),
    (2, time(9, 15), time(10, 0)),
    (3, time(10, 15), time(11, 0)),
    (4, time(11, 0), time(11, 45)),
    (5, time(12, 30), time(13, 15)),
    (6, time(13, 15), time(14, 0)),
    (7, time(14, 0), time(14, 45)),
]
PERIODS_PER_WEEK = {"PHY": 6, "CHE": 6, "MAT": 8, "BIO": 5, "ENG": 7}
OTHER_SUBJECT_EXAMS = [
    ("UT1", "Unit Test 1", "unit_test", date(2026, 7, 22)),
    ("UT2", "Unit Test 2", "unit_test", date(2026, 9, 16)),
    ("MID", "Mid-Term Examination", "mid_term", date(2026, 11, 18)),
]

# Teachers: two per subject. (id, name, subject, sections taught)
TEACHERS = [
    ("T01", "Lakshmi Rao", "PHY", ["10-A", "10-B"]),
    ("T02", "Arjun Mehta", "PHY", ["10-C"]),
    ("T03", "Farah Siddiqui", "CHE", ["10-A", "10-C"]),
    ("T04", "Venkat Reddy", "CHE", ["10-B"]),
    ("T05", "Priya Natarajan", "MAT", ["10-A", "10-B"]),
    ("T06", "Rahul Deshpande", "MAT", ["10-C"]),
    ("T07", "Anjali Verma", "BIO", ["10-A", "10-B", "10-C"]),
    ("T08", "Suresh Iyer", "BIO", []),
    ("T09", "Meera Kapoor", "ENG", ["10-A", "10-C"]),
    ("T10", "David Thomas", "ENG", ["10-B"]),
]
CLASS_TEACHERS = {"10-A": "T05", "10-B": "T01", "10-C": "T09"}
CLASSROOMS = [
    ("R101", "Room 101 (10-A)", 40, True),
    ("R102", "Room 102 (10-B)", 40, True),
    ("R103", "Room 103 (10-C)", 40, False),
    ("R104", "Room 104 (spare)", 30, False),
    ("LAB-PHY", "Physics Lab", 30, True),
    ("SEM-1", "Seminar Hall", 80, True),
]
HOMEROOM = {"10-A": "R101", "10-B": "R102", "10-C": "R103"}


def _round_half(x: float) -> float:
    return round(x * 2) / 2


def next_monday(today: date | None = None) -> date:
    today = today or date.today()
    return today + timedelta(days=(7 - today.weekday()) % 7 or 7)


class Generator:
    def __init__(self) -> None:
        self.rng = random.Random(SEED)
        self.fake = Faker("en_IN")
        self.fake.seed_instance(SEED)
        self.students: list[m.Student] = []
        self.ability: dict[str, float] = {}
        self.subject_offset: dict[tuple[str, str], float] = {}
        self.weak_topics: dict[str, list[str]] = {}
        self.trend: dict[str, str] = {}  # stable / declining / improving

    # ------------------------------------------------------------------ structure
    def build_structure(self, s) -> None:
        for sid, name in SUBJECTS.items():
            s.add(m.Subject(id=sid, name=name))
        for tid, name, subj, _ in TEACHERS:
            slug = name.lower().replace(" ", ".")
            s.add(m.Teacher(id=tid, name=name, email=f"{slug}@school.example.com",
                            phone=f"+91-90000-1{tid[1:]:0>4}", subject_id=subj))
        s.flush()
        for cid in SECTIONS:
            s.add(m.SchoolClass(id=cid, grade=10, section=cid[-1], class_teacher_id=CLASS_TEACHERS[cid]))
        for tid, _, subj, sections in TEACHERS:
            for cid in sections:
                s.add(m.TeachingAssignment(teacher_id=tid, class_id=cid, subject_id=subj))
        for rid, name, cap, proj in CLASSROOMS:
            s.add(m.Classroom(id=rid, name=name, capacity=cap, has_projector=proj))
        s.flush()

    def build_students(self, s) -> None:
        all_topics = [t for topics in PHYSICS_CHAPTERS.values() for t in topics]
        n = 0
        used_names: set[str] = set()
        for cid, count in SECTIONS.items():
            for roll in range(1, count + 1):
                n += 1
                gender = self.rng.choice(["F", "M"])
                while True:
                    first = self.fake.first_name_female() if gender == "F" else self.fake.first_name_male()
                    name = f"{first} {self.fake.last_name()}"
                    if name not in used_names:
                        used_names.add(name)
                        break
                st = m.Student(id=f"S{n:04d}", name=name, roll_no=roll, class_id=cid, gender=gender)
                s.add(st)
                self.students.append(st)
                self.ability[st.id] = min(92.0, max(22.0, self.rng.gauss(67, 13) + SECTION_OFFSET[cid]))
                for subj in SUBJECTS:
                    self.subject_offset[(st.id, subj)] = self.rng.gauss(0, 7)
                self.weak_topics[st.id] = self.rng.sample(all_topics, k=self.rng.choice([1, 2, 2]))
                r = self.rng.random()
                self.trend[st.id] = "declining" if r < 0.10 else "improving" if r < 0.18 else "stable"
        s.flush()

        # parents (with deliberate gaps)
        p = 0
        for st in self.students:
            if st.id == "S0042":  # edge case: no parent contact on record
                continue
            surname = st.name.split()[-1]
            relations = ["Mother", "Father"] if self.rng.random() < 0.6 else [self.rng.choice(["Mother", "Father"])]
            for rel in relations:
                p += 1
                first = self.fake.first_name_female() if rel == "Mother" else self.fake.first_name_male()
                email_only = st.id in {"S0017", "S0088"}
                s.add(m.Parent(
                    id=f"P{p:04d}", student_id=st.id, name=f"{first} {surname}", relation=rel,
                    phone=None if email_only else f"+91-90000-{p:05d}",
                    email=f"{first.lower()}.{surname.lower()}{p}@example.com",
                    preferred_language=self.rng.choice(["English", "English", "Telugu", "Hindi"]),
                ))
        s.flush()

    # ------------------------------------------------------------------ assessments
    def build_question_bank(self, s) -> None:
        for q in PHYSICS_QUESTION_BANK:
            s.add(m.QuestionBankItem(subject_id="PHY", grade=10, **q))
        s.flush()

    def _pick_questions(self, chapters: list[str]) -> list[dict]:
        """5 MCQ (2) + 4 short (5) + 2 long (10) = 50 marks from the given chapters."""
        pool = [q for q in PHYSICS_QUESTION_BANK if q["chapter"] in chapters]
        picked: list[dict] = []
        for qtype, k in (("mcq", 5), ("short", 4), ("long", 2)):
            cands = [q for q in pool if q["qtype"] == qtype]
            picked.extend(self.rng.sample(cands, k=min(k, len(cands))))
        return picked

    def _student_latent(self, sid: str, subj: str, exam_idx: int) -> float:
        latent = self.ability[sid] + self.subject_offset[(sid, subj)]
        trend = self.trend[sid]
        if trend == "declining" and exam_idx == 2:
            latent -= 24
        elif trend == "improving":
            latent += 6 * exam_idx
        return latent

    def build_physics_exams(self, s) -> None:
        for idx, spec in enumerate(SEEDED_PHYSICS_EXAMS):
            exam = m.Examination(
                id=spec["id"], title=spec["title"], subject_id="PHY", grade=10,
                exam_type=spec["exam_type"], exam_date=date.fromisoformat(spec["date"]),
                total_marks=50, duration_minutes=90, status="completed", source="seed",
            )
            s.add(exam)
            questions: list[m.ExamQuestion] = []
            for num, q in enumerate(self._pick_questions(spec["chapters"]), start=1):
                eq = m.ExamQuestion(exam_id=exam.id, number=num, qtype=q["qtype"], text=q["text"],
                                    chapter=q["chapter"], topic=q["topic"], difficulty=q["difficulty"],
                                    marks=q["marks"], options=q.get("options"),
                                    correct_option=q.get("correct_option"), answer_key=q.get("answer_key"))
                s.add(eq)
                questions.append(eq)
            s.flush()

            is_mid = spec["id"] == "EXM-PHY10-MID"
            absent = {"S0009", "S0051", "S0077"} if is_mid else set()
            exact_threshold = {"S0040", "S0083"} if is_mid else set()

            for st in self.students:
                if st.id in absent:
                    s.add(m.Result(student_id=st.id, exam_id=exam.id, marks_obtained=None, absent=True))
                    continue
                latent = self._student_latent(st.id, "PHY", idx)
                scores: list[float] = []
                for eq in questions:
                    v = latent + DIFFICULTY_OFFSET[eq.difficulty] + self.rng.gauss(0, 9)
                    if eq.topic in self.weak_topics[st.id]:
                        v -= 30
                    p = min(1.0, max(0.0, v / 100))
                    if eq.qtype == "mcq":
                        scores.append(eq.marks if self.rng.random() < p else 0.0)
                    else:
                        scores.append(_round_half(min(eq.marks, max(0.0, eq.marks * (p + self.rng.gauss(0, 0.08))))))
                if st.id in exact_threshold:
                    scores = self._force_total(scores, questions, target=20.0)
                total = sum(scores)
                for eq, sc in zip(questions, scores, strict=True):
                    s.add(m.QuestionScore(student_id=st.id, exam_id=exam.id, question_id=eq.id,
                                          marks_awarded=sc, auto_graded=eq.qtype == "mcq"))
                if is_mid and st.id == "S0005":  # edge case: stale duplicate inserted first
                    s.add(m.Result(student_id=st.id, exam_id=exam.id, marks_obtained=max(0.0, total - 7)))
                s.add(m.Result(student_id=st.id, exam_id=exam.id, marks_obtained=total))
            s.flush()

    def _force_total(self, scores: list[float], questions: list[m.ExamQuestion], target: float) -> list[float]:
        scores = list(scores)
        # MCQs are all-or-nothing: fix them first, then spread the rest over open questions
        diff = target - sum(scores)
        for i, eq in enumerate(questions):
            if eq.qtype == "mcq" and diff <= -eq.marks and scores[i] > 0:
                scores[i] = 0.0
                diff += eq.marks
        for i, eq in enumerate(questions):
            if eq.qtype == "mcq" or diff == 0:
                continue
            new = min(eq.marks, max(0.0, scores[i] + diff))
            diff -= new - scores[i]
            scores[i] = new
        assert sum(scores) == target, (sum(scores), target)
        return scores

    def build_other_exams(self, s) -> None:
        for subj in SUBJECTS:
            if subj == "PHY":
                continue
            for idx, (code, label, etype, d) in enumerate(OTHER_SUBJECT_EXAMS):
                exam = m.Examination(id=f"EXM-{subj}10-{code}", title=f"Class 10 {SUBJECTS[subj]} - {label}",
                                     subject_id=subj, grade=10, exam_type=etype, exam_date=d,
                                     total_marks=50, status="completed", source="seed")
                s.add(exam)
                for st in self.students:
                    latent = self._student_latent(st.id, subj, idx) + self.rng.gauss(0, 8)
                    s.add(m.Result(student_id=st.id, exam_id=exam.id,
                                   marks_obtained=_round_half(min(50.0, max(0.0, latent / 2)))))
        s.flush()

    # ------------------------------------------------------------------ scheduling
    def build_timetable(self, s) -> None:
        teacher_of = {(cid, subj): tid for tid, _, subj, secs in TEACHERS for cid in secs}
        busy_teacher: set[tuple[str, int, int]] = set()
        busy_class: set[tuple[str, int, int]] = set()
        slots = [(d, p) for d in range(6) for p, _, _ in PERIODS if not (d == 5 and p > 4)]
        for cid in SECTIONS:
            demand = [subj for subj, n in PERIODS_PER_WEEK.items() for _ in range(n)]
            self.rng.shuffle(demand)
            for subj in demand:
                tid = teacher_of[(cid, subj)]
                order = slots[:]
                self.rng.shuffle(order)
                for d, p in order:
                    if (cid, d, p) in busy_class or (tid, d, p) in busy_teacher:
                        continue
                    _, start, end = PERIODS[p - 1]
                    room = "LAB-PHY" if subj == "PHY" and self.rng.random() < 0.3 else HOMEROOM[cid]
                    s.add(m.TimetableSlot(day_of_week=d, period=p, start_time=start, end_time=end,
                                          class_id=cid, subject_id=subj, teacher_id=tid, classroom_id=room))
                    busy_class.add((cid, d, p))
                    busy_teacher.add((tid, d, p))
                    break
        s.flush()

    def build_calendar(self, s, anchor: date) -> None:
        """Dated events for the week starting `anchor` (next Monday)."""
        events = [
            ("Science department meeting", 2, time(15, 0), time(16, 0), "T01", "SEM-1", "meeting"),
            ("Lakshmi Rao - half-day leave", 4, time(12, 0), time(17, 0), "T01", None, "leave"),
            ("Science exhibition preparation", 3, time(15, 0), time(17, 0), "T07", "LAB-PHY", "booking"),
            ("Parent-teacher association meeting", 1, time(15, 0), time(16, 30), "T09", "SEM-1", "booking"),
            ("Mathematics olympiad coaching", 0, time(15, 0), time(16, 0), "T05", "R104", "booking"),
        ]
        for i, (title, day, start, end, tid, room, etype) in enumerate(events, start=1):
            s.add(m.CalendarEvent(id=f"EVT-{i:04d}", title=title, event_date=anchor + timedelta(days=day),
                                  start_time=start, end_time=end, teacher_id=tid, classroom_id=room,
                                  event_type=etype, status="scheduled"))
        s.flush()


def reset_database() -> None:
    engine = get_engine()
    m.Base.metadata.drop_all(engine)
    m.Base.metadata.create_all(engine)
    settings = get_settings()
    for folder in (settings.index_dir, settings.uploads_dir, settings.exports_dir):
        for f in folder.glob("*"):
            if f.is_file():
                f.unlink()


def seed_documents() -> list[str]:
    """Register + index the synthetic textbook chapters as the school's content library."""
    from backend.db.make_samples import SAMPLE_DIR, build_samples
    from backend.services import documents as docs

    chapter_files = sorted(SAMPLE_DIR.glob("class10_physics_ch*.pdf")) or [
        p for p in build_samples() if "_ch" in p.name]
    ids = []
    with session_scope() as s:
        for path in chapter_files:
            doc, _ = docs.register_file(s, path, path.name, purpose="content", subject_id="PHY")
            docs.ingest(s, doc.id)
            ids.append(doc.id)
    return ids


def seed(anchor: date | None = None, with_documents: bool = True) -> dict[str, int]:
    gen = Generator()
    with session_scope() as s:
        gen.build_structure(s)
        gen.build_students(s)
        gen.build_question_bank(s)
        gen.build_physics_exams(s)
        gen.build_other_exams(s)
        gen.build_timetable(s)
        gen.build_calendar(s, anchor or next_monday())
    if with_documents:
        seed_documents()
    with session_scope() as s:
        counts = {
            name: s.query(model).count()
            for name, model in [
                ("students", m.Student), ("teachers", m.Teacher), ("classes", m.SchoolClass),
                ("subjects", m.Subject), ("parents", m.Parent), ("examinations", m.Examination),
                ("results", m.Result), ("question_scores", m.QuestionScore),
                ("question_bank", m.QuestionBankItem), ("timetable_slots", m.TimetableSlot),
                ("calendar_events", m.CalendarEvent), ("classrooms", m.Classroom),
                ("documents", m.Document), ("document_chunks", m.DocumentChunk),
            ]
        }
    return counts


def ensure_seeded() -> None:
    """Create + seed the DB on first run (used by the API startup)."""
    settings = get_settings()
    if not settings.sqlite_path.exists():
        reset_database()
        seed()
        return
    m.Base.metadata.create_all(get_engine())  # add any new tables


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the EduPilot synthetic school database")
    parser.add_argument("--reset", action="store_true", help="drop and recreate all tables first")
    args = parser.parse_args()
    if get_settings().sqlite_path.exists() and not args.reset:
        print("Database already exists. Use --reset to rebuild it from scratch.")
        return
    reset_database()
    counts = seed()
    print(f"Seeded {get_settings().sqlite_path}")
    for k, v in counts.items():
        print(f"  {k:<16} {v}")


if __name__ == "__main__":
    main()
