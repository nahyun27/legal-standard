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
    # 1차 규칙은 최소한만: 형식이 분명한 번호·주소·생년월일, 당사자 역할어 뒤 이름
    for leaked in ("홍길동", "김철수", "800101", "010-1234", "hong@", "123-45-678901", "테헤란로", "정자일로", "2023가소12345", "1203호"):
        assert leaked not in out, leaked
    # 같은 사람은 같은 가명
    assert out.count("[갑]") == 2 and out.count("[을]") == 2
    # 역할어 없는 이름·회사·차량번호는 AI 확인에 맡긴다(규칙으로 짐작하면 오탐이 많았다)
    for left in ("이영희", "한빛상사", "12가 3456"):
        assert left in out, left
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


def test_ai_pass_trusts_ai_unless_truncated(monkeypatch):
    from app.drafting import llm
    src = "청 구 취 지\n원고는피고에게 금 5,000,000원을 지급하라는\n판결을 구합니다. " * 10
    fixed = "청구취지\n원고는 피고에게 금 5,000,000원을 지급하라는 판결을 구합니다. " * 10
    monkeypatch.setattr(llm, "generate", lambda *a, **k: (fixed, {}))
    out, warns = deidentify.ai_pass(src, [])
    assert out == fixed.strip() and not warns  # 띄어쓰기·줄바꿈만 바뀐 결과는 받아들인다
    # AI 답이 출력 한도에 걸려 끊겼을 때(AWS 가 알려 줌)만 1차 결과를 둔다
    monkeypatch.setattr(llm, "generate", lambda *a, **k: (fixed[: len(fixed) // 2], {"truncated": True}))
    out, warns = deidentify.ai_pass(src, [])
    assert out == src and warns


def test_ai_pass_fixes_false_positive_placeholders_without_notes(monkeypatch):
    from app.drafting import llm
    src = "원고 [갑]은 피고 회사의 대주[을] 되기도 하였습니다.\n그 후 원고는\n피고에게 금 5,000,000원을 지급할 것을 청구합니다. " * 5
    fixed = "원고 [갑]은 피고 회사의 대주주가 되기도 하였습니다. 그 후 원고는 피고에게 금 5,000,000원을 지급할 것을 청구합니다. " * 5
    # 자리표시 [을]이 사라져도(잘못 가린 곳을 바로잡음) 받아들이고, 예전 판처럼 붙은 알림은 떼어 버린다
    monkeypatch.setattr(llm, "generate", lambda *a, **k: (fixed + '\n<확인 필요>\n- [을]: "대주[을]" — 낱말 일부\n</확인 필요>', {}))
    out, warns = deidentify.ai_pass(src, ["[갑]", "[을]"])
    assert out == fixed.strip() and "대주주가" in out and "확인 필요" not in out and warns == []


def test_ai_pass_may_drop_mojibake_lines(monkeypatch):
    # 깨진 글은 서버가 지우지 않고 AI 가 지운다(가상 사건번호·날짜)
    from app.drafting import llm
    moji = "전자소송 2020가단12345 송달 2020.05.06 수령".encode("cp949").decode("latin-1")
    src = f"피고들은 외국에서 생활하고 있어 소장 송달 사실을 뒤늦게 인지하였습니다.\n{moji} 2020.05.07 12:00\n" * 3
    clean = "피고들은 외국에서 생활하고 있어 소장 송달 사실을 뒤늦게 인지하였습니다.\n" * 3
    assert deidentify.normalize(src) == src.strip()  # 서버는 건드리지 않는다
    monkeypatch.setattr(llm, "generate", lambda *a, **k: (clean, {}))
    out, warns = deidentify.ai_pass(src, [])
    assert out == clean.strip() and warns == []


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


def test_bulk_upload_goes_to_pending_then_approve(client, db, monkeypatch):
    from app.drafting.service import pick_exemplars
    make_user(client, db, "변호사", lawyer=True)
    files = [
        ("files", ("A_홍길동_지급명령.docx", _docx("지급명령 신청서\n" + SAMPLE), "application/octet-stream")),
        ("files", ("B.txt", ("고소장\n" + SAMPLE).encode(), "text/plain")),
        ("files", ("C.hwp", b"xx", "application/octet-stream")),
    ]
    r = client.post("/api/v1/admin/exemplars/upload", files=files)
    assert r.status_code == 200, r.text
    res = r.json()["results"]
    assert [x["ok"] for x in res] == [True, True, False]
    assert res[0]["service_slug"] == "payment-order" and res[1]["service_slug"] == "complaint"
    # 검토 대기는 초안에 쓰이지 않고, 제목에 파일 이름(의뢰인 이름)이 들어가지 않는다
    assert pick_exemplars(db, "payment-order") == []
    pend = client.get("/api/v1/admin/exemplars?pending=true").json()["items"]
    assert len(pend) == 2 and all(i["pending"] for i in pend) and all("홍길동" not in i["title"] for i in pend)
    ex_id = res[0]["id"]
    # 남은 전화번호가 있으면 승인이 막힌다(임시 저장은 된다)
    text = client.get(f"/api/v1/admin/exemplars/{ex_id}").json()["content"]
    assert client.patch(f"/api/v1/admin/exemplars/{ex_id}", json={"content": text + "\n010-1111-2222"}).status_code == 200
    assert client.patch(f"/api/v1/admin/exemplars/{ex_id}", json={"approve": True}).status_code == 400
    r = client.patch(f"/api/v1/admin/exemplars/{ex_id}", json={"content": text, "approve": True})
    assert r.status_code == 200 and r.json()["pending"] is False
    assert [e.id for e in pick_exemplars(db, "payment-order")] == [ex_id]
    log = db.query(AuditLog).filter(AuditLog.action == "exemplar.upload").one()
    assert "홍길동" not in str(log.detail)


def test_long_role_words_are_not_split():
    out, _ = deidentify.regex_pass("고소인 홍길동\n피고소인 김철수\n피신청인 이영희는 출석하지 않았습니다. 피고소인 김철수는 부인하였습니다.")
    for leaked in ("홍길동", "김철수", "이영희"):
        assert leaked not in out, leaked
    assert "피고소인" in out and "피신청인" in out


def test_upload_strips_nul_and_one_bad_file_does_not_sink_batch(client, db, monkeypatch):
    # PDF 에서 뽑은 글자에 NUL 이 섞이면 Postgres 가 저장을 거부해 500 이 났다(실서버 7개 업로드 실패)
    make_user(client, db, "변호사", lawyer=True)
    assert "\x00" not in deidentify.normalize("가\x00나\x07다\ud800라\n마")
    real = deidentify.extract_text

    def fake(name, data):
        if name.startswith("boom"):
            raise RuntimeError("예상 못 한 오류")
        return real(name, data)

    monkeypatch.setattr(deidentify, "extract_text", fake)
    files = [
        ("files", ("nul.txt", ("지급명령 신청서\x00\n" + SAMPLE).encode(), "text/plain")),
        ("files", ("boom.txt", b"x", "text/plain")),
        ("files", ("ok.txt", ("고소장\n" + SAMPLE).encode(), "text/plain")),
    ]
    r = client.post("/api/v1/admin/exemplars/upload", files=files)
    assert r.status_code == 200, r.text
    assert [x["ok"] for x in r.json()["results"]] == [True, False, True]
    assert all("\x00" not in e.content for e in db.query(DraftExemplar).all())


LETTER = """내 용 증 명
수 신 인 : 김 철 수
발 신 인 : 홍 길 동
1. 귀하(김철수)는 본인에게 금 30,000,000원을 빌렸습니다. 김철수님은 갚지 않았습니다.
고소인 성명: 이영희 / 생년월일 : 1990. 2. 3.
목격자 최지훈이 있습니다. 소송대리인 변호사 윤승진, 법무법인 한결
친구 사이라도 돈 문제는 분명해야 합니다. 변호사 선임 비용, 본인 소유의 부동산, 집주인 연락 두절."""


def test_regex_is_minimal_and_does_not_eat_words():
    out, rep = deidentify.regex_pass(LETTER)
    for leaked in ("이영희", "1990. 2. 3."):
        assert leaked not in out, leaked
    for kept in ("내 용 증 명", "친구 사이라도", "변호사 선임", "본인 소유의", "집주인 연락", "30,000,000원"):
        assert kept in out, kept
    assert rep.suspects == []  # 이름 후보 경고는 없앴다(거의 다 틀렸다)
    out, _ = deidentify.regex_pass("원고 주장은 이유 없다. 피고 측은 부인한다. 피고 회사는 원고 대리인에게 연락했다. 원고 이지은은 출석했다.")
    assert out == "원고 주장은 이유 없다. 피고 측은 부인한다. 피고 회사는 원고 대리인에게 연락했다. 원고 [갑]은 출석했다."


def test_redo_pending_applies_new_rules_only_to_pending(client, db):
    make_user(client, db, "변호사", lawyer=True)
    old = "지급명령 신청서\n" + LETTER  # 예전 규칙으로 지운 본에 이름이 남아 있다고 가정
    p = DraftExemplar(service_slug="unclassified", title="t", content=old, deid_report={}, active=True)
    a = DraftExemplar(service_slug="payment-order", title="t2", content=old, deid_report={}, active=True, deidentified_checked_by=1)
    db.add_all([p, a]); db.commit()
    r = client.post("/api/v1/admin/exemplars/redo-pending")
    assert r.status_code == 200 and r.json() == {"pending": 1, "changed": 1}
    db.refresh(p); db.refresh(a)
    assert "이영희" not in p.content and p.service_slug == "payment-order"
    assert a.content == old  # 승인된 건은 그대로


def test_ai_batch_runs_pending_in_background(client, db, monkeypatch):
    from app.api import exemplars as ex_api
    make_user(client, db, "변호사", lawyer=True)
    assert client.post("/api/v1/admin/exemplars/ai-pending").status_code == 503  # AI 꺼짐
    monkeypatch.setattr(settings, "LLM_PROVIDER", "fake")
    monkeypatch.setattr(deidentify, "ai_pass", lambda chunk, known: (chunk.replace("최지훈", "[병]"), []))
    p = DraftExemplar(service_slug="payment-order", title="p", content="지급명령 " + "최지훈은 현장에 있었습니다. " * 10, deid_report={}, active=True)
    q = DraftExemplar(service_slug="payment-order", title="q", content="이미 확인함 최지훈 " * 10, deid_report={"ai_used": True, "ai_v": deidentify.AI_VERSION}, active=True)
    o = DraftExemplar(service_slug="payment-order", title="o", content="예전 판으로 확인함 최지훈 " * 10, deid_report={"ai_used": True}, active=True)
    a = DraftExemplar(service_slug="payment-order", title="a", content="승인됨 최지훈 " * 10, deid_report={}, active=True, deidentified_checked_by=1)
    db.add_all([p, q, o, a]); db.commit()
    r = client.post("/api/v1/admin/exemplars/ai-pending")  # TestClient 는 응답 뒤 백그라운드 작업까지 끝낸다
    assert r.status_code == 200
    db.expire_all()
    assert "최지훈" not in p.content and p.deid_report["ai_used"] is True and "ai_state" not in p.deid_report
    assert q.content == "이미 확인함 최지훈 " * 10 and "최지훈" in a.content  # 지금 판으로 확인한 건·승인 건은 건드리지 않는다
    assert "최지훈" not in o.content and o.deid_report["ai_v"] == deidentify.AI_VERSION  # 예전 판으로 확인한 건은 다시 돈다
    st = client.get("/api/v1/admin/exemplars/ai-pending").json()
    assert st["pending"] == 3 and st["done"] == 3 and st["waiting"] == 0 and st["failed"] == 0

    # 연달아 실패하면 멈추고 실패로 표시한다
    def boom(chunk, known):
        raise ex_api.llm.LLMError("Bedrock 호출 실패(AccessDeniedException)")
    monkeypatch.setattr(deidentify, "ai_pass", boom)
    db.add_all([DraftExemplar(service_slug="payment-order", title=f"f{i}", content="본문 " * 30, deid_report={}, active=True) for i in range(5)])
    db.commit()
    client.post("/api/v1/admin/exemplars/ai-pending")
    st = client.get("/api/v1/admin/exemplars/ai-pending").json()
    assert st["waiting"] == 0 and st["failed"] == 5


def test_ai_whole_sends_chunks_in_parallel_and_keeps_order(monkeypatch):
    import threading
    import time
    from app.api import exemplars as ex_api
    live, peak, lock = 0, 0, threading.Lock()

    def slow(chunk, known):
        nonlocal live, peak
        with lock:
            live += 1; peak = max(peak, live)
        time.sleep(0.05)
        with lock:
            live -= 1
        return chunk.upper(), []

    monkeypatch.setattr(deidentify, "ai_pass", slow)
    text = "\n".join(f"p{i} " + "가" * 2900 for i in range(6))
    out, warns = ex_api._ai_whole(text)
    assert out == "\n".join(deidentify.split_chunks(text)).upper() and warns == []
    assert peak == ex_api.AI_PARALLEL  # 3개씩 동시에


def test_ai_batch_stop_clears_waiting(client, db):
    make_user(client, db, "변호사", lawyer=True)
    db.add_all([DraftExemplar(service_slug="payment-order", title=f"w{i}", content="본문 " * 30, deid_report={"ai_state": s}, active=True)
                for i, s in enumerate(["queued", "queued", "running"])])
    db.commit()
    assert client.get("/api/v1/admin/exemplars/ai-pending").json()["waiting"] == 3
    st = client.post("/api/v1/admin/exemplars/ai-pending/stop").json()
    assert st["waiting"] == 0


def test_regex_catches_layout_from_real_pdf():
    # 실서버 검토 화면에서 남아 있던 형태(2026-12-21)
    t = ("배상명령 신청서\n피 고 인 1. 김철수(Park Daniel Kim)2. 박영희\n신 청 인한 소 라\n"
         "피 고 인 1. [을](Park Daniel Kim, [주민등록번호])  서울 서초구 테헤란로 1, 12 동\n304 호(역삼동, 가나다아파트)  휴대전화: 010-1234-5678.\n"
         "[병]([주민등록번호]) 서울 서초구 테헤란로 2, 105 호\n피고인 정민호은 서지훈에게 말하였다. 조사관은 이유에 대해 하였다. 임대차는 끝났다.\n"
         "Daniel은 거부하였다. 법률 제12345호, [주소](이하 '이 사건 부동산')")
    out, rep = deidentify.regex_pass(t)
    for leaked in ("12 동", "304 호", "역삼동", "가나다아파트", "105 호", "정민호", "010-1234-5678"):
        assert leaked not in out, leaked
    for kept in ("법률 제12345호", "(이하 '이 사건 부동산')", "조사관", "임대차", "이유에 대해"):
        assert kept in out, kept


def test_bedrock_error_message_says_why(monkeypatch):
    """Bedrock 오류는 관리자가 알아볼 말 + AWS 코드·설명으로 남는다(본문은 넣지 않는다)."""
    from botocore.exceptions import ClientError

    from app.drafting import llm

    class Boom:
        def converse(self, **_):
            raise ClientError({"Error": {"Code": "ThrottlingException", "Message": "Too many tokens per day, please wait"}}, "Converse")

    monkeypatch.setattr(llm, "_bedrock_client", lambda: Boom())
    try:
        llm._bedrock("sys", [{"role": "user", "text": "본문"}], 100)
    except llm.LLMError as e:
        msg = str(e)
    assert "사용 한도" in msg and "ThrottlingException" in msg and "Too many tokens per day" in msg and "본문" not in msg


def test_approve_bulk_only_ai_checked_clean_pending(client, db):
    from app.drafting.service import pick_exemplars
    make_user(client, db, "변호사", lawyer=True)
    ok_rep = {"ai_used": True, "ai_v": deidentify.AI_VERSION}
    body = "지급명령 신청서 채권자 [갑]은 채무자 [을]에게 돈을 빌려주었습니다. " * 3
    good = DraftExemplar(service_slug="payment-order", title="g", content=body, deid_report=dict(ok_rep), active=True)
    no_ai = DraftExemplar(service_slug="payment-order", title="n", content=body, deid_report={}, active=True)
    old_ai = DraftExemplar(service_slug="payment-order", title="o", content=body, deid_report={"ai_used": True}, active=True)
    phone = DraftExemplar(service_slug="payment-order", title="p", content=body + "\n010-1111-2222", deid_report=dict(ok_rep), active=True)
    uncls = DraftExemplar(service_slug="unclassified", title="u", content=body, deid_report=dict(ok_rep), active=True)
    db.add_all([good, no_ai, old_ai, phone, uncls]); db.commit()
    items = {i["id"]: i for i in client.get("/api/v1/admin/exemplars?pending=true").json()["items"]}
    assert items[good.id]["ai_current"] is True and items[no_ai.id]["ai_current"] is False and items[old_ai.id]["ai_current"] is False
    ids = [good.id, no_ai.id, old_ai.id, phone.id, uncls.id, 99999]
    r = client.post("/api/v1/admin/exemplars/approve-bulk", json={"ids": ids})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["approved"] == [good.id]
    reasons = {s["id"]: s["reason"] for s in out["skipped"]}
    assert reasons == {no_ai.id: "AI 확인 전", old_ai.id: "AI 확인 전", phone.id: "남은 개인정보", uncls.id: "상품 미분류", 99999: "없는 서면"}
    db.expire_all()
    assert good.deidentified_checked_by is not None and good.deid_report["ai_used"] is True and good.deid_report["ai_v"] == deidentify.AI_VERSION
    assert [e.id for e in pick_exemplars(db, "payment-order")] == [good.id]
    # 다시 보내면 이미 승인됨으로 건너뛴다
    assert client.post("/api/v1/admin/exemplars/approve-bulk", json={"ids": [good.id]}).json()["skipped"] == [{"id": good.id, "reason": "이미 승인됨"}]


def test_approve_bulk_hidden_from_customers(client, db):
    make_user(client, db, "고객")
    assert client.post("/api/v1/admin/exemplars/approve-bulk", json={"ids": [1]}).status_code == 404
