"""예시 서면 비식별화 — RAG 참고 자료로 넣기 전에 개인을 알아볼 수 있는 정보를 지운다.

흐름(원본은 어디에도 저장하지 않는다):
1) extract_text: 올린 파일에서 글자만 뽑는다(메모리 안에서만).
2) regex_pass: 형식이 정해진 정보(주민번호·전화·계좌·이메일·사건번호·차량번호·주소·회사명)와
   역할이 붙은 이름(원고 홍길동, 소외 김철수 …)을 자리표시로 바꾼다. 같은 이름은 문서 전체에서 같은 표시로.
3) ai_pass(선택): 1)을 거친 글만 법인 AWS 의 모델에 보내 남은 이름·장소 등을 지운다.
4) leftovers: 저장 직전에 다시 검사 — 형식이 정해진 정보가 남아 있으면 저장을 막고, 이름으로 의심되는 낱말은 경고한다.

본문은 로그·감사 기록·예외 메시지에 남기지 않는다.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from html import unescape

MAX_CHARS = 60_000


class ExtractError(ValueError):
    pass


# ---------- 1) 글자 뽑기 ---------------------------------------------------------


def _xml_text(xml: str, para_tag: str, text_tag: str) -> str:
    paras = re.split(rf"</{para_tag}>", xml)
    out = []
    for p in paras:
        parts = re.findall(rf"<{text_tag}(?:\s[^>]*)?>([^<]*)</{text_tag}>", p)
        out.append(unescape("".join(parts)))
    return "\n".join(out)


def extract_text(filename: str, data: bytes) -> str:
    name = (filename or "").lower()
    try:
        if name.endswith(".txt"):
            for enc in ("utf-8-sig", "cp949"):
                try:
                    return data.decode(enc)
                except UnicodeDecodeError:
                    continue
            raise ExtractError("글자 인코딩을 읽을 수 없습니다. UTF-8 로 저장해 주세요.")
        if name.endswith(".docx"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                return _xml_text(z.read("word/document.xml").decode("utf-8"), "w:p", "w:t")
        if name.endswith(".hwpx"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                secs = sorted(n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n))
                return "\n".join(_xml_text(z.read(n).decode("utf-8"), "hp:p", "hp:t") for n in secs)
        if name.endswith(".pdf"):
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            text = "\n".join((p.extract_text() or "") for p in reader.pages)
            if len(text.strip()) < 50:
                raise ExtractError("PDF 에서 글자를 찾지 못했습니다. 스캔본이면 HWPX·DOCX 로 올려 주세요.")
            return text
        if name.endswith(".hwp"):
            raise ExtractError("HWP 는 한글에서 '다른 이름으로 저장 → HWPX' 로 바꿔 올려 주세요.")
    except ExtractError:
        raise
    except Exception:
        raise ExtractError("파일을 읽지 못했습니다. 손상되지 않은 HWPX·DOCX·PDF·TXT 파일인지 확인해 주세요.") from None
    raise ExtractError("HWPX·DOCX·PDF·TXT 파일만 올릴 수 있습니다.")


# PDF 에서 뽑은 글자에는 NUL(\x00)·제어 문자·짝 없는 서러게이트가 섞여 나올 때가 있다.
# Postgres 는 NUL 이 든 글자를 저장하지 못해(500) 미리 지운다. 줄바꿈·탭은 남긴다.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]")


# 파일에서 글을 꺼낼 때 깨진 글자: 대체 문자(�)와 사용자 정의 영역(한글·PDF 글꼴이 남기는 엉뚱한 기호)
_BROKEN = re.compile("[\ufffd\ue000-\uf8ff]")


def normalize(text: str) -> str:
    text = _CONTROL.sub("", text)
    text = _BROKEN.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace(" ", " ")
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ---------- 2) 정규식 비식별화 -----------------------------------------------------

# 형식이 정해진 정보. 순서가 중요하다(주민번호 → 사업자번호 → 카드 → 전화 → 계좌).
STRUCTURED: list[tuple[str, str, re.Pattern]] = [
    ("email", "[이메일]", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("rrn", "[주민등록번호]", re.compile(r"(?<!\d)\d{6}\s*-\s*[1-8*][\d*]{6}(?![\d*])")),
    ("brn", "[사업자등록번호]", re.compile(r"(?<!\d)\d{3}-\d{2}-\d{5}(?!\d)")),
    ("card", "[카드번호]", re.compile(r"(?<!\d)\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}(?!\d)")),
    ("phone", "[전화번호]", re.compile(r"(?<![\d-])(?:0\d{1,2}|1[5-9]\d{2})[-.) ]?\d{3,4}[-. ]\d{4}(?![\d-])|(?<!\d)01[016789]\d{7,8}(?!\d)")),
    ("account", "[계좌번호]", re.compile(r"(?<![\d-])\d{2,6}-\d{2,6}-\d{2,8}(?:-\d{1,3})?(?![\d-])")),
    ("case_no", "[사건번호]", re.compile(r"(?<!\d)(?:19|20)\d{2}\s?[가-힣]{1,4}\s?\d{2,7}(?!\d)")),
]
# 생년월일: "생년월일 : 1980. 1. 1." 의 날짜, "1980. 1. 1.생" (사건 날짜는 남긴다)
_DATE = r"(?:19|20)\d{2}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2}\s*[.일]?"
BIRTH = re.compile(rf"(?<=생년월일)(\s*[:：]?\s*){_DATE}|(?<![\d]){_DATE}(?=\s*생(?:$|[^가-힣]|입|인|이|임|으로|의|으며))")
# 차량번호는 주소(101동 1203호)를 먼저 지운 뒤에 찾는다. 번호판에 쓰는 글자만.
PLATE = re.compile(r"(?<!\d)\d{2,3}\s?[가나다라마거너더러머버서어저고노도로모보소오조구누두루무부수우주아바사자배하허호]\s?\d{4}(?!\d)")

_REGION = r"(?<![가-힣])(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주|충청북|충청남|전라북|전라남|경상북|경상남)(?:특별시|광역시|특별자치시|특별자치도|도|시)?"
_ADMIN = r"[가-힣0-9]{1,10}(?:시|군|구|읍|면|동|리|가)"
_ROAD = r"(?![가-힣]*으로(?:\s|$))[가-힣0-9]{1,12}(?:대로|로|길)"
_NUM_TAIL = r"(?!\s*[\d,.]*\s*(?:원|만|천|억|일|년|월|개|회|%|차|명|번째|시간|분|세|살|장|부|통))"
_BUILDING = r"(?:\s*,?\s*(?:\(?[가-힣A-Za-z0-9]*(?:아파트|빌라|오피스텔|맨션|타워|빌딩|하이츠|캐슬|자이|푸르지오|래미안)\)?))?(?:\s*,?\s*제?\s*\d+동)?(?:\s*제?\s*\d+층)?(?:\s*제?\s*\d+호)?"
# 시·도로 시작하는 주소(서울특별시 강남구 테헤란로 123, 경기도 성남시 분당구 정자동 1-2)
ADDRESS = re.compile(
    rf"{_REGION}(?:\s+(?:{_ROAD}|{_ADMIN})){{1,4}}(?:\s*\d+(?:-\d+)?(?:번길\s*\d+(?:-\d+)?)?(?:번지)?)?{_BUILDING}"
)
# 시·도 없이 도로명 + 번호(테헤란로 123, 정자일로 45번길 6)
ROAD_ADDR = re.compile(rf"(?<![가-힣]){_ROAD}\s*\d+(?:-\d+)?(?:번길\s*\d+(?:-\d+)?)?{_NUM_TAIL}{_BUILDING}")
UNIT = re.compile(r"(?<![\d가-힣])제?\s?\d{1,4}동\s?제?\s?\d{1,5}호")
_PLACE = r"(?:동|리|가|아파트|빌라|맨션|오피스텔|타워|빌딩|하이츠|캐슬|자이|푸르지오|래미안|마을|단지)"
ADDR_TAIL = re.compile(rf"\[주소\](?:[ \t]*,?\s*(?:제?[ \t]*\d{{1,4}}[ \t]*동|제?[ \t]*\d{{1,5}}[ \t]*호|\d{{1,3}}[ \t]*층)(?![가-힣]))+"
                       rf"(?:[ \t]*[(（][^()（）\n]{{0,40}}{_PLACE}[^()（）\n]{{0,20}}[)）])?")

COMPANY_PRE = re.compile(r"(?:주식회사|유한회사|합자회사|합명회사|법무법인|법률사무소|\(주\)|㈜|\(유\))\s?[가-힣A-Za-z0-9&]{2,20}?(?=$|[\s,.)]|의|은|는|이|가|을|를|에|과|와|로|으로|측)")
COMPANY_POST = re.compile(r"(?<![가-힣A-Za-z0-9&])[가-힣A-Za-z0-9&]{2,20}(?<![는은이가를을의에도와과])\s?(?:주식회사|\(주\)|㈜)")

# 이름은 최소한만: 당사자 역할어 바로 뒤의 세 글자 이름("원고 홍길동", "피고소인: 김철수")만 지운다.
# 그 밖의 이름·회사·장소는 AI 확인이 지운다(규칙으로 짐작하면 오탐이 많았다 — 2026-12-22 요청으로 줄임).
ROLES = "원고|피고|채권자|채무자|고소인|피고소인|고발인|피고발인|신청인|피신청인|청구인|피청구인|항고인|피고인|성명"
NAME = r"[가-힣]{3}"
# 이름 뒤에 올 수 있는 것: 공백·문장부호·조사·호칭
_AFTER = r"(?=$|[\s,.)\]（(:;·」』\"']|씨|님|은|는|이|가|을|를|의|에게|에|과|와|도|로|으로|께|측)"
# 긴 역할어부터 맞춰야 "피고소인"이 "피고 + 소인"으로 잘리지 않는다
ROLE_NAME = re.compile(rf"(?<![가-힣])(?:{'|'.join(sorted(ROLES.split('|'), key=len, reverse=True))})[ \t]*[:：]?[ \t]*[(（]?[ \t]*({NAME}{_AFTER})")

# 이름처럼 잡혀도 이름이 아닌 흔한 낱말
NOT_NAME = set(
    "주장 대리인 소송대리인 본인 측 회사 법인 등 사이 사이에 명의 소유 소유자 주소 주소지 이유 사실 진술 "
    "청구 청구인 답변 의견 변경 확인 제출 사건 내용 일체 전부 일부 각자 공동 연대 모두 자신 당사자 다른 "
    "이에 대하여 대한 관한 사이의 상호 앞 귀하 귀중 날인 서명 인 이하 위 아래 동 동인 그 이 저 각 "
    "주식회사 유한회사 대표이사 대표 원고 피고 채권자 채무자 신청인 피신청인 고소인 피고소인 상대방 "
    "피해자 피의자 피고인 증인 소인 고소 고발 부동산 계약 금원 금액 차용 대여 변제 이행 지급 반환 소송 재판 법원 검찰 경찰 "
    "변호사 법무사 법무법인 법률사무소 담당 담당변호사 회사원 직업 연락처 전화 전화번호 휴대전화 생년월일 등록기준지 본적 "
    "주민등록번호 사무소 소재지 무직 자영업 학생 주부 공무원 상호 명칭 기재 별지 목록 표시 성별 남 여 나이 만 귀하께서 께서 "
    "주식 소장 소송비 서면 준비 증거 증명 입증 제기 신청 항소 상고 이의 취하 합의 손해 배상 위자료 이자 원금 대금 임대 임차 보증 "
    "기간 기한 이후 이전 당시 현재 경우 때문 정도 관계 부분 사이 전체 각각 모든 어떤 아무 무슨 다음 이상 이하 미만 초과".split()
)
SURNAMES = set(
    "김 이 박 최 정 강 조 윤 장 임 한 오 서 신 권 황 안 송 류 유 전 홍 고 문 양 손 배 백 허 남 심 노 하 곽 성 차 주 우 구 민 진 "
    "지 엄 채 원 천 방 공 현 함 변 염 여 추 도 소 석 선 설 마 길 연 위 표 명 기 반 라 왕 금 옥 육 인 맹 제 모 탁 국 어 은 편 용 예 경 봉 사 부 황보 남궁 제갈 선우 독고".split()
)
PSEUDO = ["갑", "을", "병", "정", "무", "기", "경", "신", "임", "계"]


@dataclass
class Report:
    counts: dict[str, int] = field(default_factory=dict)
    names: int = 0
    companies: int = 0
    suspects: list[str] = field(default_factory=list)
    blocking: list[str] = field(default_factory=list)
    ai_used: bool = False
    # 이번에 찾아 바꾼 이름(메모리에서만 쓴다 — as_dict 로 저장하지 않는다)
    found: list[str] = field(default_factory=list)

    def add(self, kind: str, n: int) -> None:
        if n:
            self.counts[kind] = self.counts.get(kind, 0) + n

    def as_dict(self) -> dict:
        return {"counts": self.counts, "names": self.names, "companies": self.companies,
                "suspects": self.suspects, "blocking": self.blocking, "ai_used": self.ai_used}


_ROLE_WORDS = set(ROLES.split("|"))


_NOT_NAME_END = set("다에를의며면고")


def _is_name(token: str) -> bool:
    # "주장은·진술은·회사는"처럼 흔한 낱말 + 조사, "하였다"처럼 어미로 끝나는 것은 이름이 아니다
    if token in NOT_NAME or token in _ROLE_WORDS or len(token) != 3 or token[:2] in NOT_NAME or token[-1] in _NOT_NAME_END:
        return False
    return token[:1] in SURNAMES or token[:2] in SURNAMES


_PRECEDENT = re.compile(r"(?:대법원|대법|헌법재판소|헌재|전원합의체)[^\n]{0,30}$")


def _mask_case_numbers(text: str, label: str, pat: re.Pattern) -> tuple[str, int]:
    """대법원·헌법재판소 판례 번호는 공개 정보라 남기고, 나머지(이 사건·하급심 번호)만 지운다."""
    n = 0

    def _sub(m: re.Match) -> str:
        nonlocal n
        if _PRECEDENT.search(text[max(0, m.start() - 40):m.start()]):
            return m.group(0)
        n += 1
        return label

    return pat.sub(_sub, text), n


def regex_pass(text: str) -> tuple[str, Report]:
    rep = Report()
    text = normalize(text)[:MAX_CHARS]

    for kind, label, pat in STRUCTURED:
        if kind == "case_no":
            text, n = _mask_case_numbers(text, label, pat)
        else:
            text, n = pat.subn(label, text)
        rep.add(kind, n)
    text, n = ADDRESS.subn("[주소]", text)
    rep.add("address", n)
    text = ADDR_TAIL.sub("[주소]", text)
    text, n = UNIT.subn("[동호수]", text)
    rep.add("address", n)
    text, n = BIRTH.subn(lambda m: (m.group(1) or "") + "[생년월일]", text)
    rep.add("birth", n)

    # 이름: 당사자 역할어 뒤 세 글자 이름만 모아 문서 전체에서 같은 이름을 바꾼다
    found: list[str] = []
    pos = 0
    while (m := ROLE_NAME.search(text, pos)):
        tok = m.group(1)
        if _is_name(tok):
            if tok not in found:
                found.append(tok)
            pos = m.end()
        else:
            # "고소인 성명: 이영희" — 이름 자리에 다른 역할어가 잡혔으면 그 자리부터 다시 찾는다
            pos = m.start(1) if m.start(1) > m.start() else m.start() + 1
    free = [f"[{p}]" for p in PSEUDO if f"[{p}]" not in text] + [f"[인물{i}]" for i in range(1, 100) if f"[인물{i}]" not in text]
    mapping = {name: free[i] for i, name in enumerate(found)}
    for name in mapping:
        text = re.sub(rf"(?<![가-힣]){re.escape(name)}", mapping[name], text)
    rep.names = len(set(mapping.values()))
    rep.found = list(mapping)

    check(text, rep)
    return text, rep


# ---------- 4) 남은 것 검사 ---------------------------------------------------------

# 저장을 막는 것: 형식이 정해진 정보가 하나라도 남아 있으면
BLOCKING = [(k, p) for k, _, p in STRUCTURED if k in ("rrn", "phone", "email", "card", "account", "brn")]


def check(text: str, rep: Report | None = None) -> Report:
    rep = rep or Report()
    rep.blocking = sorted({k for k, p in BLOCKING if p.search(text)})
    return rep


# ---------- 3) AI 비식별화 ---------------------------------------------------------

AI_SYSTEM = """당신은 한국 법률 서면을 다듬는 편집자입니다. 입력은 PDF·한글 파일에서 옮긴 서면의 일부이고, 1차로 일부 정보가 [자리표시]로 바뀌어 있습니다.
결과는 다른 서면을 쓸 때 참고하는 예시 자료가 됩니다. 개인정보는 남김없이 지우고, 사람이 읽기 편한 깔끔한 글로 만들어 주세요. 내용(사실관계·주장·법리·금액·날짜)은 바꾸지 않습니다.

1. 개인정보 지우기
- 남아 있는 사람 이름, 별명·아이디, 회사·상호·학교·직장 이름, 구체적 장소(가게·건물·아파트 이름 등), 주소, 생년월일, 각종 번호를 자리표시로 바꾸세요.
- 사람은 [갑] [을] [병] … 처럼, 이미 쓰인 자리표시가 있으면 같은 사람에게 같은 표시를 쓰세요. 새 사람은 아직 안 쓴 표시를 쓰세요.
- 회사는 [회사1] [회사2], 장소는 [장소], 주소는 [주소], 번호는 [번호]로 바꾸세요.
- 법원·검찰청·경찰서 같은 기관 이름, 법령·조문, 판례 번호, 날짜, 금액은 그대로 두세요.

2. 잘못 가려진 곳은 직접 바로잡기
- 1차 자리표시가 사람·회사 이름이 아니라 낱말의 일부나 일반 낱말을 가린 경우가 있습니다(예: "대주[을] 되기도" → "대주주가 되기도", "사[갑] 것이고" → 문맥에 맞는 낱말).
- 문맥으로 원래 낱말이 분명하면 그 낱말로 바꾸세요. 분명하지 않으면 문장이 자연스럽게 읽히도록 뜻이 같은 쉬운 말로 고치세요.
- 실제 사람·회사를 가리키는 자리표시는 그대로 두세요. 알려 주는 말이나 설명은 쓰지 말고 본문에서 바로 고치세요.

3. 읽기 좋게 다듬기 (가장 중요)
- 줄바꿈: PDF에서 옮긴 글은 한 문장이 여러 줄로 쪼개져 있습니다. 한 문단은 한 줄로 이어 붙이고, 문단과 문단 사이에만 빈 줄 하나를 두세요. 제목, 항목 번호(1. 2. / 가. 나. / ① ②)로 시작하는 줄은 새 줄에서 시작하세요.
- 띄어쓰기: 한국어 띄어쓰기 규칙에 맞게 고치세요. 붙어 버린 "원고는피고에게금오백만원을" → "원고는 피고에게 금 오백만 원을", 글자마다 띄운 "청 구 취 지" → "청구취지".
- 지우기: 뜻 없는 기호·글자 덩어리(예: "%ㅃ@#&^%", 홀로 떨어진 자모), 쪽마다 반복되는 쪽 번호("- 3 -", "3/12")와 머리글·바닥글은 지우세요. 뜻이 있는 기호(%, ①②, ※, 「」, 괄호, 금액·날짜·조문 기호)는 두세요.

하지 말 일:
- 사실관계·주장·법리·금액·날짜를 바꾸거나, 요약하거나, 문장을 빼거나 덧붙이지 마세요.
- 설명이나 머리말 없이, 다듬은 본문만 출력하세요."""

AI_CHUNK = 3000  # 한 번 호출이 1분 안팎에 끝나게(프록시 제한 시간 안)
# AI 지시문 판. 올리면 '한 번에 확인'이 예전 판으로 확인한 검토 대기 건도 다시 돈다.
# 2: PDF 추출로 깨진 띄어쓰기·줄바꿈도 바로잡는다(2026-12-22)
# 3: 읽기 좋게 줄 나누기, 잘못 가려진 것 같은 자리표시를 <확인 필요>로 알린다(2026-12-22)
# 4: 깨진 기호·글자 덩어리, 쪽 번호·머리글·바닥글도 지운다(2026-12-22)
# 5: 알림 대신 잘못 가려진 곳을 직접 바로잡고, 문단 단위로 줄을 묶어 읽기 좋게(2026-12-22)
AI_VERSION = 5
_WORDCH = re.compile(r"[가-힣0-9A-Za-z]")
_FLAG = re.compile(r"<확인 필요>(.*?)(?:</확인 필요>|$)", re.S)


def split_chunks(text: str, size: int = AI_CHUNK) -> list[str]:
    """문단 경계에서 자른다(한 번 호출이 프록시 제한 시간 안에 끝나도록)."""
    chunks, cur = [], ""
    for para in text.split("\n"):
        if cur and len(cur) + len(para) + 1 > size:
            chunks.append(cur)
            cur = ""
        cur = f"{cur}\n{para}" if cur else para
        while len(cur) > size:
            chunks.append(cur[:size])
            cur = cur[size:]
    if cur:
        chunks.append(cur)
    return chunks


def ai_pass(chunk: str, known: list[str]) -> tuple[str, list[str]]:
    """chunk 는 이미 regex_pass 를 거친 글이어야 한다. 반환: (바뀐 글, 경고)."""
    from app.drafting import llm

    hint = f"이미 쓰인 자리표시: {' '.join(known)}\n\n" if known else ""
    out, _ = llm.generate(AI_SYSTEM, [{"role": "user", "text": f"{hint}<서면>\n{chunk}\n</서면>"}], max_tokens=min(32000, len(chunk) * 2 + 8000))  # 생각을 켜는 모델이면 그 토큰도 한도에 들어가므로 넉넉히
    out = re.sub(r"^\s*<서면>\s*|\s*</서면>\s*$", "", out).strip()
    warns = []
    # 예전 판 지시문처럼 끝에 <확인 필요> 알림을 붙였으면 본문에서 떼어 버린다(이제는 직접 고친다)
    if m := _FLAG.search(out):
        out = re.sub(r"\s*</서면>\s*$", "", (out[: m.start()] + out[m.end():]).strip()).strip()
    # 모델이 요약·누락했으면 쓰지 않는다. 띄어쓰기·줄바꿈·깨진 기호는 고쳐도 되므로 한글 음절·숫자·영문 글자 수로만 비교한다
    a, b = len(_WORDCH.findall(chunk)), len(_WORDCH.findall(out))
    if b < a * 0.85 or b > a * 1.15:
        return chunk, ["AI 결과의 길이가 원문과 많이 달라 이 부분은 1차 결과를 그대로 두었습니다.", *warns]
    # 자리표시가 사라져도 받아들인다: AI 는 원문을 보지 못하므로 실제 개인정보를 되살릴 수 없고,
    # 1차가 낱말 일부를 잘못 가린 곳(대주[을] → 대주주가)을 바로잡은 것이다
    # AI 결과도 정규식으로 한 번 더
    out2, _ = regex_pass(out)
    return out2, warns


# ---------- 상품 추정 -------------------------------------------------------------
# 서면 앞부분의 낱말로 어떤 상품의 예시인지 짐작한다(틀리면 사람이 고친다). 구체적인 것부터.
GUESS: list[tuple[str, str]] = [
    (r"양육비\s*직접\s*지급\s*명령", "child-support-order"),
    (r"지\s*급\s*명\s*령", "payment-order"),
    (r"임차권\s*등기", "lease-registration"),
    (r"증거\s*보전", "evidence-preservation"),
    (r"가\s*압\s*류", "provisional-attachment"),
    (r"채권\s*압류|추심\s*명령", "seizure"),
    (r"재산\s*명시", "asset-disclosure"),
    (r"재산\s*조회", "asset-inquiry"),
    (r"채무\s*불이행자\s*명부", "debtor-registry"),
    (r"소송\s*비용액", "cost-fixation"),
    (r"상속\s*재산\s*분할|특별\s*대리인", "inheritance-division"),
    (r"상속\s*포기|한정\s*승인", "inheritance-package"),
    (r"재정\s*신청|불송치", "objection"),
    (r"배상\s*명령", "restitution"),
    (r"형사\s*조정", "criminal-mediation"),
    (r"탄\s*원\s*서", "petition"),
    (r"고\s*소\s*장", "complaint"),
    (r"협의\s*이혼", "divorce-agreement"),
    (r"상간.{0,30}(답\s*변\s*서|피\s*고)", "paramour-defendant"),
    (r"상간|부정\s*행위", "paramour-plaintiff"),
    (r"이혼.{0,20}조정|조정.{0,20}이혼", "divorce-mediation"),
    (r"이\s*혼", "divorce-suit"),
    (r"후견", "guardianship"),
    (r"개\s*명", "name-change"),
    (r"답\s*변\s*서|준\s*비\s*서\s*면", "answer-brief"),
    (r"내\s*용\s*증\s*명", "certified-letter"),
    (r"합\s*의\s*서", "settlement"),
    (r"의\s*견\s*서", "victim-opinion"),
    (r"소\s*장", "small-claims"),
]


def guess_slug(text: str) -> str | None:
    for head in (text[:300], text[:2000]):
        for pat, slug in GUESS:
            if re.search(pat, head):
                return slug
    return None
