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

ROLES = (
    "원고|피고|채권자|채무자|고소인|피고소인|고발인|피고발인|신청인|피신청인|청구인|피청구인|항고인|상대방|"
    "임대인|임차인|대주|차주|대여인|차용인|매도인|매수인|발신인|수신인|성명|이름|대표이사|대표자|대표|"
    "피해자|가해자|피의자|피고인|증인|참고인|소외|망|배우자|남편|아내|처|부친|모친|아버지|어머니|아들|딸|사건본인|미성년자|"
    "담당자|직원|사장|팀장|과장|대리|부장|이사|실장"
)
# 뒤에 평범한 낱말도 자주 오는 역할어(친구 사이, 변호사 선임, 집주인 연락). 세 글자 이름 + 분명한 경계일 때만 이름으로 본다
LOOSE_ROLES = (
    "귀하|본인|의뢰인|목격자|보증인|연대보증인|예금주|수취인|세입자|집주인|건물주|작성자|신고인|진정인|피진정인|"
    "대리인|법정대리인|소송대리인|변호사|담당변호사|법무사|친구|지인|동생|누나|언니|오빠"
)
NAME = r"[가-힣]{2,4}?"  # 짧은 쪽부터 — "이영희의"에서 조사를 이름으로 먹지 않게
# 이름 뒤에 올 수 있는 것: 공백·문장부호·조사·호칭
_AFTER = r"(?=$|[\s,.)\]（(:;·」』\"']|씨|님|은|는|이|가|을|를|의|에게|에|과|와|도|로|으로|께|측)"
# 긴 역할어부터 맞춰야 "피고소인"이 "피고 + 소인"으로 잘리지 않는다
# 서면 머리에서는 "수 신 인 : 김 철 수"처럼 글자 사이를 띄우는 일이 많아 역할어·이름 모두 띄어 쓴 꼴도 받는다
def _roles_re(roles: str) -> str:
    return "|".join("[ \t]?".join(r) for r in sorted(roles.split("|"), key=len, reverse=True))


_SPACED_NAME = r"[가-힣](?:[ \t][가-힣]){1,3}(?![ \t]?[가-힣])"
_SPACED_NAME3 = r"[가-힣][ \t][가-힣][ \t][가-힣](?![ \t]?[가-힣])"
_AFTER_STRICT = r"(?=$|[\s,.)\]（(:;·」』\"']|씨|님|(?:은|는|이|가|을|를|과|와|도|의|에게|이가|이는|이를)\s|으?로부터)"
ROLE_NAME = re.compile(rf"(?<![가-힣])(?:{_roles_re(ROLES)})[ \t]*(?:\d{{1,2}}[ \t]*[.)]?[ \t]*)?[:：]?\s*[(（]?\s*({NAME}{_AFTER}|{_SPACED_NAME})")
ROLE_NAME_LOOSE = re.compile(rf"(?<![가-힣])(?:{_roles_re(LOOSE_ROLES)})[ \t]*[:：]?[ \t]*[(（]?[ \t]*([가-힣]{{3}}{_AFTER_STRICT}|{_SPACED_NAME3})")
# "홍길동(800101-…)", "홍길동 씨"
NAME_PAREN = re.compile(rf"(?<![가-힣])({NAME})\s*\((?:\[주민등록번호\]|\d{{6}}|[가-힣]*생)")
# 사람 나열 "1. [을](…)2. 박영희" — 앞 사람 뒤 괄호·자리표시에 바로 이어지는 번호 다음 이름
LIST_NAME = re.compile(rf"[)\]）,][ \t]*\d{{1,2}}[ \t]*[.)][ \t]*([가-힣]{{3}}(?=$|[\s,(（]|씨|님)|{_SPACED_NAME3})")
NAME_SSI = re.compile(rf"(?<![가-힣])({NAME})\s?씨(?![가-힣])")

# 이름처럼 잡혀도 이름이 아닌 흔한 낱말
NOT_NAME = set(
    "주장 대리인 소송대리인 본인 측 회사 법인 등 사이 사이에 명의 소유 소유자 주소 주소지 이유 사실 진술 "
    "청구 청구인 답변 의견 변경 확인 제출 사건 내용 일체 전부 일부 각자 공동 연대 모두 자신 당사자 다른 "
    "이에 대하여 대한 관한 사이의 상호 앞 귀하 귀중 날인 서명 인 이하 위 아래 동 동인 그 이 저 각 "
    "주식회사 유한회사 대표이사 대표 원고 피고 채권자 채무자 신청인 피신청인 고소인 피고소인 상대방 "
    "피해자 피의자 피고인 증인 소인 고소 고발 부동산 계약 금원 금액 차용 대여 변제 이행 지급 반환 소송 재판 법원 검찰 경찰 "
    "변호사 법무사 법무법인 법률사무소 담당 담당변호사 회사원 직업 연락처 전화 전화번호 휴대전화 생년월일 등록기준지 본적 "
    "주민등록번호 사무소 소재지 무직 자영업 학생 주부 공무원 상호 명칭 기재 별지 목록 표시 성별 남 여 나이 만 귀하께서 께서".split()
)
SURNAMES = set(
    "김 이 박 최 정 강 조 윤 장 임 한 오 서 신 권 황 안 송 류 유 전 홍 고 문 양 손 배 백 허 남 심 노 하 곽 성 차 주 우 구 민 진 "
    "지 엄 채 원 천 방 공 현 함 변 염 여 추 도 소 석 선 설 마 길 연 위 표 명 기 반 라 왕 금 옥 육 인 맹 제 모 탁 국 어 은 편 용 예 경 봉 사 부 황보 남궁 제갈 선우 독고".split()
)
PSEUDO = ["갑", "을", "병", "정", "무", "기", "경", "신", "임", "계"]

# ---- 영어(로마자) 이름 ----
# "원고 John Smith", "피고 HONG GILDONG", "홍길동(Hong Gil-dong)", "Mr. Smith", "Smith 씨"
_LW = r"[A-Z][a-z'’]+(?:-[A-Za-z][a-z'’]+)?"       # John, Gil-dong, O'Neil
_LU = r"[A-Z]{2,}(?:-[A-Z]{2,})?"                    # HONG, GIL-DONG
LATIN_NAME = rf"(?:{_LW}(?:[ \t]+{_LW}){{0,3}}|{_LU}(?:[ \t]+{_LU}){{1,3}})(?![A-Za-z])"
ROLE_LATIN = re.compile(rf"(?<![가-힣])(?:{_roles_re(ROLES + '|' + LOOSE_ROLES)})[ \t]*[:：]?[ \t]*[(（]?[ \t]*(?:(?:Mr|Ms|Mrs|Miss|Dr)\.?[ \t]+)?({LATIN_NAME})")
HONORIFIC_LATIN = re.compile(rf"(?<![A-Za-z])(?:Mr|Ms|Mrs|Miss|Dr)\.?[ \t]+({LATIN_NAME})")
LATIN_SSI = re.compile(rf"(?<![A-Za-z])({LATIN_NAME})[ \t]?(?:씨|님)")
# 한글 이름 바로 뒤 괄호 속 로마자: 같은 사람으로 본다
PAREN_LATIN = re.compile(rf"(?<![가-힣])({NAME})[ \t]*[(（][ \t]*({LATIN_NAME})[ \t]*[,)）]")
PH_PAREN_LATIN = re.compile(rf"(\[(?:갑|을|병|정|무|기|경|신|임|계|인물\d+)\])[ \t]*[(（][ \t]*({LATIN_NAME})[ \t]*[,)）]")
# 이름이 아닌 흔한 영문(기관·약어·서식 낱말)
NOT_LATIN = {"PDF", "HWP", "DOCX", "Inc", "Co", "Ltd", "Corp", "LLC", "Korea", "Seoul", "Bank", "Email", "Tel", "Fax", "No", "Date",
             "Page", "Re", "To", "From", "Dear", "Attn", "Plaintiff", "Defendant", "Court", "Case", "Total", "Amount", "Note"}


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


_ROLE_WORDS = set(ROLES.split("|")) | set(LOOSE_ROLES.split("|"))


def _is_name(token: str) -> bool:
    if token in NOT_NAME or token in _ROLE_WORDS or len(token) < 2:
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
    text, n = ROAD_ADDR.subn("[주소]", text)
    rep.add("address", n)
    text = ADDR_TAIL.sub("[주소]", text)
    text, n = UNIT.subn("[동호수]", text)
    rep.add("address", n)
    text, n = PLATE.subn("[차량번호]", text)
    rep.add("plate", n)
    text, n = BIRTH.subn(lambda m: (m.group(1) or "") + "[생년월일]", text)
    rep.add("birth", n)

    # 회사명: 같은 회사는 같은 표시로
    companies: dict[str, str] = {}

    def _co(m: re.Match) -> str:
        key = re.sub(r"\s|주식회사|유한회사|합자회사|합명회사|법무법인|법률사무소|\(주\)|㈜|\(유\)", "", m.group(0))
        if key not in companies:
            companies[key] = f"[회사{len(companies) + 1}]"
        return companies[key]

    text = COMPANY_PRE.sub(_co, text)
    text = COMPANY_POST.sub(_co, text)
    rep.companies = len(companies)

    # 이름: 역할 표시가 붙은 이름을 먼저 모으고, 문서 전체에서 같은 이름을 모두 바꾼다
    found: list[str] = []
    spans: list[tuple[int, int, str]] = []  # "신 청 인한 소 라"처럼 앞 글자에 붙은 이름은 찾은 자리를 직접 바꾼다
    for pat in (ROLE_NAME, ROLE_NAME_LOOSE, LIST_NAME, NAME_PAREN, NAME_SSI):
        pos = 0
        while (m := pat.search(text, pos)):
            tok = re.sub(r"[ \t]", "", m.group(1))
            # 느슨한 역할어 뒤 "소유의", "사이가"처럼 조사로 끝나는 낱말은 이름이 아니다
            loose_bad = pat in (ROLE_NAME_LOOSE, LIST_NAME) and (tok[-1] in _NOT_NAME_END or tok[:2] in NOT_NAME)
            if _is_name(tok) and not loose_bad:
                if tok not in found:
                    found.append(tok)
                spans.append((m.start(1), m.end(1), tok))
                pos = m.end()
            else:
                # "고소인 성명: 이영희" — 이름 자리에 다른 역할어가 잡혔으면 그 자리부터 다시 찾는다
                pos = m.start(1) if m.start(1) > m.start() else m.start() + 1
    # 영어 이름: 한글 이름 옆 괄호 속 로마자는 같은 사람으로 묶는다
    alias: dict[str, str] = {}
    for m in PAREN_LATIN.finditer(text):
        han, lat = re.sub(r"[ \t]", "", m.group(1)), m.group(2).strip()
        if _is_name(han) and lat not in NOT_LATIN:
            if han not in found:
                found.append(han)
            alias[lat] = han
    ph_alias: dict[str, str] = {}  # 이미 자리표시가 된 사람 옆 괄호 속 로마자
    for m in PH_PAREN_LATIN.finditer(text):
        lat = re.sub(r"[ \t]+", " ", m.group(2).strip())
        if lat not in NOT_LATIN:
            ph_alias[lat] = m.group(1)
    for pat in (ROLE_LATIN, HONORIFIC_LATIN, LATIN_SSI):
        for m in pat.finditer(text):
            lat = re.sub(r"[ \t]+", " ", m.group(1).strip())
            if lat in NOT_LATIN or lat in alias or lat in ph_alias or lat in found or len(lat) < 3:
                continue
            found.append(lat)
    # 긴 이름부터 바꿔야 "김철수"가 "김철"보다 먼저 처리된다
    # 이미 글에 있는 가명(예: AI 결과를 다시 검사할 때)은 건너뛴다
    free = [f"[{p}]" for p in PSEUDO if f"[{p}]" not in text] + [f"[인물{i}]" for i in range(1, 100) if f"[인물{i}]" not in text]
    mapping = {name: free[i] for i, name in enumerate(found)}
    mapping.update({lat: mapping[han] for lat, han in alias.items()})
    mapping.update(ph_alias)
    # 로마자 이름은 4글자 이상인 조각도 같은 사람으로("Park Daniel Kim" → "Daniel")
    for name, ph in list(mapping.items()):
        if " " in name and re.search(r"[A-Za-z]", name):
            for part in name.split(" "):
                if len(part) >= 4 and part not in NOT_LATIN and part not in mapping:
                    mapping[part] = ph
    for a, b, tok in sorted(spans, reverse=True):
        if text[a:b].replace(" ", "").replace("\t", "") == tok and tok in mapping:
            text = text[:a] + mapping[tok] + text[b:]
    for name in sorted(mapping, key=len, reverse=True):
        if re.search(r"[A-Za-z]", name):
            # 로마자 이름은 대소문자 무시, 띄어쓰기 차이 허용, 영문 낱말 경계에서만
            pat = r"[ \t]+".join(map(re.escape, name.split(" ")))
            text = re.sub(rf"(?<![A-Za-z]){pat}(?![A-Za-z])", mapping[name], text, flags=re.IGNORECASE)
            continue
        spaced = "[ \t]?".join(map(re.escape, name))  # "김철수"와 "김 철 수"를 함께
        text = re.sub(rf"(?<![가-힣]){spaced}", mapping[name], text)
    rep.names = len(set(mapping.values()))
    rep.found = list(mapping)

    check(text, rep)
    return text, rep


# ---------- 4) 남은 것 검사 ---------------------------------------------------------

# 저장을 막는 것: 형식이 정해진 정보가 하나라도 남아 있으면
BLOCKING = [(k, p) for k, _, p in STRUCTURED if k in ("rrn", "phone", "email", "card", "account", "brn")]
# 경고만: 성씨로 시작하는 2~3글자 + 조사·호칭 (오탐이 많아 사람이 본다)
SUSPECT = re.compile(rf"(?<![가-힣\[])([가-힣]{{2,3}})(?=씨|님|에게|은\s|는\s|이가|이는|이를|와\s|과\s)")
MASKED_NAME = re.compile(r"(?<![가-힣])([가-힣])(?:[OoＯ○◯0*]{1,2}|모)(?![가-힣])")


_NOT_NAME_END = set("다하에터과와서라도를을은는이가의로관원장자인님들적권금액산차비료법률등측분명건회물품히게며면던든")


def check(text: str, rep: Report | None = None) -> Report:
    rep = rep or Report()
    rep.blocking = sorted({k for k, p in BLOCKING if p.search(text)})
    sus: list[str] = []
    for m in SUSPECT.finditer(text):
        tok = m.group(1)
        # 세 글자 이름만 본다. "하였다·지정하·이유에·조사관·신청서"처럼 끝 글자가 어미·조사·직함·서류인 것은 뺀다
        if len(tok) == 3 and tok[-1] not in _NOT_NAME_END and _is_name(tok) and tok not in sus and tok not in NOT_NAME:
            sus.append(tok)
    # 영어 이름처럼 보이는 것(대문자로 시작하는 낱말 2~3개, 또는 대문자 낱말 2~3개) — 경고만
    for m in re.finditer(rf"(?<![A-Za-z\[])((?:{_LW}[ \t]+){{1,2}}{_LW}|(?:{_LU}[ \t]+){{1,2}}{_LU})(?![A-Za-z])", text):
        tok = m.group(1)
        if tok not in sus and not any(w in NOT_LATIN for w in tok.split()):
            sus.append(tok)
    rep.suspects = sus[:30]
    return rep


# ---------- 3) AI 비식별화 ---------------------------------------------------------

AI_SYSTEM = """당신은 한국 법률 서면의 개인정보를 지우는 편집자입니다. 입력은 PDF·한글 파일에서 옮긴 서면의 일부이고, 1차로 일부 정보가 [자리표시]로 바뀌어 있습니다.

원칙: 개인정보만 지우고 내용은 바꾸지 않습니다. 다만 읽기 좋게 띄어쓰기와 줄바꿈을 정리하고, 깨진 글자와 쪽 번호 같은 군더더기는 지웁니다.

해야 할 일:
1. 개인정보 지우기
- 남아 있는 사람 이름, 별명·아이디, 회사·상호·학교·직장 이름, 구체적 장소(가게·건물·아파트 이름 등), 주소, 생년월일, 각종 번호를 자리표시로 바꾸세요.
- 사람은 [갑] [을] [병] … 처럼, 이미 쓰인 자리표시가 있으면 같은 사람에게 같은 표시를 쓰세요. 새 사람은 아직 안 쓴 표시를 쓰세요.
- 회사는 [회사1] [회사2], 장소는 [장소], 주소는 [주소], 번호는 [번호]로 바꾸세요.
- 법원·검찰청·경찰서 같은 기관 이름, 법령·조문, 판례 번호, 날짜, 금액은 그대로 두세요.
2. 읽기 좋게 띄어쓰기·줄바꿈 정리
- 글자마다 띄운 "청 구 취 지" → "청구취지", 붙어 버린 "원고는피고에게" → "원고는 피고에게"처럼 띄어쓰기를 자연스럽게 고치세요.
- 문장 중간에서 끊긴 줄은 한 줄로 이어 붙이세요.
- 한 줄에 뭉친 항목(1. 2. / 가. 나. 등)과 문단은 줄을 나누고, 제목·항목 앞과 문단 사이의 줄바꿈은 살리세요.
3. 깨진 글자·군더더기 지우기 (예시 서면으로 참고할 내용만 남깁니다)
- 파일에서 글을 옮기며 생긴 뜻 없는 기호·글자 덩어리(예: "%ㅃ@#&^%", 홀로 떨어진 자모)는 지우세요.
- 쪽마다 반복되는 쪽 번호("- 3 -", "3/12")와 머리글·바닥글은 지우세요.
- 뜻이 있는 기호(%, ①②, ※, ·, 「」, 괄호, 금액·날짜·조문의 기호)와 항목 기호(가. 나. ㄱ.)는 그대로 두세요.
4. 잘못 가려진 것 알리기
- 1차 자리표시 중 문맥상 개인정보가 아닌 말(법률 용어, 일반 낱말, 기관 이름 등)을 가린 것 같은 곳이 있으면, 자리표시는 그대로 두고 본문 맨 끝에 아래 형식으로 적으세요. 없으면 아무것도 덧붙이지 마세요.
<확인 필요>
- [자리표시]: "앞뒤 문장 일부" — 개인정보가 아닌 것 같은 이유 한 줄
</확인 필요>

하지 말 일:
- 띄어쓰기·줄바꿈 정리와 깨진 글자·쪽 번호 지우기 말고는 낱말·맞춤법·문장·순서·문체를 바꾸지 마세요. 요약하거나 빼거나 덧붙이지 마세요.
- 자리표시를 원래 말로 되돌리거나 짐작해서 채우지 마세요.
- 설명이나 머리말 없이 본문(필요하면 끝에 <확인 필요>)만 출력하세요."""

AI_CHUNK = 5000
# AI 지시문 판. 올리면 '한 번에 확인'이 예전 판으로 확인한 검토 대기 건도 다시 돈다.
# 2: PDF 추출로 깨진 띄어쓰기·줄바꿈도 바로잡는다(2026-12-22)
# 3: 읽기 좋게 줄 나누기, 잘못 가려진 것 같은 자리표시를 <확인 필요>로 알린다(2026-12-22)
# 4: 깨진 기호·글자 덩어리, 쪽 번호·머리글·바닥글도 지운다(2026-12-22)
AI_VERSION = 4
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
    # 끝에 붙은 '잘못 가려진 것 같은 곳'은 본문에서 떼어 경고로 옮긴다
    if m := _FLAG.search(out):
        flags = [ln.strip().lstrip("-• ").strip() for ln in m.group(1).splitlines()]
        warns += [f"개인정보가 아닌데 가려졌을 수 있음 — {f[:200]}" for f in flags if f][:10]
        out = (out[: m.start()] + out[m.end():]).strip()
        out = re.sub(r"\s*</서면>\s*$", "", out).strip()
    # 모델이 요약·누락했으면 쓰지 않는다. 띄어쓰기·줄바꿈·깨진 기호는 고쳐도 되므로 한글 음절·숫자·영문 글자 수로만 비교한다
    a, b = len(_WORDCH.findall(chunk)), len(_WORDCH.findall(out))
    if b < a * 0.85 or b > a * 1.15:
        return chunk, ["AI 결과의 길이가 원문과 많이 달라 이 부분은 1차 결과를 그대로 두었습니다.", *warns]
    # 1차에서 넣은 자리표시가 사라졌으면 쓰지 않는다
    before = set(re.findall(r"\[[^\]\n]{1,12}\]", chunk))
    after = set(re.findall(r"\[[^\]\n]{1,12}\]", out))
    if not before <= after:
        return chunk, ["AI 결과에서 1차 자리표시 일부가 사라져 이 부분은 1차 결과를 그대로 두었습니다.", *warns]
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
