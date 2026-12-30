"""변호사 기본양식으로 만드는 Word 서면(app/drafting/formdoc.py)과 양식 파일(app/drafting/forms/)."""
import base64
import io
import json
import re
import zipfile
from pathlib import Path

from app.drafting import docx, formdoc, prompt
from app.drafting.templates import template_for

FORMS = Path(formdoc.__file__).resolve().parent / "forms"
SLUGS = ["certified-letter", "payment-order", "lease-registration", "evidence-preservation", "complaint", "objection",
         "petition", "restitution", "divorce-mediation", "divorce-agreement", "paramour-plaintiff", "paramour-defendant"]
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==")
EMAIL = re.compile(rb"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def _xml(data: bytes, name="word/document.xml") -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read(name).decode()


def test_every_product_has_both_forms_without_personal_data():
    for slug in SLUGS:
        for track in ("atty", "self"):
            name = formdoc.form_name(slug, track)
            assert formdoc.available(name), name
            z = zipfile.ZipFile(FORMS / f"{name}.docx")
            names = z.namelist()
            assert not any(n.startswith("customXml/") or n == "docProps/custom.xml" for n in names), name
            for n in names:
                if n.endswith((".xml", ".rels")):
                    data = z.read(n)
                    assert not EMAIL.search(data), (name, n)  # 레터헤드 이메일은 [담당변호사 이메일] 표시로
            assert "{{" not in _xml((FORMS / f"{name}.docx").read_bytes()), name  # 본문은 비운다
            core = z.read("docProps/core.xml").decode()
            assert "파트너스" not in core and "법무법인" not in core  # 만든 사람·회사 표시는 지운다
            meta = json.loads((FORMS / f"{name}.json").read_text())
            assert meta["protos"] and meta["skeleton"]
            assert not EMAIL.search(json.dumps(meta, ensure_ascii=False).encode())
            assert not any("작성요령" in p["text"][:8] for p in meta["protos"])


def test_track_picks_form():
    assert formdoc.form_name("complaint", "self") == "complaint.self"
    assert formdoc.form_name("complaint", "atty") == "complaint.atty"
    assert formdoc.form_name("complaint", None) == "complaint.atty"


DRAFT = """지급명령신청서

채권자 홍길동 (1990. 1. 1.생)
서울특별시 가상구 가상로 12
위 채권자의 소송대리인 법무법인(유한) 에스제이파트너스
담당변호사 가상변호

채무자 김철수
경기도 가상시 가상동 34-5

청구취지
채무자는 채권자에게 금 30,000,000원을 지급하라.
라는 지급명령을 구합니다.
【작성요령】 이 줄은 서면에 나가지 않는다

청구원인
1. 당사자의 관계
채권자와 채무자는 지인 관계입니다.

소명방법
1. 소갑 제1호증 차용증

일시 | 내용 | 증거
2026. 3. 1. | 대여 | 소갑 제1호증

2026. 12. 30.

채권자의 소송대리인
법무법인(유한) 에스제이파트너스
담당변호사 가상변호 [담당변호사 서명]

서울가상지방법원 귀중"""


def test_draft_lines_take_form_styles():
    data = docx.build(DRAFT, [], PNG, form="payment-order.atty")
    xml = _xml(data)
    assert "지 급 명 령 신 청 서" in xml and "청  구  취  지" in xml  # 양식 띄어쓰기 그대로
    assert re.search(r'<w:pStyle w:val="TL4"/>.*?채 권 자</w:t></w:r><w:r>.*?<w:tab/>.*?홍길동', xml, re.S)  # 머리말 + 탭
    assert '채 권 자</w:t>' in xml and "소송대리인 법무법인" in xml
    assert re.search(r'<w:pStyle w:val="TL1"/>.*?<w:t xml:space="preserve">당사자의 관계</w:t>', xml, re.S)  # 번호는 양식 스타일이
    assert "작성요령" not in xml
    assert "<w:tbl>" in xml and "대여" in xml
    assert '<w:pStyle w:val="TL8"/>' in xml and '<w:pStyle w:val="TL9"/>' in xml and '<w:pStyle w:val="TL6"/>' in xml
    assert 'r:embed="rIdSign"' in xml and "rIdSign" in _xml(data, "word/_rels/document.xml.rels")
    assert "word/media/sign.png" in zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert 'Extension="png"' in _xml(data, "[Content_Types].xml")


def test_letterhead_tokens_are_filled():
    data = docx.build("내용증명\n\n수신: 김철수 귀하", [], None, form="certified-letter.atty",
                      fill_text=lambda t: t.replace("[담당변호사 이메일]", "lawyer@example.com"))
    xml = _xml(data)
    assert "lawyer@example.com" in xml and "[담당변호사 이메일]" not in xml
    assert "word/header1.xml" in zipfile.ZipFile(io.BytesIO(data)).namelist()


def test_no_form_falls_back_to_plain_docx():
    xml = _xml(docx.build("서면\n\n본문", [], None, form="nothing.atty"))
    assert '<w:jc w:val="both"/>' in xml


def test_prompt_carries_form_skeleton():
    from app.models.case import Case
    c = Case(service_slug="payment-order", track="atty", intake={})
    _, msgs = prompt.build(c, template_for("payment-order"), [], None, None)
    text = msgs[0]["text"]
    assert "[기본양식]" in text and "청  구  취  지" in text and "{{채무자_주소}}" in text
    c.track = "self"
    _, msgs = prompt.build(c, template_for("payment-order"), [], None, None)
    assert "당사자용" in msgs[0]["text"]


def test_preview_docx_numbers_blanks_without_export_log(client, db):
    from sqlalchemy import select

    from app.models.audit import AuditLog
    from tests.test_drafts import make_case, make_user

    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    make_user(client, db, "변호사", lawyer=True)
    body = "지급명령신청서\n\n채무자 김철수\n\n청구취지\n채무자는 [확인 필요: 지연손해금 기산일]부터 지급하라.\n\n서울가상지방법원 귀중"
    assert client.post(f"/api/v1/admin/cases/{c.id}/drafts", json={"content": body}).status_code == 200
    r = client.get(f"/api/v1/admin/cases/{c.id}/drafts/1/docx?marks=1")
    assert r.status_code == 200
    xml = _xml(r.content)
    assert "〔1〕" in xml and "확인 필요" not in xml
    assert not db.scalars(select(AuditLog).where(AuditLog.action == "draft.export")).all()
    xml = _xml(client.get(f"/api/v1/admin/cases/{c.id}/drafts/1/docx").content)
    assert "〔" not in xml and "확인 필요" not in xml


def test_delivery_note_can_be_corrected(client, db):
    from sqlalchemy import select

    from app.models.audit import AuditLog
    from app.models.case import CaseStatus
    from tests.test_drafts import make_case, make_user

    customer = make_user(client, db, "고객")
    c = make_case(db, customer)
    make_user(client, db, "변호사", lawyer=True)
    assert client.post(f"/api/v1/admin/cases/{c.id}/delivery-note", json={"note": "등기번호 1111"}).status_code == 409  # 발송 전엔 없음
    c.status, c.delivery_note = CaseStatus.DELIVERED, "등기번호 1111-2222"
    db.commit()
    r = client.post(f"/api/v1/admin/cases/{c.id}/delivery-note", json={"note": "등기번호 1111-3333"})
    assert r.status_code == 200, r.text
    db.refresh(c)
    assert c.delivery_note == "등기번호 1111-3333"
    log = db.scalars(select(AuditLog).where(AuditLog.action == "case.delivery_note")).one()
    assert log.detail == {"before": "등기번호 1111-2222", "after": "등기번호 1111-3333"}
