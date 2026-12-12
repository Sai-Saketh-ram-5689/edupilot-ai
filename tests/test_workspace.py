"""Dashboard views (/api/workspace): read-only, final marks only, same records as the agents."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.db.session import session_scope
from backend.services import evaluation, learning
from backend.services.analytics import filter_students, resolve_exam
from backend.services.common import NO_FINAL_MARKS
from tests.test_audit_fixes import _graded_batch
from tests.test_workflow_services import _ready_paper


@pytest.fixture(scope="module")
def client():
    from backend.app.main import app

    with TestClient(app) as c:
        yield c


def test_exams_and_final_analytics(client):
    exams = client.get("/api/workspace/exams").json()
    assert any(e["exam_id"] == "EXM-PHY10-MID" for e in exams)
    data = client.get("/api/workspace/analytics/EXM-PHY10-MID?threshold=40").json()
    assert data["notice"] is None and data["statistics"]["present"] > 0
    with session_scope() as s:
        expected = filter_students(s, resolve_exam(s, "EXM-PHY10-MID", None), max_pct=40)["count"]
    assert len(data["students"]) == expected and all(x["percentage"] < 40 for x in data["students"])
    assert client.get("/api/workspace/analytics/EXM-NOPE").status_code == 404
    assert client.get("/api/workspace/analytics/EXM-PHY10-MID?threshold=140").status_code == 422


def test_provisional_exam_shows_no_finalised_marks(client, tmp_path):
    with session_scope() as s:
        exam = _ready_paper(s)
        b = _graded_batch(s, exam, ["S0021", "S0022"], tmp_path / "ws.csv")
        appr = evaluation.propose_finalise(s, b, "t-ws")["approval"]["approval_id"]
        exam_id = exam.id
    r = client.get(f"/api/workspace/analytics/{exam_id}")
    assert r.status_code == 200
    data = r.json()
    assert data["statistics"] is None and data["students"] == [] and data["topics"] == []
    assert data["notice"].startswith(NO_FINAL_MARKS) and appr in data["notice"]


def test_worksheets_appear_in_learning_plans_and_documents(client):
    with session_scope() as s:
        res = learning.create_worksheets(s, ["S0007"], "EXM-PHY10-MID", "Physics", conversation_id="t-ws-docs")
    wid, art = res["worksheets"][0]["worksheet_id"], res["worksheets"][0]["artifact_id"]
    plans = client.get("/api/workspace/learning").json()
    row = next(p for p in plans if p["id"] == wid)
    assert row["exam"] == "EXM-PHY10-MID" and row["artifact"] == art and row["topics"]
    docs = client.get("/api/artifacts").json()
    assert {art, res["bundle"]["artifact_id"]} <= {d["artifact_id"] for d in docs}
    assert client.get(f"/api/artifacts/{art}/download").content[:4] == b"%PDF"
