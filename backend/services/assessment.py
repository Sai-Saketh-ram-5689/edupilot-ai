"""Question-paper generation: deterministic blueprint, validation, versioning and PDF export.

The LLM only writes question *text* (plus options, model answers, rubrics) for slots
that this module defines. Marks, counts, difficulty shares, totals, rubric sums and
duplicate checks are all computed here, so a paper can never be saved with wrong
numbers. Every change creates a new exam version (immutable history).
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db import models as m
from backend.db.curriculum import PHYSICS_CHAPTERS
from backend.services import artifacts
from backend.services.common import DomainError, new_id, normalise_subject
from backend.services.pdf import Block, build_pdf

GEN_MARKS = {"mcq": 1.0, "short": 3.0, "long": 5.0}
SECTION = {"mcq": "A", "short": "B", "long": "C"}
SECTION_TITLE = {"A": "Section A - Multiple choice", "B": "Section B - Short answer", "C": "Section C - Long answer"}
DIFFICULTY_MIX = {"easy": {"easy": 0.5, "medium": 0.4, "hard": 0.1},
                  "balanced": {"easy": 0.3, "medium": 0.5, "hard": 0.2},
                  "hard": {"easy": 0.1, "medium": 0.4, "hard": 0.5}}
HARDER = {"easy": "balanced", "balanced": "hard", "hard": "hard"}
EASIER = {"hard": "balanced", "balanced": "easy", "easy": "easy"}
DUPLICATE_JACCARD = 0.6
_STOP = set(["a", "an", "the", "of", "in", "on", "at", "to", "is", "are", "was", "were", "be", "by", "for", "and", "or", "with", "what", "which", "how", "why", "when", "does", "do", "explain", "state", "define", "give", "write", "find", "calculate", "its", "it", "this", "that", "from", "as", "into"])


# ----------------------------------------------------------------------------- blueprint
def resolve_chapters(chapters: list[str] | None) -> list[str]:
    if not chapters or any(c.strip().lower() in ("all", "full syllabus", "entire syllabus") for c in chapters):
        return list(PHYSICS_CHAPTERS)
    out = []
    for raw in chapters:
        key = raw.strip().lower()
        hits = [ch for ch in PHYSICS_CHAPTERS if key in ch.lower() or ch.lower().startswith(key)
                or (key.startswith("ch") and key[-1:].isdigit() and list(PHYSICS_CHAPTERS).index(ch) + 1 == int(key[-1]))]
        if not hits and ("eye" in key or "colour" in key):
            hits = [ch for ch in PHYSICS_CHAPTERS if "Eye" in ch]
        if not hits and "magnet" in key:
            hits = [ch for ch in PHYSICS_CHAPTERS if "Magnetic" in ch]
        if not hits:
            raise DomainError(f"Unknown chapter '{raw}'. Available: {'; '.join(PHYSICS_CHAPTERS)}.")
        for h in hits:
            if h not in out:
                out.append(h)
    return out


def _counts(total: int, marks: dict[str, float], given: dict[str, int | None]) -> dict[str, int]:
    if all(v is not None for v in given.values()):
        counts = {k: int(v or 0) for k, v in given.items()}
    else:
        long_n = given["long"] if given["long"] is not None else max(0, round(0.3 * total / marks["long"]))
        short_n = given["short"] if given["short"] is not None else max(0, round(0.4 * total / marks["short"]))
        while long_n * marks["long"] + short_n * marks["short"] > total and short_n > 0 and given["short"] is None:
            short_n -= 1
        rest = total - long_n * marks["long"] - short_n * marks["short"]
        mcq_n = given["mcq"] if given["mcq"] is not None else int(rest // marks["mcq"])
        counts = {"mcq": int(mcq_n), "short": int(short_n), "long": int(long_n)}
    got = sum(counts[k] * marks[k] for k in counts)
    if abs(got - total) > 1e-6:
        raise DomainError(
            f"{counts['mcq']} MCQ x {marks['mcq']:g} + {counts['short']} short x {marks['short']:g} + "
            f"{counts['long']} long x {marks['long']:g} = {got:g} marks, not {total}. Adjust the counts or marks.")
    if sum(counts.values()) == 0:
        raise DomainError("The paper would have no questions.")
    return counts


def build_blueprint(subject: str | None, chapters: list[str] | None, total_marks: int, difficulty: str = "balanced",
                    mcq_count: int | None = None, short_count: int | None = None, long_count: int | None = None,
                    marks_per_type: dict[str, float] | None = None) -> dict[str, Any]:
    if (normalise_subject(subject) or "PHY") != "PHY":
        raise DomainError("Only the Class 10 Physics syllabus is loaded, so papers can be generated for Physics only.")
    if not 10 <= total_marks <= 100:
        raise DomainError("Total marks must be between 10 and 100.")
    if difficulty not in DIFFICULTY_MIX:
        raise DomainError(f"Difficulty must be one of {list(DIFFICULTY_MIX)}.")
    chs = resolve_chapters(chapters)
    marks = {**GEN_MARKS, **{k: float(v) for k, v in (marks_per_type or {}).items() if k in GEN_MARKS and v > 0}}
    counts = _counts(total_marks, marks, {"mcq": mcq_count, "short": short_count, "long": long_count})

    slots: list[dict[str, Any]] = []
    for qtype in ("mcq", "short", "long"):
        slots += [{"qtype": qtype, "section": SECTION[qtype], "marks": marks[qtype]} for _ in range(counts[qtype])]
    # difficulty: biggest questions first, give each the level with the largest remaining deficit
    mix = DIFFICULTY_MIX[difficulty]
    target = {d: share * total_marks for d, share in mix.items()}
    assigned = {d: 0.0 for d in mix}
    for slot in sorted(slots, key=lambda s: -s["marks"]):
        level = max(("medium", "easy", "hard"), key=lambda d: target[d] - assigned[d])
        slot["difficulty"] = level
        assigned[level] += slot["marks"]
    # topics: interleave chapters so every chapter is covered, rotate through their topics
    topic_cycle: list[tuple[str, str]] = []
    longest = max(len(PHYSICS_CHAPTERS[c]) for c in chs)
    for i in range(longest):
        for c in chs:
            if i < len(PHYSICS_CHAPTERS[c]):
                topic_cycle.append((c, PHYSICS_CHAPTERS[c][i]))
    for i, slot in enumerate(slots):
        slot["number"] = i + 1
        slot["chapter"], slot["topic"] = topic_cycle[i % len(topic_cycle)]
    return {"subject": "Physics", "subject_id": "PHY", "chapters": chs, "total_marks": total_marks,
            "difficulty": difficulty, "marks_per_type": marks, "counts": counts,
            "difficulty_marks": {d: round(v, 2) for d, v in assigned.items()},
            "slots": [{k: s[k] for k in ("number", "section", "qtype", "marks", "difficulty", "chapter", "topic")}
                      for s in slots]}


def _title(bp: dict[str, Any], version: int) -> str:
    chs = bp["chapters"]
    scope = "Full syllabus" if len(chs) == len(PHYSICS_CHAPTERS) else ", ".join(c.split(" - ")[0] for c in chs)
    return f"Class 10 Physics - {scope} ({bp['total_marks']:g} marks, {bp['difficulty']})" + (f" v{version}" if version > 1 else "")


def create_draft(session: Session, bp: dict[str, Any], conversation_id: str | None = None,
                 parent: m.Examination | None = None, avoid_parent: bool = False) -> m.Examination:
    version = (parent.version + 1) if parent else 1
    exam = m.Examination(id=new_id("EXM-GEN"), title=_title(bp, version), subject_id="PHY", grade=10,
                         exam_type="generated", exam_date=None, total_marks=bp["total_marks"],
                         duration_minutes=int(30 + bp["total_marks"]), status="draft", source="generated",
                         spec={**bp, "conversation_id": conversation_id, "avoid_parent": avoid_parent},
                         parent_exam_id=parent.id if parent else None, version=version)
    session.add(exam)
    session.flush()
    return exam


def get_exam(session: Session, exam_id: str) -> m.Examination:
    exam = session.get(m.Examination, exam_id.strip().upper())
    if exam is None:
        latest = [e.id for e in session.scalars(select(m.Examination).where(m.Examination.source == "generated")
                                                .order_by(m.Examination.created_at.desc()).limit(5)).all()]
        raise DomainError(f"Unknown exam '{exam_id}'." + (f" Recent generated papers: {', '.join(latest)}." if latest else ""))
    return exam


def derive_blueprint(session: Session, based_on: str, total_marks: int | None = None, difficulty: str | None = None,
                     chapters: list[str] | None = None, counts: dict[str, int | None] | None = None) -> tuple[dict[str, Any], m.Examination]:
    parent = get_exam(session, based_on)
    if not parent.spec:
        raise DomainError(f"{parent.id} was not generated here, so it has no blueprint to modify.")
    old = parent.spec
    level = old["difficulty"]
    if difficulty in ("harder", "increase", "more difficult"):
        level = HARDER[level]
    elif difficulty in ("easier", "decrease", "less difficult"):
        level = EASIER[level]
    elif difficulty:
        level = difficulty
    total = total_marks or int(old["total_marks"])
    c = counts or {}
    keep_counts = total == old["total_marks"] and not any(v is not None for v in c.values())
    bp = build_blueprint("Physics", chapters or old["chapters"], total, level,
                         c.get("mcq") if not keep_counts else old["counts"]["mcq"],
                         c.get("short") if not keep_counts else old["counts"]["short"],
                         c.get("long") if not keep_counts else old["counts"]["long"], old.get("marks_per_type"))
    if difficulty in ("harder", "increase", "more difficult") and level == old["difficulty"] == "hard":
        bp["note"] = "The paper was already at the hardest difficulty mix."
    return bp, parent


# ----------------------------------------------------------------------------- validation
def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP and len(w) > 2}


def similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


def _norm_option(v: str | None) -> str:
    v = (v or "").strip().upper().strip("().:")
    return v[:1] if v[:1] in "ABCD" else ""


def check_question(q: dict[str, Any], slot: dict[str, Any], others: list[tuple[str, str]]) -> list[str]:
    """All problems with one generated question (empty list = valid). `others` = (label, text) to compare against."""
    problems: list[str] = []
    text = (q.get("text") or "").strip()
    if not 15 <= len(text) <= 1500:
        problems.append("question text must be 15-1500 characters")
    if slot["qtype"] == "mcq":
        opts = [str(o).strip() for o in (q.get("options") or [])]
        if len(opts) != 4 or any(not o for o in opts):
            problems.append("an MCQ needs exactly 4 non-empty options")
        elif len({o.lower() for o in opts}) != 4:
            problems.append("MCQ options must be different from each other")
        if not _norm_option(q.get("correct_option")):
            problems.append("correct_option must be one of A, B, C, D")
    else:
        if len((q.get("answer_key") or "").strip()) < 20:
            problems.append("a descriptive question needs a model answer (answer_key) of at least 20 characters")
        rubric = q.get("rubric") or []
        if not rubric:
            problems.append("a descriptive question needs a marking rubric")
        else:
            if any(float(r.get("marks") or 0) <= 0 or not str(r.get("criterion") or "").strip() for r in rubric):
                problems.append("every rubric criterion needs a description and positive marks")
            total = sum(float(r.get("marks") or 0) for r in rubric)
            if abs(total - slot["marks"]) > 0.01:
                problems.append(f"rubric marks add up to {total:g} but the question is worth {slot['marks']:g}")
    for label, other in others:
        sim = similarity(text, other)
        if sim >= DUPLICATE_JACCARD:
            problems.append(f"too similar to {label} (similarity {sim:.2f}); write a different question")
            break
    return problems


def _source_refs(session: Session, ids: list[int] | None) -> list[dict[str, Any]]:
    if not ids:
        return []
    rows = session.execute(select(m.DocumentChunk.id, m.DocumentChunk.page, m.DocumentChunk.section,
                                  m.Document.filename).join(m.Document, m.Document.id == m.DocumentChunk.document_id)
                           .where(m.DocumentChunk.id.in_([int(i) for i in ids if str(i).isdigit()]))).all()
    return [{"chunk_id": r.id, "document": r.filename, "page": r.page, "section": r.section} for r in rows]


def _avoid_list(session: Session, exam: m.Examination) -> list[tuple[str, str]]:
    if not (exam.spec or {}).get("avoid_parent") or not exam.parent_exam_id:
        return []
    parent = session.get(m.Examination, exam.parent_exam_id)
    return [(f"Q{q.number} of the previous version", q.text) for q in parent.questions] if parent else []


def save_questions(session: Session, exam_id: str, questions: list[dict[str, Any]],
                   conversation_id: str | None = None) -> dict[str, Any]:
    exam = get_exam(session, exam_id)
    if exam.status != "draft":
        raise DomainError(f"{exam.id} is already {exam.status}. Modify it to create a new version instead.")
    slots = {s["number"]: s for s in exam.spec["slots"]}
    saved = {q.number: q for q in session.scalars(select(m.ExamQuestion).where(m.ExamQuestion.exam_id == exam.id)).all()}
    avoid = _avoid_list(session, exam)
    issues: list[dict[str, Any]] = []
    accepted = []
    for q in questions:
        n = q.get("number")
        if n not in slots:
            issues.append({"number": n, "problems": [f"there is no question number {n} in the blueprint"]})
            continue
        others = [(f"Q{k}", v.text) for k, v in saved.items() if k != n] + \
                 [(f"Q{a['number']}", a["text"]) for a in accepted if a["number"] != n] + avoid
        problems = check_question(q, slots[n], others)
        if problems:
            issues.append({"number": n, "problems": problems})
            continue
        accepted.append(q)
        slot = slots[n]
        if n in saved:
            session.delete(saved.pop(n))
            session.flush()
        row = m.ExamQuestion(exam_id=exam.id, number=n, qtype=slot["qtype"], text=q["text"].strip(),
                             chapter=slot["chapter"], topic=slot["topic"], difficulty=slot["difficulty"],
                             marks=slot["marks"],
                             options=[str(o).strip() for o in q["options"]] if slot["qtype"] == "mcq" else None,
                             correct_option=_norm_option(q.get("correct_option")) if slot["qtype"] == "mcq" else None,
                             answer_key=(q.get("answer_key") or "").strip() or None,
                             rubric=[{"criterion": str(r["criterion"]).strip(), "marks": float(r["marks"])}
                                     for r in q.get("rubric") or []] if slot["qtype"] != "mcq" else None,
                             source_refs=_source_refs(session, q.get("source_chunk_ids")))
        session.add(row)
        saved[n] = row
    session.flush()
    missing = sorted(set(slots) - set(saved))
    result: dict[str, Any] = {"exam_id": exam.id, "accepted": [a["number"] for a in accepted], "issues": issues,
                              "missing": missing, "status": exam.status}
    if not missing:
        result.update(finalise_draft(session, exam, conversation_id))
    return result


def paper_checks(exam: m.Examination, questions: list[m.ExamQuestion]) -> list[str]:
    """Paper-level deterministic validation (run before a paper becomes 'ready')."""
    spec = exam.spec
    problems = []
    total = sum(q.marks for q in questions)
    if abs(total - exam.total_marks) > 1e-6:
        problems.append(f"question marks add up to {total:g}, not {exam.total_marks:g}")
    for d, target in spec["difficulty_marks"].items():
        got = sum(q.marks for q in questions if q.difficulty == d)
        if abs(got - target) > 1e-6:
            problems.append(f"{d} questions carry {got:g} marks instead of {target:g}")
    for t, n in spec["counts"].items():
        if sum(1 for q in questions if q.qtype == t) != n:
            problems.append(f"expected {n} {t} questions")
    return problems


def finalise_draft(session: Session, exam: m.Examination, conversation_id: str | None) -> dict[str, Any]:
    session.refresh(exam)
    problems = paper_checks(exam, exam.questions)
    if problems:
        return {"status": "draft", "paper_problems": problems}
    exam.status = "ready"
    arts = export_paper(session, exam, conversation_id)
    return {"status": "ready", "artifacts": arts}


# ----------------------------------------------------------------------------- export & views
def export_paper(session: Session, exam: m.Examination, conversation_id: str | None) -> list[dict[str, Any]]:
    qs = exam.questions
    header: list[Block] = [("h1", exam.title),
                           ("small", f"Exam ID {exam.id} - Time: {exam.duration_minutes} minutes - "
                                     f"Maximum marks: {exam.total_marks:g} - Generated {date.today()}"),
                           ("banner", "AI-assisted draft: review every question before use.")]
    paper: list[Block] = [*header, ("p", "Answer all questions. Marks are shown in brackets.")]
    key: list[Block] = [("h1", f"Answer key & marking scheme - {exam.title}"), *header[1:]]
    for sec in ("A", "B", "C"):
        sec_qs = [q for q in qs if SECTION[q.qtype] == sec]
        if not sec_qs:
            continue
        paper.append(("h2", f"{SECTION_TITLE[sec]} ({sum(q.marks for q in sec_qs):g} marks)"))
        key.append(("h2", SECTION_TITLE[sec]))
        for q in sec_qs:
            lines = [("p", f"Q{q.number}. {q.text}  [{q.marks:g}]")]
            lines += [("small", f"    ({lbl}) {o}") for lbl, o in zip("ABCD", q.options or [], strict=False)]
            paper.append(("keep", lines))
            k: list[tuple[str, str]] = [("p", f"Q{q.number} [{q.topic}; {q.difficulty}; {q.marks:g} marks]")]
            if q.qtype == "mcq":
                k.append(("p", f"Answer: ({q.correct_option}) {(q.options or ['?'] * 4)['ABCD'.index(q.correct_option or 'A')]}"))
                if q.answer_key:
                    k.append(("small", q.answer_key))
            else:
                k.append(("p", f"Model answer: {q.answer_key}"))
                k += [("small", f"  - {r['criterion']} ({r['marks']:g})") for r in q.rubric or []]
            if q.source_refs:
                k.append(("small", "Source: " + "; ".join(f"{r['document']} p.{r['page']}" for r in q.source_refs)))
            key.append(("keep", k))
    footer = f"EduPilot generated paper {exam.id} (v{exam.version})"
    p1 = build_pdf(artifacts.export_path(f"{exam.id}_question_paper.pdf"), paper, footer)
    p2 = build_pdf(artifacts.export_path(f"{exam.id}_answer_key.pdf"), key, footer + " - answer key, teachers only")
    a1 = artifacts.register(session, "question_paper", f"Question paper - {exam.title}", p1, conversation_id,
                            {"exam_id": exam.id})
    a2 = artifacts.register(session, "answer_key", f"Answer key - {exam.title}", p2, conversation_id,
                            {"exam_id": exam.id})
    return [artifacts.describe(a1), artifacts.describe(a2)]


def paper_artifacts(session: Session, exam_id: str) -> list[dict[str, Any]]:
    rows = session.scalars(select(m.Artifact).where(m.Artifact.kind.in_(("question_paper", "answer_key")))
                           .order_by(m.Artifact.created_at.desc())).all()
    return [artifacts.describe(a) for a in rows if (a.meta or {}).get("exam_id") == exam_id]


def paper_view(session: Session, exam_id: str, include_answers: bool = False) -> dict[str, Any]:
    exam = get_exam(session, exam_id)
    qs = []
    for q in exam.questions:
        item = {"number": q.number, "section": SECTION.get(q.qtype, "-"), "qtype": q.qtype, "marks": q.marks,
                "difficulty": q.difficulty, "topic": q.topic, "text": q.text, "options": q.options,
                "sources": ", ".join(f"p.{r['page']}" for r in q.source_refs or [])}
        if include_answers:
            item.update(correct_option=q.correct_option, answer_key=q.answer_key, rubric=q.rubric)
        qs.append(item)
    spec = exam.spec or {}
    return {"exam_id": exam.id, "title": exam.title, "status": exam.status, "version": exam.version,
            "parent_exam_id": exam.parent_exam_id, "total_marks": exam.total_marks,
            "duration_minutes": exam.duration_minutes, "chapters": spec.get("chapters"),
            "difficulty": spec.get("difficulty"), "counts": spec.get("counts"),
            "difficulty_marks": spec.get("difficulty_marks"), "questions": qs,
            "downloads": paper_artifacts(session, exam.id)}


def replace_question(session: Session, exam_id: str, number: int, question: dict[str, Any],
                     conversation_id: str | None = None) -> dict[str, Any]:
    """New version of a ready paper with one question replaced (all checks re-run)."""
    old = get_exam(session, exam_id)
    if old.status not in ("ready", "draft"):
        raise DomainError(f"{old.id} is {old.status} and cannot be edited.")
    slots = {s["number"]: s for s in old.spec["slots"]}
    if number not in slots:
        raise DomainError(f"{old.id} has questions 1-{len(slots)}; there is no question {number}.")
    others = [(f"Q{q.number}", q.text) for q in old.questions if q.number != number]
    current = next((q for q in old.questions if q.number == number), None)
    if current:
        others.append((f"the question being replaced (Q{number})", current.text))
    problems = check_question({**question, "number": number}, slots[number], others)
    if problems:
        raise DomainError(f"The replacement for Q{number} was rejected: {'; '.join(problems)}.")
    new = create_draft(session, old.spec, conversation_id, parent=old)
    copies = [{"number": q.number, "text": q.text, "options": q.options, "correct_option": q.correct_option,
               "answer_key": q.answer_key, "rubric": q.rubric,
               "source_chunk_ids": [r["chunk_id"] for r in q.source_refs or []]}
              for q in old.questions if q.number != number]
    res = save_questions(session, new.id, [*copies, {**question, "number": number}], conversation_id)
    return {**res, "replaced_number": number, "previous_exam_id": old.id}


def list_generated(session: Session, conversation_id: str | None = None) -> list[dict[str, Any]]:
    rows = session.scalars(select(m.Examination).where(m.Examination.source == "generated")
                           .order_by(m.Examination.created_at.desc()).limit(20)).all()
    return [{"exam_id": e.id, "title": e.title, "status": e.status, "version": e.version,
             "parent_exam_id": e.parent_exam_id, "total_marks": e.total_marks,
             "questions": len(e.questions)} for e in rows
            if not conversation_id or (e.spec or {}).get("conversation_id") in (None, conversation_id)]
