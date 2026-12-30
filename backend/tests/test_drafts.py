import pytest

from app.core.config import settings
from app.drafting import citations, prompt
from app.drafting.templates import template_for
from app.models.audit import AuditLog
from app.models.case import Case, CaseStatus
from app.models.draft import DocumentDraft, DraftExemplar
from tests.conftest import make_user

INTAKE = {"intake_consents": {k: True for k in ("terms", "privacy", "sensitive", "retainer", "genai")}, "client_name": "홍길동", "phone": "010-1234-5678", "facts": "2026년 3월에 500만 원을 빌려주었습니다.",
          "answers": {"받을 돈의 원인": "대여금", "갚기로 한 날": "2026-06-30"}}


@pytest.fixture()
def fake_llm(monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "fake")


def make_case(db, user, status=CaseStatus.IN_PROGRESS):
    c = Case(user_id=user.id, service_slug="payment-order", service_name="지급명령 신청", status=status, intake=INTAKE,
             opponent_name="김철수", claim_amount=5_000_000)
    db.add(c)
    db.commit()
    return c


def drafts(client, case_id):
    r = client.get(f"/api/v1/admin/cases/{case_id}/drafts")
    assert r.status_code == 200, r.text
    return r.json()


def test_generate_regenerate_and_manual_edit(client, db, fake_llm):
    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    make_user(client, db, "변호사", lawyer=True)

    r = client.post(f"/api/v1/admin/cases/{c.id}/drafts/generate", json={})
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 1 and r.json()["status"] == "generating"
    v1 = drafts(client, c.id)["items"][0]
    assert v1["status"] == "ready" and v1["source"] == "ai" and v1["model"] == "fake"
    assert "청구취지" in v1["content"]  # 템플릿 섹션이 입력에 들어갔다

    r = client.post(f"/api/v1/admin/cases/{c.id}/drafts/generate", json={"extra_prompt": "청구원인을 더 짧게", "base_version": 1})
    assert r.status_code == 200, r.text
    v2 = drafts(client, c.id)["items"][0]
    assert v2["version"] == 2 and v2["extra_prompt"] == "청구원인을 더 짧게" and v2["base_version"] == 1 and v2["status"] == "ready"

    r = client.post(f"/api/v1/admin/cases/{c.id}/drafts", json={"content": "직접 고친 본문. 대법원 2019다12345 참조.", "base_version": 2})
    assert r.status_code == 200, r.text
    v3 = r.json()
    assert v3["version"] == 3 and v3["source"] == "human" and v3["base_version"] == 2
    assert v3["flagged_citations"] == [{"kind": "case", "ref": "2019다12345"}]

    items = drafts(client, c.id)["items"]
    assert [d["version"] for d in items] == [3, 2, 1]
    # 감사 기록에는 본문·추가 프롬프트 내용이 남지 않는다
    logs = db.query(AuditLog).filter(AuditLog.action.in_(["draft.generate", "draft.save"])).all()
    assert len(logs) == 3
    assert all("청구원인을 더 짧게" not in str(a.detail) and "직접 고친" not in str(a.detail) for a in logs)


def test_disabled_provider_returns_clear_error(client, db, monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "")
    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    make_user(client, db, "변호사", lawyer=True)
    r = client.post(f"/api/v1/admin/cases/{c.id}/drafts/generate", json={})
    assert r.status_code == 503 and "설정되지 않았습니다" in r.json()["detail"]
    assert client.get("/api/v1/admin/drafting/status").json()["enabled"] is False
    # 직접 작성은 AI 설정과 무관하게 된다
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts", json={"content": "본문"}).status_code == 200


def test_bedrock_without_model_id_is_disabled(monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "bedrock")
    monkeypatch.setattr(settings, "BEDROCK_MODEL_ID", "")
    assert settings.drafting_enabled is False


def test_customer_cannot_see_drafts(client, db, fake_llm):
    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    assert client.get(f"/api/v1/admin/cases/{c.id}/drafts").status_code == 404
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts/generate", json={}).status_code == 404
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts", json={"content": "x"}).status_code == 404


def test_not_draftable_before_payment(client, db, fake_llm):
    customer = make_user(client, db, "고객")
    c = make_case(db, customer, status=CaseStatus.PENDING_PAYMENT)
    make_user(client, db, "변호사", lawyer=True)
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts/generate", json={}).status_code == 409


def test_bad_base_version_and_concurrent_generation(client, db, fake_llm):
    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    make_user(client, db, "변호사", lawyer=True)
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts/generate", json={"base_version": 7}).status_code == 400
    db.add(DocumentDraft(case_id=c.id, version=1, content="", source="ai", status="generating", exemplar_ids=[], flagged_citations=[]))
    db.commit()
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts/generate", json={}).status_code == 409


def test_citation_flagging():
    text = "민법 제750조에 따라 청구합니다. 대법원 2010도1234 판결, 형법 제347조 제1항 참조."
    flagged = citations.flag(text, ["민법 제750조", "2010도1234"])
    assert flagged == [{"kind": "statute", "ref": "형법 제347조"}]
    assert {f["ref"] for f in citations.flag(text, [])} == {"민법 제750조", "2010도1234", "형법 제347조"}


def test_prompt_excludes_phone_and_uses_only_checked_exemplars(db, checker):
    from app.drafting.service import pick_exemplars

    c = Case(user_id=1, service_slug="payment-order", service_name="지급명령 신청", intake=INTAKE, opponent_name="김철수")
    db.add_all([
        DraftExemplar(service_slug="payment-order", title="확인 전 예시", content="미확인"),
        DraftExemplar(service_slug="payment-order", title="확인된 예시", content="좋은 예시 본문", deidentified_checked_by=checker),
    ])
    db.commit()
    picked = pick_exemplars(db, "payment-order")
    assert [e.title for e in picked] == ["확인된 예시"]
    system, messages = prompt.build(c, template_for(c.service_slug), picked, None, "더 간결하게")
    text = messages[0]["text"]
    assert "010-1234-5678" not in text and "홍길동" in text and "좋은 예시 본문" in text and "더 간결하게" in text
    assert "지어내지" in system


# ---- 초안에 예시 서면 정보가 섞여 들어왔는지(AI 호출 없음). 이름·주소·금액은 모두 가상 값 ----
LEAKY_EXEMPLAR = ("신 청 취 지\n채무자는 채권자에게 7,300,000원을 지급하라.\n"
                  "피고 박지훈은 2024. 2. 3. 서울 강남구 테헤란로 123에서 돈을 빌렸고, 최민서에게 이를 알렸다.")


def test_leak_check_flags_only_exemplar_specific_words():
    from app.drafting import leaks

    c = Case(user_id=1, service_slug="payment-order", service_name="지급명령 신청", intake=INTAKE, opponent_name="김철수", claim_amount=5_000_000)
    system, msgs = prompt.build(c, template_for(c.service_slug), [], None, None)
    draft = ("채무자 김철수는 채권자에게 5,000,000원을 지급하라.\n"
             "피고 박지훈은 2024. 2. 3. 테헤란로 123에서 7,300,000원을 빌렸다.")
    found = {f["text"]: f["kind"] for f in leaks.find(draft, [LEAKY_EXEMPLAR], system + msgs[0]["text"])}
    assert found.get("박지훈") == "이름"
    assert any("테헤란로 123" in t for t in found)
    assert found.get("7,300,000") == "숫자" and found.get("2024. 2. 3.") == "날짜"
    # 이번 사건 정보에 있는 이름·금액은 경고하지 않는다
    assert "김철수" not in found and "5,000,000" not in found
    assert leaks.find("깨끗한 초안", [LEAKY_EXEMPLAR], system) == []


def test_drafts_api_shows_leaks_and_they_clear_after_edit(client, db, fake_llm):
    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    make_user(client, db, "변호사", lawyer=True)
    ex = DraftExemplar(service_slug="payment-order", title="예시", content=LEAKY_EXEMPLAR, deidentified_checked_by=1)
    db.add(ex)
    db.commit()
    db.add(DocumentDraft(case_id=c.id, version=1, content="피고 박지훈은 돈을 빌렸다.", source="ai", status="ready",
                         exemplar_ids=[ex.id], flagged_citations=[]))
    db.commit()
    v1 = drafts(client, c.id)["items"][0]
    assert {"kind": "이름", "text": "박지훈"} in v1["leaks"]
    r = client.post(f"/api/v1/admin/cases/{c.id}/drafts", json={"content": "피고 김철수는 돈을 빌렸다.", "base_version": 1})
    assert r.status_code == 200, r.text
    items = drafts(client, c.id)["items"]
    assert items[0]["version"] == 2 and items[0]["leaks"] == []
    assert items[1]["leaks"]  # 이전 버전 경고는 그대로


def test_pick_exemplars_prefers_similar_case(db, checker):
    from app.drafting import retrieve
    from app.drafting.service import pick_exemplars

    loan = DraftExemplar(service_slug="payment-order", title="대여금", deidentified_checked_by=checker,
                         content="채권자 [갑]은 채무자 [을]에게 대여금을 빌려주었으나 변제기가 지나도록 대여금을 갚지 않았습니다. " * 4)
    goods = DraftExemplar(service_slug="payment-order", title="물품대금", deidentified_checked_by=checker,
                          content="채권자 [갑]은 채무자 [을]에게 물품을 공급하였으나 물품대금을 지급하지 않았습니다. " * 4)
    deposit = DraftExemplar(service_slug="payment-order", title="보증금", deidentified_checked_by=checker,
                            content="임대차 계약이 끝났는데도 임대인 [을]은 임차보증금을 돌려주지 않았습니다. " * 4)
    off = DraftExemplar(service_slug="payment-order", title="안 씀", deidentified_checked_by=checker, active=False,
                        content="대여금 대여금 대여금 빌려준 돈을 갚지 않았습니다. " * 4)
    other = DraftExemplar(service_slug="complaint", title="다른 상품", deidentified_checked_by=checker, content="대여금 빌려준 돈 " * 10)
    db.add_all([loan, goods, deposit, off, other]); db.commit()
    intake = {"answers": {"kind": "대여금(빌려준 돈)"}, "facts": "친구에게 돈을 빌려주었는데 약속한 날이 지나도 갚지 않습니다."}
    assert [e.title for e in pick_exemplars(db, "payment-order", intake)][0] == "대여금"
    assert [e.title for e in pick_exemplars(db, "payment-order", {"facts": "가게를 빼면서 임차보증금을 못 돌려받았습니다."})][0] == "보증금"
    # 사건 내용이 없으면 최신순, 안 쓰는 예시·다른 상품은 고르지 않는다
    assert [e.title for e in pick_exemplars(db, "payment-order")] == ["보증금", "물품대금", "대여금"]
    # 자리표시·숫자는 비교에서 뺀다
    assert not retrieve.terms("[갑] [주소] 2026 10000")


def test_payment_starts_first_ai_draft_automatically(client, db, fake_llm):
    from tests.test_cases import new_case, pay

    make_user(client, db, "고객")
    case = new_case(client)
    r = pay(client, case["id"])
    assert r.status_code == 200 and r.json()["status"] == "reviewing"
    rows = db.query(DocumentDraft).filter_by(case_id=case["id"]).all()
    assert len(rows) == 1 and rows[0].source == "ai" and rows[0].status == "ready" and rows[0].created_by is None
    log = db.query(AuditLog).filter_by(action="draft.generate", target_id=case["id"]).one()
    assert log.detail["auto"] is True

    make_user(client, db, "변호사", lawyer=True)
    item = drafts(client, case["id"])["items"][0]
    assert item["created_by_name"] == "자동 생성(결제 완료)"


def test_no_auto_draft_when_ai_off(client, db, monkeypatch):
    from tests.test_cases import new_case, pay

    monkeypatch.setattr(settings, "LLM_PROVIDER", "")
    make_user(client, db, "고객")
    case = new_case(client)
    assert pay(client, case["id"]).status_code == 200
    assert db.query(DocumentDraft).filter_by(case_id=case["id"]).count() == 0


def test_docx_download_and_adopt_as_document(client, db, fake_llm):
    import io
    import zipfile

    from app.drafting.deidentify import extract_text
    from app.models.case import CaseFile

    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    make_user(client, db, "변호사", lawyer=True)
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts", json={"content": "지급명령신청서\n\n청 구 취 지\n채무자는 채권자에게 5,000,000원을 지급하라.\n\n서울가상지방법원 귀중"}).status_code == 200

    r = client.get(f"/api/v1/admin/cases/{c.id}/drafts/1/docx")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert "filename*=UTF-8''" in r.headers["content-disposition"]
    xml = zipfile.ZipFile(io.BytesIO(r.content)).read("word/document.xml").decode()
    # 변호사 기본양식(지급명령신청서 변호사용) 모양 — 표제·큰 제목·법원 문단 스타일, 쪽 번호 바닥글
    assert '<w:pStyle w:val="TL7"/>' in xml and '<w:pStyle w:val="TL3"/>' in xml and '<w:pStyle w:val="TL6"/>' in xml and "5,000,000원" in xml
    assert "지 급 명 령 신 청 서" in xml and "word/footer1.xml" in zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert "채무자는 채권자에게 5,000,000원을 지급하라." in extract_text("a.docx", r.content)  # 최종본 학습이 다시 읽을 수 있다

    r = client.post(f"/api/v1/admin/cases/{c.id}/drafts/1/adopt", json={})
    assert r.status_code == 200, r.text
    f = db.get(CaseFile, r.json()["file_id"])
    assert f.kind == "document" and f.filename.endswith("_v1.docx")
    assert drafts(client, c.id)["adopted"] == {"1": f.id}
    # 확정한 서면으로 바로 검수 요청
    assert client.post(f"/api/v1/admin/cases/{c.id}/submit-review").status_code == 200
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts/1/adopt", json={}).status_code == 409  # 검수 단계에서는 못 바꾼다


def test_adopt_needs_ack_when_exemplar_words_leak(client, db, fake_llm, checker):
    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    db.add(DraftExemplar(service_slug="payment-order", title="예시", content="채무자 박가상은 77,777,777원을 갚지 않았다.", deidentified_checked_by=checker))
    db.commit()
    make_user(client, db, "변호사", lawyer=True)
    r = client.post(f"/api/v1/admin/cases/{c.id}/drafts/generate", json={})
    assert r.status_code == 200
    client.post(f"/api/v1/admin/cases/{c.id}/drafts", json={"content": "채무자는 77,777,777원을 지급하라."})
    v = drafts(client, c.id)["items"][0]
    assert v["leaks"], v
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts/{v['version']}/adopt", json={}).status_code == 409
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts/{v['version']}/adopt", json={"ack_leaks": True}).status_code == 200


def test_self_track_has_no_attorney_block(client, db):
    c = Case(user_id=None, service_slug="payment-order", service_name="지급명령 신청", track="self", intake={}, costs=[])
    _, msgs = prompt.build(c, template_for("payment-order"), [], None, None)
    assert "[대리인 정보]" not in msgs[0]["text"]


def _png(w=200, h=80) -> bytes:
    import struct
    import zlib

    raw = b"".join(b"\x00" + b"\xff\xff\xff\x00" * w for _ in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)  # noqa: E731
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


TOKEN_DRAFT = ("지급명령신청서\n\n채권자 홍길동 ([의뢰인 생년월일])\n채권자의 소송대리인 법무법인(유한) 에스제이파트너스\n담당변호사 [담당변호사]\n"
               "(이메일: [담당변호사 이메일])\n\n[작성일]\n\n채권자의 소송대리인 담당변호사 [담당변호사] [담당변호사 서명]")


def test_tokens_fill_without_regenerating_after_accept_and_sign(client, db, fake_llm):
    from app.drafting import fill

    customer = make_user(client, db, "고객")
    c = make_case(db, customer, CaseStatus.REVIEWING)
    lawyer = make_user(client, db, "가상변호", lawyer=True)
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts", json={"content": TOKEN_DRAFT}).status_code == 200
    text = drafts(client, c.id)["items"][0]["content"]
    assert "[담당변호사]" in text and fill.today() in text  # 아직 배정 전 — 표시가 그대로 보인다

    c.lawyer_id, lawyer.email = lawyer.id, "lawyer@example.com"
    c.retainer = {"birth": "900101", "address": "서울 가상구"}
    db.commit()
    body = drafts(client, c.id)
    text = body["items"][0]["content"]
    assert len(body["items"]) == 1  # 새 버전(AI 호출) 없이
    assert "담당변호사 가상변호" in text and "(1990. 1. 1.생)" in text and "(이메일: lawyer@example.com)" in text
    assert "[담당변호사 서명]" in text and body["lawyer_name"] == "가상변호" and body["signature_url"] is None
    assert db.get(DocumentDraft, body["items"][0]["id"]).content == TOKEN_DRAFT  # 저장된 본문은 표시 그대로


def test_birth_text_formats():
    from app.drafting.fill import birth_text

    assert birth_text("1990-01-01") == "1990. 1. 1.생"
    assert birth_text("010203") == "2001. 2. 3.생"
    assert birth_text("123-45-67890") == "사업자등록번호 123-45-67890"
    assert birth_text("모름") == "모름" and birth_text("") is None


def test_lawyer_signature_goes_into_docx(client, db, fake_llm):
    import io
    import zipfile

    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    lawyer = make_user(client, db, "가상변호", lawyer=True)
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts", json={"content": TOKEN_DRAFT}).status_code == 200
    c.lawyer_id = lawyer.id
    db.commit()

    # 서명 없음 → '(인)'
    xml = zipfile.ZipFile(io.BytesIO(client.get(f"/api/v1/admin/cases/{c.id}/drafts/1/docx").content)).read("word/document.xml").decode()
    assert "(인)" in xml and "[담당변호사 서명]" not in xml and "가상변호" in xml

    assert client.post("/api/v1/admin/me/signature", files={"file": ("s.jpg", b"not a png", "image/jpeg")}).status_code == 400
    r = client.post("/api/v1/admin/me/signature", files={"file": ("sign.png", _png(), "image/png")})
    assert r.status_code == 200, r.text
    assert client.get("/api/v1/admin/me").json()["has_signature"] is True
    body = drafts(client, c.id)
    assert body["signature_url"] == f"/api/v1/admin/lawyers/{lawyer.id}/signature"
    img = client.get(body["signature_url"])
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"

    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/v1/admin/cases/{c.id}/drafts/1/docx").content))
    xml = z.read("word/document.xml").decode()
    assert "word/media/sign.png" in z.namelist() and 'r:embed="rIdSign"' in xml and "(인)" not in xml
    assert 'cx="1260000" cy="504000"' in xml  # 200×80 → 높이 1.4cm, 비율 유지
    assert "rIdSign" in z.read("word/_rels/document.xml.rels").decode()

    # 서면 확정 파일에도 들어간다
    r = client.post(f"/api/v1/admin/cases/{c.id}/drafts/1/adopt", json={"ack_blanks": True})  # 이메일·생년월일이 아직 비어 있음
    assert r.status_code == 200, r.text

    assert client.delete("/api/v1/admin/me/signature").status_code == 200
    assert drafts(client, c.id)["signature_url"] is None


def test_non_lawyer_cannot_upload_signature(client, db):
    make_user(client, db, "직원", admin=True)
    assert client.post("/api/v1/admin/me/signature", files={"file": ("sign.png", _png(), "image/png")}).status_code == 403


def test_prompt_tells_ai_to_write_tokens():
    c = Case(user_id=None, service_slug="payment-order", service_name="지급명령 신청", track="atty", intake={}, costs=[])
    system, msgs = prompt.build(c, template_for("payment-order"), [], None, None)
    assert "[담당변호사 서명]" in system and "[담당변호사]" in msgs[0]["text"] and "[작성일]" in msgs[0]["text"]
    assert "[확인 필요]" not in template_for("payment-order").instructions.split("담당변호사")[1][:20]


def test_blanks_explained_on_screen_and_left_empty_in_word(client, db, fake_llm):
    """아직 값이 없는 표시·[확인 필요: …]는 화면에 '무엇이·왜' 설명으로, Word·서면 확정에는 빈칸으로."""
    import io
    import zipfile

    from app.drafting import fill

    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    make_user(client, db, "가상변호", lawyer=True)
    body = TOKEN_DRAFT + "\n\n[확인 필요: 관할법원 — 채무자 주소지 기준] 귀중\n[근거 법령 확인 필요]"
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts", json={"content": body}).status_code == 200
    item = drafts(client, c.id)["items"][0]
    labels = {b["label"]: b for b in item["blanks"]}
    assert labels["의뢰인 생년월일"]["auto"] is True and "수임약정" in labels["의뢰인 생년월일"]["why"]
    assert labels["담당변호사"]["auto"] is True and "수임을 확정" in labels["담당변호사"]["why"]
    assert labels["관할법원 — 채무자 주소지 기준"]["auto"] is False
    assert "근거 법령 확인 필요" in labels
    assert "작성일" not in labels  # 작성일은 늘 채워진다
    assert "[확인 필요: 관할법원 — 채무자 주소지 기준]" in item["content"]  # 화면은 표시 자리를 알아야 빈칸을 그린다

    xml = zipfile.ZipFile(io.BytesIO(client.get(f"/api/v1/admin/cases/{c.id}/drafts/1/docx").content)).read("word/document.xml").decode()
    assert "확인 필요" not in xml and "[의뢰인 생년월일]" not in xml and "[담당변호사]" not in xml
    assert fill.BLANK in xml

    r = client.post(f"/api/v1/admin/cases/{c.id}/drafts/1/adopt", json={})
    assert r.status_code == 409 and "비어 있는 곳" in r.json()["detail"]
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts/1/adopt", json={"ack_blanks": True}).status_code == 200


def test_leak_check_reads_korean_won_units():
    """문진에 '2,000만 원'으로 적은 금액을 초안이 '20,000,000원'으로 써도 예시 서면 낱말로 잡지 않는다."""
    from app.drafting import leaks

    known = "2026. 1. 15. 2,000만 원 계좌이체, 2026. 1. 20. 1,000만 원, 7월에 500만 원만 갚음. 보증금 1억 5천만원"
    draft = "20,000,000원, 10,000,000원, 5,000,000원, 150,000,000원, 7,000,000원"
    exemplar = "대여 20,000,000원, 10,000,000원, 5,000,000원, 150,000,000원, 7,000,000원"
    assert leaks.find(draft, [exemplar], known) == [{"kind": "숫자", "text": "7,000,000"}]


def test_lawyer_adopts_and_finishes_review_at_once(client, db, fake_llm, monkeypatch):
    """변호사는 '서면 확정'하면서 체크리스트를 확인해 검수 요청 없이 바로 검수 완료. 전제가 안 맞으면 서면 파일도 만들지 않는다."""
    from app.models.case import CaseFile

    monkeypatch.setattr("app.drafting.learn.run_after_approve", lambda *a, **k: None)
    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    c.track = "atty"  # 변호사 대리 — 수임약정 서명이 있어야 검수 완료
    db.commit()
    make_user(client, db, "변호사", lawyer=True)
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts", json={"content": "지급명령신청서\n\n채무자는 채권자에게 5,000,000원을 지급하라.\n\n서울가상지방법원 귀중"}).status_code == 200
    body = drafts(client, c.id)
    items = body["checklist"]
    assert body["is_lawyer"] is True and len(items) > 0 and body["retainer_ok"] is False

    # 수임약정 서명 전 → 409, 서면 파일도 남지 않는다
    r = client.post(f"/api/v1/admin/cases/{c.id}/drafts/1/adopt", json={"checklist": items})
    assert r.status_code == 409 and "수임약정" in r.json()["detail"]
    assert db.query(CaseFile).filter_by(case_id=c.id).count() == 0

    c.retainer = {"signed_at": "2026-12-30T10:00:00+09:00", "birth": "1990-01-01", "address": "서울특별시 가상구 가상로 1", "name": "홍길동", "sha256": "x"}
    db.commit()
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts/1/adopt", json={"checklist": items[:-1]}).status_code == 400  # 체크리스트 덜 함
    r = client.post(f"/api/v1/admin/cases/{c.id}/drafts/1/adopt", json={"checklist": items})
    assert r.status_code == 200 and r.json()["approved"] is True, r.text
    db.expire_all()
    c = db.get(Case, c.id)
    assert c.status == CaseStatus.APPROVED and c.approved_file_id == r.json()["file_id"] and c.submitted_at is not None
    actions = [a.action for a in db.query(AuditLog).filter_by(target_id=c.id).all()]
    assert "case.submit_review" in actions and "case.approve" in actions


def test_lawyer_can_finish_review_from_in_progress_with_uploaded_file(client, db, monkeypatch):
    """직접 고친 파일을 올린 뒤에도 변호사는 검수 요청 없이 바로 검수 완료. 변호사가 아니면 못 한다."""
    monkeypatch.setattr("app.drafting.learn.run_after_approve", lambda *a, **k: None)
    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    c.retainer = {"signed_at": "2026-12-30T10:00:00+09:00", "birth": "1990-01-01", "address": "서울특별시 가상구 가상로 1", "name": "홍길동", "sha256": "x"}
    db.commit()
    make_user(client, db, "직원", admin=True)
    items = drafts(client, c.id)["checklist"]
    assert client.post(f"/api/v1/admin/cases/{c.id}/approve", json={"checklist": items}).status_code == 403
    make_user(client, db, "변호사", lawyer=True)
    assert client.post(f"/api/v1/admin/cases/{c.id}/approve", json={"checklist": items}).status_code == 400  # 서면 파일 없음
    up = client.post(f"/api/v1/admin/cases/{c.id}/files", data={"kind": "document"}, files={"file": ("고친서면.docx", b"PK\x03\x04 fake", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    assert up.status_code == 200, up.text
    r = client.post(f"/api/v1/admin/cases/{c.id}/approve", json={"checklist": items})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"


def test_approve_rebuilds_adopted_file_with_values_signed_later(client, db, fake_llm, monkeypatch):
    """서명 전에 초안에서 확정한 서면 파일은, 검수 완료 때 그 뒤 들어온 값(의뢰인 생년월일)으로 다시 만들어 최종본이 된다."""
    import io
    import zipfile

    from app.models.case import CaseFile

    monkeypatch.setattr("app.drafting.learn.run_after_approve", lambda *a, **k: None)
    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    c.track = "atty"
    db.commit()
    make_user(client, db, "가상변호", lawyer=True)
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts", json={"content": TOKEN_DRAFT}).status_code == 200
    first = client.post(f"/api/v1/admin/cases/{c.id}/drafts/1/adopt", json={"ack_blanks": True}).json()["file_id"]
    assert client.post(f"/api/v1/admin/cases/{c.id}/submit-review").status_code == 200
    detail = client.get(f"/api/v1/admin/cases/{c.id}").json()
    assert detail["doc_drafts"] == {str(first): 1}

    c.retainer = {"signed_at": "2026-12-30T10:00:00+09:00", "birth": "1990-01-01", "address": "서울특별시 가상구 가상로 1", "name": "홍길동", "sha256": "x"}
    db.commit()
    items = drafts(client, c.id)["checklist"]
    r = client.post(f"/api/v1/admin/cases/{c.id}/approve", json={"checklist": items})
    assert r.status_code == 200, r.text
    db.expire_all()
    c = db.get(Case, c.id)
    assert c.approved_file_id != first
    f = db.get(CaseFile, c.approved_file_id)
    from app.core import storage
    xml = zipfile.ZipFile(io.BytesIO(storage.open_path(f.stored_name).read_bytes())).read("word/document.xml").decode()
    assert "1990. 1. 1.생" in xml
    assert db.get(CaseFile, first) is not None  # 확정 당시 파일도 남겨 둔다


def test_approve_keeps_file_when_nothing_changed(client, db, fake_llm, monkeypatch):
    monkeypatch.setattr("app.drafting.learn.run_after_approve", lambda *a, **k: None)
    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    make_user(client, db, "변호사", lawyer=True)
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts", json={"content": "지급명령신청서\n\n채무자는 채권자에게 5,000,000원을 지급하라.\n\n서울가상지방법원 귀중"}).status_code == 200
    first = client.post(f"/api/v1/admin/cases/{c.id}/drafts/1/adopt", json={}).json()["file_id"]
    assert client.post(f"/api/v1/admin/cases/{c.id}/submit-review").status_code == 200
    items = drafts(client, c.id)["checklist"]
    assert client.post(f"/api/v1/admin/cases/{c.id}/approve", json={"checklist": items}).status_code == 200
    db.expire_all()
    assert db.get(Case, c.id).approved_file_id == first


def test_lawyers_list_shows_signature_and_users_filter_by_role(client, db):
    lawyer = make_user(client, db, "가상변호", lawyer=True)
    assert [x["has_signature"] for x in client.get("/api/v1/admin/lawyers").json() if x["id"] == lawyer.id] == [False]
    assert client.post("/api/v1/admin/me/signature", files={"file": ("sign.png", _png(), "image/png")}).status_code == 200
    assert [x["has_signature"] for x in client.get("/api/v1/admin/lawyers").json() if x["id"] == lawyer.id] == [True]

    make_user(client, db, "고객")
    admin = make_user(client, db, "관리자", admin=True)
    names = lambda role: {u["name"] for u in client.get(f"/api/v1/admin/users?role={role}").json()["items"]}  # noqa: E731
    assert names("lawyer") == {"가상변호"}
    assert names("admin") == {"관리자"}
    assert names("staff") == {"가상변호", "관리자"}
    assert "고객" in names("customer") and not names("customer") & {"가상변호", "관리자"}
    assert admin.is_admin


def test_fill_blank_saves_new_version_without_ai(client, db, fake_llm):
    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    make_user(client, db, "변호사", lawyer=True)
    body = "지급명령신청서\n\n[확인 필요: 관할법원 — 채무자 주소지 기준] 귀중"
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts", json={"content": body}).status_code == 200
    mark = drafts(client, c.id)["items"][0]["blanks"][0]["mark"]
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts/1/fill", json={"mark": "[담당변호사]", "value": "x"}).status_code == 400  # 자동 표시는 직접 못 채움
    r = client.post(f"/api/v1/admin/cases/{c.id}/drafts/1/fill", json={"mark": mark, "value": " 수원지방법원 "})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["version"] == 2 and v["base_version"] == 1 and v["blanks"] == []
    assert "수원지방법원 귀중" in v["content"]

    c.status = CaseStatus.LAWYER_REVIEW
    db.commit()
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts/1/fill", json={"mark": mark, "value": "수원지방법원"}).status_code == 409
