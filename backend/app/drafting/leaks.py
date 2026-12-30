"""초안에 예시 서면의 고유 정보가 섞여 들어왔는지 검사한다(AI 호출 없음 — 글자 비교만).

예시 서면은 비식별화를 거쳤지만 놓친 이름·주소·번호가 남아 있을 수 있고, 모델이 그것을 이번 사건 초안에
옮겨 쓸 수 있다(다른 의뢰인 정보가 섞이는 사고). 그래서 초안에 나온 낱말 중
"참고한 예시 서면에는 있고, 이번 사건 입력(사건 정보·문진·경위·추가 지시·서면 지침)에는 없는" 이름·주소·번호·날짜·금액을 찾아 경고한다.
경고만 하고 막지는 않는다 — 판단은 담당 변호사가 한다.
"""

import re

from app.drafting import deidentify as de

_DATE = re.compile(r"(?<!\d)((?:19|20)\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})(?!\d)")
_NUM = re.compile(r"(?<!\d)\d[\d,.\-]{3,}\d(?!\d)")


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s)


def _dates(text: str) -> set[tuple[int, int, int]]:
    return {(int(y), int(m), int(d)) for y, m, d in _DATE.findall(text)}


_UNIT = {"억": 10**8, "천만": 10**7, "백만": 10**6, "십만": 10**5, "만": 10**4, "천": 10**3}
# '2,000만 원', '3천만원', '1억 5,000만 원', '1.5억' 같은 한글 단위 금액
_WON = re.compile(r"(?<![\d.,])((?:\d[\d,]*(?:\.\d+)?\s*(?:억|천만|백만|십만|만|천)\s*)+)(\d[\d,]*)?(?=\s*원|\s|$|[^\d가-힣])")
_WON_PART = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(억|천만|백만|십만|만|천)")


def _won(text: str) -> set[str]:
    """한글 단위 금액을 숫자로 — 문진에 '2,000만 원'으로 적고 초안에 '20,000,000원'으로 쓴 것을 같은 금액으로 본다."""
    out = set()
    for m in _WON.finditer(text):
        total = sum(float(n.replace(",", "")) * _UNIT[u] for n, u in _WON_PART.findall(m.group(1)))
        if m.group(2):
            total += int(m.group(2).replace(",", ""))
        if total >= 10_000 and total == int(total):
            out.add(str(int(total)))
    return out


def _numbers(text: str) -> set[str]:
    return {d for d in (re.sub(r"\D", "", m) for m in _NUM.findall(text)) if len(d) >= 5} | _won(text)


def candidates(exemplar: str) -> dict[str, str]:
    """예시 서면에서 '사건마다 다른' 정보로 보이는 낱말 → 종류."""
    out: dict[str, str] = {}
    _, rep = de.regex_pass(exemplar)  # 지금 규칙으로 다시 돌리면 잡히는 이름(예전에 놓친 것)
    for n in rep.found:
        out.setdefault(n, "이름")
    for n in de.check(exemplar).suspects:  # 이름일 수 있는 낱말
        out.setdefault(n, "이름")
    for kind, pats in (("주소", (de.ADDRESS, de.ROAD_ADDR, de.UNIT, de.PLATE)), ("회사", (de.COMPANY_PRE, de.COMPANY_POST)),
                       ("번호", tuple(p for _, _, p in de.STRUCTURED))):
        for pat in pats:
            for m in pat.finditer(exemplar):
                tok = m.group(0).strip(" ,.")
                if "[" not in tok and len(_squash(tok)) >= 4:
                    out.setdefault(tok, kind)
    return out


def _in(tok: str, text: str, squashed: str) -> bool:
    if re.search(r"[A-Za-z]", tok):
        pat = r"[ \t]+".join(map(re.escape, tok.split()))
        return re.search(rf"(?<![A-Za-z]){pat}(?![A-Za-z])", text, re.IGNORECASE) is not None
    if re.fullmatch(r"[가-힣]{2,4}", tok):
        return re.search(r"(?<![가-힣])" + r"\s?".join(map(re.escape, tok)), text) is not None
    return _squash(tok) in squashed


def find(draft: str, exemplars: list[str], known: str) -> list[dict]:
    """초안에 섞여 들어온 것으로 보이는 낱말 목록 [{kind, text}] (최대 30개)."""
    if not draft or not exemplars:
        return []
    d_sq, k_sq = _squash(draft), _squash(known)
    found: dict[str, str] = {}
    for ex in exemplars:
        for tok, kind in candidates(ex).items():
            if tok not in found and _in(tok, draft, d_sq) and not _in(tok, known, k_sq):
                found[tok] = kind
        # 날짜·5자리 이상 숫자(금액·번호)는 모양을 맞춰 비교한다
        for y, m, d in _dates(ex) & _dates(draft) - _dates(known):
            found.setdefault(f"{y}. {m}. {d}.", "날짜")
        shown = {re.sub(r"\D", "", m): m for m in _NUM.findall(draft)}  # 초안에 쓰인 모양 그대로 보여 준다
        for n in _numbers(ex) & _numbers(draft) - _numbers(known):
            found.setdefault(shown.get(n, n), "숫자")
    return [{"kind": k, "text": t} for t, k in list(found.items())[:30]]
