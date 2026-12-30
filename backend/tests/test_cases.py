import io

from app.models.case import Case
from tests.conftest import login_as, make_user

INTAKE = {
    "intake_consents": {k: True for k in ("terms", "privacy", "sensitive", "retainer", "genai")}, "service_slug": "payment-order", "track": "atty", "client_name": "의뢰인", "phone": "010-2222-3333",
    "opponent_name": "상대회사", "claim_amount": 5_000_000, "facts": "3월에 빌려줌",
}


def new_case(client, **over):
    r = client.post("/api/v1/cases", json={**INTAKE, **over})
    assert r.status_code == 200, r.text
    return r.json()


CONSENT = {"agree_engagement": True, "agree_withdrawal": True, "agree_costs": True}


def pay(client, case_id, amount=None):
    start = client.post(f"/api/v1/cases/{case_id}/payment", json=CONSENT).json()
    assert start["simulated"] is True
    return client.post("/api/v1/payments/confirm", json={"order_id": start["order_id"], "payment_key": "x", "amount": amount or start["amount"]})


def test_quote_is_public(client):
    r = client.get("/api/v1/catalog/quote", params={"service": "payment-order", "track": "atty", "claim_amount": 5_000_000})
    assert r.status_code == 200 and r.json()["total"] == 399_880
    assert r.json()["service_name"] == "지급명령 신청 · 변호사에게 맡기기"


def test_self_track_has_no_costs(client):
    # 직접 제출은 의뢰인이 법원에 인지대·송달료를 직접 낸다 — 수임료와 부가세만 받는다
    r = client.get("/api/v1/catalog/quote", params={"service": "payment-order", "track": "self", "claim_amount": 5_000_000})
    assert r.json()["costs"] == [] and r.json()["total"] == 110_000


def test_track_is_required_for_priced_products(client, db):
    assert client.get("/api/v1/catalog/quote", params={"service": "payment-order"}).status_code == 422
    make_user(client, db, "고객")
    assert client.post("/api/v1/cases", json={**INTAKE, "track": None}).status_code == 422
    assert client.post("/api/v1/cases", json={**INTAKE, "track": "proxy"}).status_code == 422


def test_case_requires_onboarding(client, db):
    make_user(client, db, "미가입자", onboard=False)
    assert client.post("/api/v1/cases", json=INTAKE).status_code == 403


def test_create_case_uses_server_price_and_reuses_pending(client, db):
    make_user(client, db, "고객")
    a = new_case(client)
    assert a["status"] == "pending_payment" and a["total"] == 399_880 and a["track"] == "atty"
    b = new_case(client, facts="수정한 내용", track="self")
    assert a["id"] == b["id"]  # 같은 상품의 결제 대기 사건은 덮어쓴다(방식을 바꿔도)
    assert b["intake"]["facts"] == "수정한 내용"
    assert b["track"] == "self" and b["total"] == 110_000 and b["service_name"] == "지급명령 신청 · 서면만 받기"


def test_claim_amount_required_for_money_products(client, db):
    make_user(client, db, "고객")
    assert client.post("/api/v1/cases", json={**INTAKE, "claim_amount": None}).status_code == 422


def test_payment_rejects_tampered_amount(client, db):
    make_user(client, db, "고객")
    c = new_case(client)
    r = pay(client, c["id"], amount=1_000)
    assert r.status_code == 400
    assert client.get(f"/api/v1/cases/{c['id']}").json()["status"] == "pending_payment"


def test_simulated_payment_moves_to_review(client, db):
    make_user(client, db, "고객")
    c = new_case(client)
    r = pay(client, c["id"])
    assert r.status_code == 200 and r.json()["status"] == "reviewing"


def test_cannot_see_others_case(client, db):
    make_user(client, db, "고객A")
    c = new_case(client)
    make_user(client, db, "고객B")
    assert client.get(f"/api/v1/cases/{c['id']}").status_code == 404
    assert client.post(f"/api/v1/cases/{c['id']}/payment", json=CONSENT).status_code == 404


def test_cancel_only_before_payment(client, db):
    make_user(client, db, "고객")
    c = new_case(client)
    pay(client, c["id"])
    assert client.post(f"/api/v1/cases/{c['id']}/cancel").status_code == 400


def test_evidence_upload_and_type_check(client, db):
    make_user(client, db, "고객")
    c = new_case(client)
    ok = client.post(f"/api/v1/cases/{c['id']}/files", files={"file": ("차용증.pdf", io.BytesIO(b"%PDF-1"), "application/pdf")})
    assert ok.status_code == 200
    bad = client.post(f"/api/v1/cases/{c['id']}/files", files={"file": ("virus.exe", io.BytesIO(b"MZ"), "application/octet-stream")})
    assert bad.status_code == 400
    fid = ok.json()["id"]
    assert client.get(f"/api/v1/files/{fid}").content == b"%PDF-1"


def full_flow_until_review(client, db):
    """고객 접수·결제 → 변호사 수임 확정 → 서면 업로드 → 검수 요청."""
    make_user(client, db, "고객")
    c = new_case(client)
    pay(client, c["id"])
    lawyer = make_user(client, db, "변호사", lawyer=True)
    r = client.post(f"/api/v1/admin/cases/{c['id']}/accept", json={"lawyer_id": lawyer.id, "conflict_checked": True})
    assert r.status_code == 200, r.text
    up = client.post(f"/api/v1/admin/cases/{c['id']}/files", data={"kind": "document"}, files={"file": ("지급명령신청서.pdf", io.BytesIO(b"DRAFT"), "application/pdf")})
    assert up.status_code == 200, up.text
    assert client.post(f"/api/v1/admin/cases/{c['id']}/submit-review").status_code == 200
    sign_retainer(client, c["id"])  # 변호사 명의 사건은 의뢰인 서명이 있어야 검수를 마칠 수 있다
    login_as(client, "변호사")
    return c, lawyer, up.json()["id"]


def sign_retainer(client, case_id, customer="고객"):
    login_as(client, customer)
    doc = client.get(f"/api/v1/cases/{case_id}/retainer").json()
    r = client.post(f"/api/v1/cases/{case_id}/retainer", json={"name": INTAKE["client_name"], "agree": True, "agree_privacy": True, "address": "서울시 가상구 예시로 1", "birth": "1990-01-01", "sha256": doc["sha256"]})
    assert r.status_code == 200, r.text
    return r.json()


def test_customer_cannot_download_document_before_delivery(client, db):
    c, lawyer, doc_id = full_flow_until_review(client, db)
    login_as(client, "고객")
    assert client.get(f"/api/v1/files/{doc_id}").status_code == 404
    assert all(f["kind"] == "evidence" for f in client.get(f"/api/v1/cases/{c['id']}").json()["files"])


def test_approve_requires_full_checklist_and_lawyer(client, db):
    c, lawyer, doc_id = full_flow_until_review(client, db)
    detail = client.get(f"/api/v1/admin/cases/{c['id']}").json()
    assert client.post(f"/api/v1/admin/cases/{c['id']}/approve", json={"checklist": detail["checklist"][:1]}).status_code == 400
    # 변호사가 아닌 관리자는 검수 완료 불가
    make_user(client, db, "관리자", admin=True)
    assert client.post(f"/api/v1/admin/cases/{c['id']}/approve", json={"checklist": detail["checklist"]}).status_code == 403
    login_as(client, "변호사")
    assert client.post(f"/api/v1/admin/cases/{c['id']}/approve", json={"checklist": detail["checklist"]}).status_code == 200


def test_document_frozen_after_review_and_delivered_to_customer(client, db):
    c, lawyer, doc_id = full_flow_until_review(client, db)
    checklist = client.get(f"/api/v1/admin/cases/{c['id']}").json()["checklist"]
    client.post(f"/api/v1/admin/cases/{c['id']}/approve", json={"checklist": checklist})
    # 검수 승인 후에는 서면을 바꿔치기할 수 없다
    swap = client.post(f"/api/v1/admin/cases/{c['id']}/files", data={"kind": "document"}, files={"file": ("x.pdf", io.BytesIO(b"SWAP"), "application/pdf")})
    assert swap.status_code == 409
    # 검수 완료 뒤 발송 전 — 의뢰인이 검수 승인된 서면만 미리 확인할 수 있다
    login_as(client, "고객")
    body = client.get(f"/api/v1/cases/{c['id']}").json()
    assert body["status"] == "approved" and [f["id"] for f in body["files"] if f["kind"] == "document"] == [doc_id]
    assert client.get(f"/api/v1/files/{doc_id}").content == b"DRAFT"
    login_as(client, "변호사")
    assert client.post(f"/api/v1/admin/cases/{c['id']}/deliver", json={"note": "전자소송 접수번호 2026차전1234"}).status_code == 200
    login_as(client, "고객")
    body = client.get(f"/api/v1/cases/{c['id']}").json()
    assert body["status"] == "delivered" and any(f["id"] == doc_id for f in body["files"])
    assert client.get(f"/api/v1/files/{doc_id}").content == b"DRAFT"


def test_reject_refunds_payment(client, db):
    make_user(client, db, "고객")
    c = new_case(client)
    pay(client, c["id"])
    make_user(client, db, "변호사", lawyer=True)
    r = client.post(f"/api/v1/admin/cases/{c['id']}/reject", json={"reason": "표준 범위를 넘는 고액 사건"})
    assert r.status_code == 200
    case = db.get(Case, c["id"])
    db.refresh(case)
    assert case.status == "rejected" and all(p.status == "canceled" for p in case.payments if p.approved_at)


def test_conflict_candidates(client, db):
    make_user(client, db, "고객")
    first = new_case(client)
    pay(client, first["id"])
    make_user(client, db, "다른고객")
    second = new_case(client, service_slug="certified-letter", opponent_name="상대회사")
    pay(client, second["id"])
    make_user(client, db, "변호사", lawyer=True)
    kinds = [x["kind"] for x in client.get(f"/api/v1/admin/cases/{second['id']}").json()["conflicts"]]
    assert "같은 상대방의 다른 사건" in kinds


def test_case_requires_intake_consents(client, db):
    make_user(client, db, "고객")
    assert client.post("/api/v1/cases", json={**INTAKE, "intake_consents": {}}).status_code == 422
    assert client.post("/api/v1/cases", json={**INTAKE, "intake_consents": {**INTAKE["intake_consents"], "genai": False}}).status_code == 422


def test_long_intake_labels_are_accepted(client, db):
    # 답변 키는 질문 라벨 전체다. 고소장 확인 문항(78자)이 50자 한도에 걸려 접수가 막혔던 일이 있다.
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parents[2] / "src" / "data" / "intake"
    labels = [m.group(1) for f in root.glob("*.ts") for m in re.finditer(r"label:\s*'((?:[^'\\]|\\.)*)'", f.read_text(encoding="utf-8"))]
    assert labels and max(map(len, labels)) <= 200
    make_user(client, db, "고객")
    longest = sorted(labels, key=len, reverse=True)[:40]
    r = client.post("/api/v1/cases", json={**INTAKE, "answers": {k: "확인했어요" for k in longest}})
    assert r.status_code == 200, r.text


def test_intake_consent_items_depend_on_product_and_track(client, db):
    """법무법인 동의서 최종안: 민감정보는 형사·가사만 필수(그 밖은 선택), 수임약정 동의는 「변호사에게 맡기기」만."""
    items = lambda **p: {i["key"]: i["required"] for i in client.get("/api/v1/consents/intake", params=p).json()["items"]}
    assert items(service="payment-order", track="self") == {"terms": True, "privacy": True, "sensitive": False, "genai": True}
    assert items(service="payment-order", track="atty")["retainer"] is True
    assert items(service="complaint", track="self")["sensitive"] is True

    make_user(client, db, "고객")
    base = {"terms": True, "privacy": True, "genai": True}
    # 민사 서면만 받기: 민감정보 선택이라 빼도 접수된다 — 동의하지 않았다는 사실도 남는다
    c = new_case(client, track="self", intake_consents=base)
    rec = db.get(Case, c["id"]).intake["consents"]
    assert rec["items"]["sensitive"] == {"text": "민감정보 처리에 동의합니다.", "required": False, "agreed": False}
    assert rec["version"] and rec["agreed_at"] and "ip" in rec and "retainer" not in rec["items"]
    # 형사 고소장은 민감정보 동의가 없으면 접수되지 않는다
    r = client.post("/api/v1/cases", json={**INTAKE, "service_slug": "complaint", "track": "self", "claim_amount": None, "intake_consents": base})
    assert r.status_code == 422


def test_payment_notice_differs_by_track_and_is_recorded(client, db):
    self_notice = client.get("/api/v1/consents/payment", params={"service": "payment-order", "track": "self"}).json()["notice"]
    atty_notice = client.get("/api/v1/consents/payment", params={"service": "payment-order", "track": "atty"}).json()["notice"]
    assert len(self_notice) == 4 and self_notice[2].startswith("수임이 확정되면") and atty_notice[2].startswith("수임이 확정된 뒤 전자 수임약정에 서명하시면")
    make_user(client, db, "고객")
    c = new_case(client)
    pay(client, c["id"])
    assert db.get(Case, c["id"]).consents["notice"] == atty_notice


def test_backend_product_area_matches_frontend():
    """민감정보 필수 여부가 상품 분야로 정해지므로 서버와 화면의 분야가 같아야 한다."""
    import pathlib
    import re

    from app.core.catalog import PRODUCTS
    src = (pathlib.Path(__file__).resolve().parents[2] / "src/data/services.ts").read_text(encoding="utf-8")
    front = dict(re.findall(r"slug: '([a-z-]+)',\s*\n\s*area: '([a-z]+)'", src))
    for slug, p in PRODUCTS.items():
        assert front.get(slug) == p.area, slug
