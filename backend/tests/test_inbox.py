import io
from datetime import timedelta

from app.core.timeutil import now
from app.models.case import Case
from tests.conftest import login_as, make_user
from tests.test_cases import new_case, pay


def inbox(client):
    r = client.get("/api/v1/admin/inbox")
    assert r.status_code == 200, r.text
    return r.json()


def keys(data):
    return [i["key"] for i in data["todo"]]


def test_inbox_lists_work_by_urgency_and_feed(client, db):
    make_user(client, db, "의뢰인")
    c1 = new_case(client)
    assert pay(client, c1["id"]).status_code == 200
    up = client.post(f"/api/v1/cases/{c1['id']}/files", files={"file": ("차용증.pdf", io.BytesIO(b"%PDF-1.4 x"), "application/pdf")})
    assert up.status_code == 200, up.text

    lawyer = make_user(client, db, "변호사", lawyer=True)
    d = inbox(client)
    assert keys(d)[0] == "reviewing" and "new_evidence" in keys(d)
    rv = next(i for i in d["todo"] if i["key"] == "reviewing")
    assert rv["count"] == 1 and rv["cases"][0]["client"] == "의뢰인" and rv["tone"] == "normal"
    labels = [f["label"] for f in d["feed"]]
    assert "결제 완료" in labels and "자료 올림" in labels
    assert d["total"] >= 1

    # 결제 후 하루가 지나면 급함, 사건을 열면 새 자료는 빠진다
    db.get(Case, c1["id"]).paid_at = now() - timedelta(hours=30)
    db.commit()
    assert client.get(f"/api/v1/admin/cases/{c1['id']}").status_code == 200
    d = inbox(client)
    assert next(i for i in d["todo"] if i["key"] == "reviewing")["tone"] == "urgent"
    assert "new_evidence" not in keys(d)

    # 수임 확정 → 서면 준비로 옮겨 가고, 납기가 지나면 맨 위
    assert client.post(f"/api/v1/admin/cases/{c1['id']}/accept", json={"lawyer_id": lawyer.id, "conflict_checked": True}).status_code == 200
    d = inbox(client)
    assert "reviewing" not in keys(d) and "in_progress" in keys(d)
    note = next(i for i in d["todo"] if i["key"] == "in_progress")["cases"][0]["note"]
    assert "고객 서명 대기" in note
    db.get(Case, c1["id"]).due_at = now() - timedelta(hours=1)
    db.commit()
    assert keys(inbox(client))[0] == "overdue"


def test_inbox_hidden_from_customers(client, db):
    make_user(client, db, "고객")
    assert client.get("/api/v1/admin/inbox").status_code == 404
