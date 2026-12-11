"""REST API: uploads, approvals (human decision boundary), downloads (path safety)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.db import models as m
from backend.db.session import session_scope
from backend.services import scheduling
from backend.services.analytics import filter_students, resolve_exam

SAMPLE = Path(__file__).resolve().parents[1] / "sample_data" / "class10_physics_textbook_sample.pdf"


@pytest.fixture(scope="module")
def client():
    from backend.app.main import app

    with TestClient(app) as c:  # runs the lifespan: starts all MCP servers
        yield c


def test_upload_pdf_is_indexed_via_mcp_and_deduplicated(client):
    with SAMPLE.open("rb") as f:
        first = client.post("/api/uploads", files={"file": (SAMPLE.name, f, "application/pdf")}).json()
    assert first["status"] == "indexed" and first["ingest"]["tool"] == "ingest_document"
    with SAMPLE.open("rb") as f:
        second = client.post("/api/uploads", files={"file": ("copy.pdf", f, "application/pdf")}).json()
    assert second["duplicate"] is True and second["document_id"] == first["document_id"]


def test_invalid_upload_is_rejected(client):
    r = client.post("/api/uploads", files={"file": ("evil.pdf", b"<script>alert(1)</script>", "application/pdf")})
    assert r.status_code == 400 and "valid PDF" in r.json()["detail"]
    r = client.post("/api/uploads", files={"file": ("run.sh", b"rm -rf /", "text/plain")})
    assert r.status_code == 400


def test_approval_endpoints_enforce_order_and_idempotency(client):
    monday, _ = scheduling.next_week()
    with session_scope() as s:
        ids = [r["student_id"] for r in filter_students(s, resolve_exam(s, None, "Physics"), max_pct=30)["students"]][:3]
        res = scheduling.propose_session(s, "t-api", ids, "Physics", monday, scheduling._t("15:00"))
        sess, notif = (a["approval_id"] for a in res["approvals"])
    r = client.post(f"/api/approvals/{notif}/approve")
    assert r.status_code == 409 and "Approve the class first" in r.json()["detail"]
    r = client.post(f"/api/approvals/{sess}/approve").json()
    assert r["status"] == "executed" and r["execution"]["tool"] == "execute_approved_action"
    assert client.post(f"/api/approvals/{sess}/approve").status_code == 409  # duplicate click
    r = client.post(f"/api/approvals/{notif}/approve").json()
    assert r["status"] == "executed" and r["result"]["queued_local"] >= 1
    with session_scope() as s:
        rows = s.query(m.NotificationOutbox).filter_by(approval_id=notif).all()
        assert rows and all(o.status == "queued_local" for o in rows)  # stored locally, never sent


def test_reject_cascades_to_notifications(client):
    monday, _ = scheduling.next_week()
    with session_scope() as s:
        ids = [r["student_id"] for r in filter_students(s, resolve_exam(s, None, "Physics"), max_pct=25)["students"]][:2]
        res = scheduling.propose_session(s, "t-api-rej", ids, "Physics", monday + __import__("datetime").timedelta(days=1),
                                         scheduling._t("16:00"))
        sess, notif = (a["approval_id"] for a in res["approvals"])
    r = client.post(f"/api/approvals/{sess}/reject").json()
    assert r["status"] == "rejected" and r["cascaded_cancellations"] == [notif]


def test_download_only_serves_export_files(client, tmp_path):
    outside = tmp_path / "secret.txt"
    outside.write_text("not for download")
    with session_scope() as s:
        s.add(m.Artifact(id="ART-EVIL01", kind="x", title="x", path=str(outside), mime_type="text/plain"))
    assert client.get("/api/artifacts/ART-EVIL01/download").status_code == 404
    assert client.get("/api/artifacts/ART-NOPE00/download").status_code == 404
    from backend.services import learning

    with session_scope() as s:
        good = learning.create_worksheets(s, ["S0005"], None, "Physics", conversation_id="t-dl")["worksheets"][0]
    r = client.get(good["download_url"])
    assert r.status_code == 200 and r.content[:4] == b"%PDF"


def test_status_reports_all_servers_and_visibility(client):
    st = client.get("/api/system/status").json()
    servers = {s["name"]: s for s in st["mcp"]["servers"]}
    assert len(servers) == 6 and all(s["status"] == "connected" for s in servers.values())
    vis = {t["name"]: t["visibility"] for t in servers["coordination"]["tools"]}
    assert vis["execute_approved_action"] == "host-only"
    assert {a["name"] for a in st["agents"]} == {"analytics", "assessment", "evaluation", "learning", "coordinator"}
