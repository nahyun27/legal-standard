import io
import zipfile

import pytest

from app.core.config import settings
from app.drafting import deidentify
from app.models.audit import AuditLog
from app.models.draft import DraftExemplar
from tests.conftest import make_user

SAMPLE = """원고 홍길동 (800101-1234567)
서울특별시 강남구 테헤란로 123, 101동 1203호 / 전화 010-1234-5678 / hong@example.com
피고 김철수, 경기도 성남시 분당구 정자일로 45번길 6
1. 원고는 2023. 3. 2. 피고에게 30,000,000원을 국민은행 계좌(123-45-678901)로 송금하였습니다.
2. 피고는 주식회사 한빛상사의 대표이사로, 소외 이영희의 소개로 원고를 알게 되었습니다. 김철수는 다시 연락드리기로 하였습니다.
3. 서울중앙지방법원 2023가소12345 사건에서 ㈜한빛상사가 패소하였습니다. 대법원 2019. 1. 1. 선고 2018다12345 판결 참조.
4. 원고는 5회 연락하였고 100만원을 추가로 지급하였습니다. 홍길동 씨는 차량 12가 3456을 담보로 받았습니다.
"""


def test_regex_pass_removes_identifiers_and_keeps_substance():
    out, rep = deidentify.regex_pass(SAMPLE)
    for leaked in ("홍길동", "김철수", "이영희", "한빛상사", "800101", "010-1234", "hong@", "123-45-678901", "테헤란로", "정자일로", "2023가소12345", "12가 3456", "1203호"):
        assert leaked not in out, leaked
    # 같은 사람은 같은 가명
    assert out.count("[갑]") == 2 and out.count("[을]") == 2
    # 내용(날짜·금액·기관·판례·일반 문장)은 남는다
    for kept in ("2023. 3. 2.", "30,000,000원", "국민은행", "서울중앙지방법원", "2018다12345", "다시 연락드리기로", "5회", "100만원", "대표이사"):
        assert kept in out, kept
    assert rep.blocking == []


def test_check_blocks_structured_leftovers():
    assert "phone" in deidentify.check("연락처 010-9876-5432").blocking
    assert "rrn" in deidentify.check("900101-2345678").blocking


def _docx(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        body = "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in text.splitlines())
        z.writestr("word/document.xml", f'<w:document xmlns:w="x"><w:body>{body}</w:body></w:document>')
    return buf.getvalue()


def test_upload_deidentify_then_save(client, db):
    make_user(client, db, "변호사", lawyer=True)
    r = client.post("/api/v1/admin/exemplars/deidentify", files={"file": ("소장.docx", _docx(SAMPLE), "application/octet-stream")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "홍길동" not in body["text"] and body["chunks"]
    # 원본은 저장되지 않고, 감사 기록에도 본문이 없다
    assert db.query(DraftExemplar).count() == 0
    log = db.query(AuditLog).filter(AuditLog.action == "exemplar.deidentify").one()
    assert "홍길동" not in str(log.detail) and "[갑]" not in str(log.detail)

    # 남은 전화번호가 있으면 저장을 막는다
    r = client.post("/api/v1/admin/exemplars", json={"service_slug": "payment-order", "title": "대여금 지급명령", "content": body["text"] + "\n연락처 010-1111-2222"})
    assert r.status_code == 400

    r = client.post("/api/v1/admin/exemplars", json={"service_slug": "payment-order", "title": "대여금 지급명령", "content": body["text"]})
    assert r.status_code == 200, r.text
    ex = db.get(DraftExemplar, r.json()["id"])
    assert ex.deidentified_checked_by is not None and ex.active
    assert r.json()["checked_by_name"]

    # 끄기·지우기
    r = client.patch(f"/api/v1/admin/exemplars/{ex.id}", json={"active": False})
    assert r.status_code == 200 and r.json()["active"] is False
    assert client.get("/api/v1/admin/exemplars").json()["items"][0]["active"] is False
    assert client.delete(f"/api/v1/admin/exemplars/{ex.id}").status_code == 200


def test_customer_and_plain_staff_cannot_upload(client, db):
    make_user(client, db, "고객")
    r = client.post("/api/v1/admin/exemplars/deidentify", data={"text": SAMPLE})
    assert r.status_code == 404


def test_hwp_rejected_with_guidance(client, db):
    make_user(client, db, "변호사", lawyer=True)
    r = client.post("/api/v1/admin/exemplars/deidentify", files={"file": ("소장.hwp", b"xx", "application/octet-stream")})
    assert r.status_code == 400 and "HWPX" in r.json()["detail"]


def test_ai_pass_requires_ai_and_keeps_regex_result_on_bad_output(client, db, monkeypatch):
    make_user(client, db, "변호사", lawyer=True)
    r = client.post("/api/v1/admin/exemplars/ai-pass", json={"text": "원고 [갑]은 피고에게 돈을 빌려주었습니다."})
    assert r.status_code == 503
    monkeypatch.setattr(settings, "LLM_PROVIDER", "fake")
    # fake 모델은 엉뚱한 고정 문장을 돌려준다 → 길이 검사에 걸려 1차 결과를 그대로 둔다
    r = client.post("/api/v1/admin/exemplars/ai-pass", json={"text": "원고 홍길동은 피고에게 돈을 빌려주었습니다. " * 20})
    assert r.status_code == 200, r.text
    assert "홍길동" not in r.json()["text"]


@pytest.mark.parametrize("chunk", [3000, 5000])
def test_split_chunks_respects_size(chunk):
    text = "\n".join(["가" * 900] * 20)
    parts = deidentify.split_chunks(text, chunk)
    assert all(len(p) <= chunk for p in parts) and "".join(p.replace("\n", "") for p in parts) == text.replace("\n", "")


def test_guess_slug_and_auto_title(client, db):
    assert deidentify.guess_slug("지 급 명 령 신 청 서\n채권자 [갑]") == "payment-order"
    assert deidentify.guess_slug("고  소  장\n고소인 [갑]") == "complaint"
    assert deidentify.guess_slug("양육비 직접지급명령 신청") == "child-support-order"
    make_user(client, db, "변호사", lawyer=True)
    r = client.post("/api/v1/admin/exemplars/deidentify", data={"text": SAMPLE.replace("원고 홍길동", "지급명령 신청서\n채권자 홍길동")})
    assert r.json()["guess_slug"] == "payment-order"
    body = r.json()["text"]
    r1 = client.post("/api/v1/admin/exemplars", json={"service_slug": "payment-order", "content": body})
    r2 = client.post("/api/v1/admin/exemplars", json={"service_slug": "payment-order", "content": body, "title": "원고 홍길동 사건 소장"})
    assert r1.json()["title"] == "payment-order 예시 1"
    assert "홍길동" not in r2.json()["title"]
