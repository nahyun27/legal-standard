"""변호사 최종본에서 배우기: 최종본 → 예시 검토 대기, AI 초안과 비교(품질), 고친 점 → 작성 규칙."""
import io

import pytest

from app.core.config import settings
from app.drafting import deidentify, learn, prompt
from app.drafting.service import active_rules, pick_exemplars
from app.drafting.templates import template_for
from app.models.case import Case
from app.models.draft import DocumentDraft, DraftExemplar, DraftStyleRule
from tests.conftest import login_as, make_user
from tests.test_cases import new_case, pay, sign_retainer

FINAL = ("지급명령 신청서\n채권자 의뢰인\n채무자 상대회사\n신청취지\n채무자는 채권자에게 금 5,000,000원 및 이에 대한 지연손해금을 지급하라.\n"
         "신청이유\n채권자는 채무자에게 돈을 빌려주었으나 변제기가 지나도록 갚지 않았습니다. 연락처 010-9999-8888\n")
AI = ("지급명령 신청서\n신청취지\n채무자는 채권자에게 5,000,000원을 지급하라.\n"
      "신청이유\n채권자는 채무자에게 돈을 빌려주었으나 변제기가 지나도록 갚지 않았습니다.\n")


@pytest.fixture()
def ai_on(monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "fake")
    monkeypatch.setattr(deidentify, "ai_pass", lambda chunk, known: (chunk, []))
    monkeypatch.setattr(learn.llm, "generate", lambda system, messages, max_tokens=None: (
        "- 신청취지에는 '및 이에 대한 지연손해금' 문구를 넣는다. 의뢰인\n- (없음)\n설명 줄은 버린다", {}))


def approve_with_final(client, db, final_name="지급명령신청서.txt", final=FINAL, ai=AI):
    make_user(client, db, "고객")
    c = new_case(client)
    pay(client, c["id"])
    lawyer = make_user(client, db, "변호사", lawyer=True)
    assert client.post(f"/api/v1/admin/cases/{c['id']}/accept", json={"lawyer_id": lawyer.id, "conflict_checked": True}).status_code == 200
    db.query(DocumentDraft).filter_by(case_id=c["id"]).delete()  # 결제 때 자동으로 만든 초안은 빼고 시험할 초안만 둔다
    db.commit()
    if ai:
        db.add(DocumentDraft(case_id=c["id"], version=1, content=ai, source="ai", status="ready", exemplar_ids=[], flagged_citations=[]))
        db.commit()
    up = client.post(f"/api/v1/admin/cases/{c['id']}/files", data={"kind": "document"},
                     files={"file": (final_name, io.BytesIO(final.encode()), "text/plain")})
    assert up.status_code == 200, up.text
    assert client.post(f"/api/v1/admin/cases/{c['id']}/submit-review").status_code == 200
    sign_retainer(client, c["id"])
    login_as(client, "변호사")
    checklist = client.get(f"/api/v1/admin/cases/{c['id']}").json()["checklist"]
    r = client.post(f"/api/v1/admin/cases/{c['id']}/approve", json={"checklist": checklist})  # 백그라운드까지 끝난다
    assert r.status_code == 200, r.text
    db.expire_all()
    return db.get(Case, c["id"])


def test_final_goes_to_pending_exemplars_and_is_measured(client, db, ai_on):
    case = approve_with_final(client, db)
    m = case.draft_metrics
    assert m["ai_version"] == 1 and 0 < m["kept"] < 1 and m["exemplar"] is True
    # 고친 점: "- " 줄만, (없음)·설명 줄은 버리고, 의뢰인 이름은 가린다
    assert m["notes"] == ["신청취지에는 '및 이에 대한 지연손해금' 문구를 넣는다. [갑]"]
    ex = db.query(DraftExemplar).filter(DraftExemplar.case_id == case.id).one()
    assert ex.source == "final" and ex.deidentified_checked_by is None and ex.service_slug == "payment-order"
    assert "의뢰인" not in ex.content and "상대회사" not in ex.content and "010-9999-8888" not in ex.content
    assert ex.deid_report.get("ai_used") is True  # 이어서 AI 개인정보 확인까지 돌았다
    # 승인 전에는 초안에 쓰이지 않는다
    assert pick_exemplars(db, "payment-order") == []
    items = client.get("/api/v1/admin/exemplars?pending=true").json()["items"]
    assert [i["source"] for i in items] == ["final"]


def test_unreadable_final_records_error_without_breaking_approval(client, db, ai_on):
    case = approve_with_final(client, db, final_name="지급명령신청서.hwp", final="xx")
    assert "HWPX" in case.draft_metrics["error"]
    assert db.query(DraftExemplar).count() == 0


def test_no_ai_draft_still_adds_exemplar(client, db, monkeypatch):
    case = approve_with_final(client, db, ai=None)  # AI 꺼짐
    assert "kept" not in case.draft_metrics and case.draft_metrics["exemplar"] is True
    ex = db.query(DraftExemplar).one()
    assert "ai_state" not in (ex.deid_report or {})


def test_kept_ratio():
    assert learn.kept_ratio("가 나 다", "가 나 다") == 1.0
    assert learn.kept_ratio("가 나 다", "라 마 바") == 0.0
    assert learn.kept_ratio("", "가") == 0.0


def test_style_rules_suggest_approve_and_used_in_prompt(client, db, ai_on, monkeypatch):
    case = approve_with_final(client, db)
    from app.api import style_rules as sr
    monkeypatch.setattr(sr.llm, "generate", lambda system, messages, max_tokens=None: (
        "- 신청취지에 지연손해금 문구를 넣는다.\n- 연락처 010-1234-5678 은 쓰지 않는다.\n- (없음)", {}))
    r = client.post("/api/v1/admin/style-rules/suggest", json={"service_slug": "payment-order"})
    assert r.status_code == 200, r.text
    added = r.json()["added"]
    assert [a["status"] for a in added] == ["pending", "pending"] and "010-1234-5678" not in added[1]["text"]
    # 제안만으로는 쓰이지 않는다
    assert active_rules(db, "payment-order") == []
    assert client.patch(f"/api/v1/admin/style-rules/{added[0]['id']}", json={"status": "active"}).status_code == 200
    h = client.post("/api/v1/admin/style-rules", json={"service_slug": "payment-order", "text": "맺음말은 '위와 같이 신청합니다.'로 쓴다."})
    assert h.status_code == 200 and h.json()["status"] == "active" and h.json()["source"] == "human"
    rules = active_rules(db, "payment-order")
    assert rules == ["신청취지에 지연손해금 문구를 넣는다.", "맺음말은 '위와 같이 신청합니다.'로 쓴다."]
    system, msgs = prompt.build(case, template_for("payment-order"), [], None, None, rules)
    assert "[작성 규칙]\n- 신청취지에 지연손해금" in msgs[0]["text"] and "[작성 규칙]" in system
    # 다시 제안받아도 같은 규칙은 겹쳐 넣지 않는다
    again = client.post("/api/v1/admin/style-rules/suggest", json={"service_slug": "payment-order"}).json()["added"]
    assert all(a["text"] != "신청취지에 지연손해금 문구를 넣는다." for a in again)
    # 품질 표·사건 목록
    body = client.get("/api/v1/admin/style-rules?service_slug=payment-order").json()
    q = next(x for x in body["quality"] if x["service_slug"] == "payment-order")
    assert q["approved"] == 1 and q["with_ai"] == 1 and 0 < q["kept"] < 1 and q["recent_n"] == 1
    assert body["cases"][0]["id"] == case.id and body["cases"][0]["notes"]
    assert client.delete(f"/api/v1/admin/style-rules/{h.json()['id']}").status_code == 200


def test_suggest_without_notes_explains(client, db):
    make_user(client, db, "변호사", lawyer=True)
    r = client.post("/api/v1/admin/style-rules/suggest", json={"service_slug": "payment-order"})
    assert r.status_code == 400 and "고친 점" in r.json()["detail"]


def test_style_rules_hidden_from_customers(client, db):
    make_user(client, db, "고객")
    assert client.get("/api/v1/admin/style-rules").status_code == 404


def test_final_exemplar_preferred_and_tagged(db, checker):
    body = "채권자 [갑]은 채무자 [을]에게 대여금을 빌려주었으나 갚지 않았습니다. " * 4
    up = DraftExemplar(service_slug="payment-order", title="올린 것", content=body, deidentified_checked_by=checker)
    fin = DraftExemplar(service_slug="payment-order", title="최종본", content=body, deidentified_checked_by=checker, source="final")
    later = DraftExemplar(service_slug="payment-order", title="나중에 올림", content=body, deidentified_checked_by=checker)
    db.add_all([up, fin, later]); db.commit()
    intake = {"facts": "대여금을 빌려주었는데 갚지 않습니다."}
    assert [e.title for e in pick_exemplars(db, "payment-order", intake)][0] == "최종본"
    assert [e.title for e in pick_exemplars(db, "payment-order")][0] == "최종본"
    c = Case(user_id=1, service_slug="payment-order", service_name="지급명령 신청", intake=intake)
    _, msgs = prompt.build(c, template_for("payment-order"), [fin, up], None, None)
    text = msgs[0]["text"]
    assert "[예시 서면 1 · 최종본: 최종본]" in text and text.index("[예시 서면 1") < text.index("[사건 정보]")
    assert db.query(DraftStyleRule).count() == 0
