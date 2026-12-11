"""Unit tests for deterministic analytics (no MCP, no LLM)."""

from __future__ import annotations

import pandas as pd
import pytest

from backend.db import models as m
from backend.db.session import session_scope
from backend.services import analytics as svc
from backend.services.common import DomainError, normalise_class_ids


def test_seed_is_deterministic_and_has_expected_volume():
    with session_scope() as s:
        assert s.query(m.Student).count() == 100
        assert s.query(m.Teacher).count() == 10
        assert s.query(m.SchoolClass).count() == 3
        assert s.query(m.Result).count() >= 500
        # documented edge cases
        mid = "EXM-PHY10-MID"
        assert s.query(m.Result).filter_by(exam_id=mid, absent=True).count() == 3
        assert s.query(m.Result).filter_by(exam_id=mid, student_id="S0005").count() == 2  # duplicate
        assert s.query(m.Parent).filter_by(student_id="S0042").count() == 0


def test_latest_exam_resolution():
    with session_scope() as s:
        assert svc.resolve_exam(s, None, "physics").id == "EXM-PHY10-MID"
        assert svc.resolve_exam(s, None, "Physics", which="previous").id == "EXM-PHY10-UT2"


def test_unknown_exam_gives_helpful_error():
    with session_scope() as s, pytest.raises(DomainError, match="Available exams"):
        svc.resolve_exam(s, "EXM-PHY10-FINAL", None)


@pytest.mark.parametrize("raw,expected", [("B", "10-B"), ("Section B", "10-B"), ("10B", "10-B"), ("10-c", "10-C")])
def test_class_normalisation(raw, expected):
    with session_scope() as s:
        assert normalise_class_ids(s, [raw]) == [expected]


def test_filter_below_threshold_is_strict_and_excludes_absent():
    with session_scope() as s:
        exam = svc.resolve_exam(s, "EXM-PHY10-MID", None)
        res = svc.filter_students(s, exam, max_pct=40)
        pcts = [r["percentage"] for r in res["students"]]
        assert all(p < 40 for p in pcts)
        assert {r["student_id"] for r in res["at_threshold_not_included"]} == {"S0040", "S0083"}
        assert len(res["excluded_absent"]) == 3
        assert res["duplicates_removed"] == 1


def test_filter_matches_independent_pandas_calculation():
    """Cross-check the service against a from-scratch SQL + Pandas computation."""
    with session_scope() as s:
        exam = svc.resolve_exam(s, "EXM-PHY10-MID", None)
        res = svc.filter_students(s, exam, max_pct=40, class_ids=["10-B"])
        rows = s.query(m.Result.id, m.Result.student_id, m.Result.marks_obtained, m.Student.class_id).join(
            m.Student, m.Student.id == m.Result.student_id).filter(m.Result.exam_id == exam.id).all()
    df = pd.DataFrame(rows, columns=["id", "sid", "marks", "cls"]).sort_values("id").drop_duplicates("sid", keep="last")
    expected = set(df[(df.cls == "10-B") & (df.marks / 50 * 100 < 40)].sid)
    assert {r["student_id"] for r in res["students"]} == expected


def test_class_statistics_by_section():
    with session_scope() as s:
        exam = svc.resolve_exam(s, None, "Physics")
        stats = svc.class_statistics(s, exam, group_by_class=True)
    assert set(stats["by_class"]) == {"10-A", "10-B", "10-C"}
    assert stats["overall"]["absent"] == 3
    assert stats["by_class"]["10-B"]["average_pct"] < stats["by_class"]["10-A"]["average_pct"]


def test_topic_performance_sorted_weakest_first():
    with session_scope() as s:
        exam = svc.resolve_exam(s, None, "Physics")
        tp = svc.topic_performance(s, exam)
    values = [i["average_pct"] for i in tp["items"]]
    assert values == sorted(values)
    assert tp["weakest"] == tp["items"][0]


def test_compare_exams_decline_filter():
    with session_scope() as s:
        exam = svc.resolve_exam(s, None, "Physics")
        base = svc.previous_exam(s, exam)
        res = svc.compare_exams(s, exam, base, min_change_pct=15, direction="decline")
    assert res["count"] == len(res["students"]) > 0
    assert all(r["change"] <= -15 for r in res["students"])
