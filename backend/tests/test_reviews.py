from app.models.case import Case, CaseStatus
from tests.conftest import login_as, make_user
from tests.test_cases import new_case

GOOD = {"rating": 5, "title": "안내가 친절했어요", "body": "질문에 답하니 서면이 정리되어 나왔고, 진행 상황을 잘 알려 주셨습니다."}


def test_review_only_after_delivery_and_once(client, db):
    make_user(client, db, "고객")
    c = new_case(client)
    assert client.post(f"/api/v1/cases/{c['id']}/review", json=GOOD).status_code == 409  # 아직 전달 전
    case = db.get(Case, c["id"]); case.status = CaseStatus.DELIVERED; db.commit()
    assert client.get(f"/api/v1/cases/{c['id']}/review").json()["can_write"] is True
    r = client.post(f"/api/v1/cases/{c['id']}/review", json=GOOD)
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert client.post(f"/api/v1/cases/{c['id']}/review", json=GOOD).status_code == 409  # 사건당 하나
    assert client.get("/api/v1/reviews").json()["items"] == []  # 승인 전에는 공개 안 됨


def test_other_user_cannot_review(client, db):
    make_user(client, db, "고객")
    c = new_case(client)
    case = db.get(Case, c["id"]); case.status = CaseStatus.DELIVERED; db.commit()
    make_user(client, db, "남남")
    assert client.post(f"/api/v1/cases/{c['id']}/review", json=GOOD).status_code == 404


def test_admin_approves_and_public_masks_name(client, db):
    make_user(client, db, "홍길동")
    c = new_case(client)
    case = db.get(Case, c["id"]); case.status = CaseStatus.DELIVERED; db.commit()
    rid = client.post(f"/api/v1/cases/{c['id']}/review", json=GOOD).json()["id"]
    assert client.get("/api/v1/admin/reviews").status_code == 404  # 고객은 못 봄
    make_user(client, db, "관리자", admin=True)
    assert client.post(f"/api/v1/admin/reviews/{rid}", json={"status": "approved"}).status_code == 200
    items = client.get("/api/v1/reviews").json()["items"]
    assert len(items) == 1 and items[0]["name"] == "홍○○" and items[0]["service"]


def test_banned_words_block_approval(client, db):
    make_user(client, db, "고객")
    c = new_case(client)
    case = db.get(Case, c["id"]); case.status = CaseStatus.DELIVERED; db.commit()
    rid = client.post(f"/api/v1/cases/{c['id']}/review", json={**GOOD, "body": "최고의 서비스, 승소 보장해 주는 곳이에요. 정말 좋았습니다."}).json()["id"]
    make_user(client, db, "관리자", admin=True)
    row = client.get("/api/v1/admin/reviews").json()[0]
    assert "최고" in row["banned"] and "승소" in row["caution"]
    assert client.post(f"/api/v1/admin/reviews/{rid}", json={"status": "approved"}).status_code == 422
    assert client.post(f"/api/v1/admin/reviews/{rid}", json={"status": "hidden"}).status_code == 200
