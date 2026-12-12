"""Worksheet skill: gaps (learning MCP) -> textbook passages (documents MCP)
-> optional personal notes (LLM step, number-checked) -> worksheets + PDFs (learning MCP)."""

from __future__ import annotations

import asyncio
import re
from typing import Any

from pydantic import BaseModel, Field

from backend.agents.skills.base import Skill, SkillContext, SkillError, SkillResult


class GenerateWorksheetsArgs(BaseModel):
    student_ids: list[str] = Field(description="Student IDs, or ['@selected'] for the currently selected group.")
    exam_id: str | None = Field(default=None, description="Exam the worksheets follow up on; omit for the latest exam.")
    subject: str = Field(default="Physics", description="Subject name.")
    personal_notes: bool = Field(default=True, description="Add a short AI-written study note per student.")
    regenerate: bool = Field(default=False, description=(
        "Build new worksheets even if this conversation already has worksheets for the same exam, students and "
        "unchanged marks. Only when the teacher explicitly asks to regenerate."))


class _Note(BaseModel):
    student_id: str
    note: str


class _Notes(BaseModel):
    notes: list[_Note]


NOTES_SYSTEM = """You write short, encouraging study notes for Class 10 students.
For each student, write 2 sentences (max 300 characters) addressed to the student ("you"):
name their weakest topic and one concrete revision action. Use ONLY the numbers given in the facts;
do not invent marks, ranks or dates. Return JSON: {"notes": [{"student_id": "...", "note": "..."}]}."""


def _numbers(text: str) -> set[str]:
    return {f"{float(n):g}" for n in re.findall(r"\d+(?:\.\d+)?", text)}


def check_note(note: str, facts: str) -> bool:
    """Deterministic guard: every number in the note (other than small counts like '2 topics' or
    'Class 10') must appear in the student's facts, so the model cannot invent marks."""
    note = note.strip()
    invented = {n for n in _numbers(note) - _numbers(facts) if float(n) > 10 or "." in n}
    return 20 <= len(note) <= 400 and not invented


async def generate_worksheets(args: GenerateWorksheetsArgs, sc: SkillContext) -> SkillResult:
    if not args.student_ids:
        raise SkillError("No students selected. Select a student group first.")
    gaps_res = await sc.call("learning", "identify_learning_gaps",
                             {"student_ids": args.student_ids, "exam_id": args.exam_id, "subject": args.subject})
    sc.card_from(gaps_res)
    gaps = gaps_res.structured["data"]
    students: list[dict[str, Any]] = gaps["details"]
    if not students:
        raise SkillError("None of these students have question-level marks for that exam.")

    # 0) same exam, same students, unchanged final marks -> the existing worksheets are still correct
    reuse = gaps.get("reusable_batch_id")
    if reuse and not args.regenerate:
        listed = await sc.call("learning", "list_worksheets", {"batch_id": reuse})
        data = {**listed.structured["data"], "reused": True}
        arts = [w["artifact_id"] for w in data["worksheets"] if w.get("artifact_id")]
        if data.get("bundle"):
            arts.append(data["bundle"]["artifact_id"])
        return SkillResult(
            summary=(f"Reused worksheet batch {reuse}: worksheets for these {len(data['worksheets'])} students already "
                     "exist in this conversation, and the exam and its final marks are unchanged, so nothing was "
                     "regenerated."),
            data=data, display="worksheets",
            context_updates={"worksheet_batch_id": reuse, "generated_artifact_ids": arts})

    # 1) textbook passages per weak topic (real retrieval over the indexed PDFs)
    topics = {t["topic"]: t["chapter"] for s in students for t in s["weak_topics"]}
    sem = asyncio.Semaphore(4)

    async def fetch(topic: str, chapter: str) -> tuple[str, list[int]]:
        async with sem:
            res = await sc.call("documents", "retrieve_academic_content",
                                {"query": topic, "chapter": chapter, "top_k": 2}, required=False)
        passages = (res.structured or {}).get("data", {}).get("passages", []) if res.ok else []
        return topic, [p["chunk_id"] for p in passages]

    refs = dict(await asyncio.gather(*(fetch(t, c) for t, c in topics.items())))
    missing_refs = [t for t, ids in refs.items() if not ids]

    # 2) optional AI notes; each one is checked, otherwise the template note is used
    notes: dict[str, str] = {}
    if args.personal_notes:
        facts = {s["student_id"]: (f"{s['name'].split()[0]}: exam {s['exam_percentage']}%, trend {s['trend']}; weak: "
                                   + "; ".join(f"{t['topic']} {t['percentage']}%" for t in s["weak_topics"]))
                 for s in students}
        out = await sc.llm_json("personal study notes", NOTES_SYSTEM,
                                "\n".join(f"{sid} | {f}" for sid, f in facts.items()), _Notes)
        if out is not None:
            for n in out.notes:
                if n.student_id in facts and check_note(n.note, facts[n.student_id]):
                    notes[n.student_id] = n.note.strip()

    ids = [s["student_id"] for s in students]
    res = await sc.call("learning", "create_worksheets",
                        {"student_ids": ids, "exam_id": gaps["exam_id"], "subject": args.subject,
                         "references": refs, "notes": notes})
    data = res.structured["data"]
    summary = res.structured["summary"]
    summary += (" Each worksheet cites textbook pages for its topics" if not missing_refs else
                f" No textbook passages found for: {', '.join(missing_refs)}")
    summary += f"; AI notes accepted for {len(notes)}/{len(ids)} students (others use a factual template)." \
        if args.personal_notes else "."
    return SkillResult(summary=summary, data=data, display="worksheets",
                       context_updates=res.structured.get("context_updates", {}))


SKILL = Skill(
    name="generate_worksheets",
    description=("Create personalised practice worksheets (PDF) + 5-day revision plans for students: finds each "
                 "student's weak topics from question-level marks, retrieves matching textbook pages, and builds "
                 "a different worksheet per student. Use student_ids=['@selected'] for the selected group."),
    args_model=GenerateWorksheetsArgs,
    run=generate_worksheets,
    servers=("learning", "documents"),
)
