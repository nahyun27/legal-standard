"""초안의 '시스템 표시'를 실제 값으로 바꾼다 — AI 호출 없이.

AI 는 사건마다 나중에 정해지거나 바뀌는 값(담당 변호사, 작성일, 수임약정 때 받는 의뢰인 생년월일)을
지어내지 않고 아래 표시를 그대로 쓴다. 화면·Word·서면 확정 때 이 모듈이 그 순간의 값으로 바꾸므로,
수임 확정으로 담당 변호사가 정해지면 다시 생성하지 않아도 초안에 이름이 들어간다.
값이 아직 없으면 표시를 그대로 둔다. 서면(Word·인쇄·서면 확정)에서는 blank_out 으로 빈칸이 되고,
관리자 화면은 blanks() 로 '무엇이 비었고 언제 채워지는지'를 따로 보여 준다.
AI 가 문진만으로 정하지 못한 곳에 남기는 [확인 필요: …] 표시도 같은 방식(빈칸 + 설명)으로 다룬다.

[담당변호사 서명] 은 여기서 바꾸지 않는다 — 글자가 아니라 그림이라서 Word(docx.py)와 미리보기가 각자 그린다.
"""

import re
from datetime import datetime

from app.core.config import settings
from app.core.timeutil import KST

LAWYER = "[담당변호사]"
LAWYER_EMAIL = "[담당변호사 이메일]"
SIGN = "[담당변호사 서명]"
DATE = "[작성일]"
CLIENT_BIRTH = "[의뢰인 생년월일]"
FIRM_INFO = "[법무법인 정보]"

TOKENS = (LAWYER_EMAIL, SIGN, LAWYER, DATE, CLIENT_BIRTH, FIRM_INFO)

# AI 가 남기는 '[확인 필요]', '[확인 필요: 관할법원 — …]', '[근거 법령 확인 필요]'
CHECK_RE = re.compile(r"\[([^\[\]\n]*확인\s*필요[^\[\]\n]*)\]")
# 서면에 남길 빈칸(전각 공백 — Word·인쇄에서 사라지지 않는다)
BLANK = "\u3000" * 6


def today() -> str:
    return datetime.now(KST).strftime("%Y. %-m. %-d.")


def birth_text(raw: str | None) -> str | None:
    """수임약정의 '생년월일 또는 사업자등록번호'(자유 입력)를 서면 표기로. 알아볼 수 없으면 적은 그대로."""
    s = (raw or "").strip()
    if not s:
        return None
    d = re.sub(r"\D", "", s)
    if len(d) == 10:  # 사업자등록번호는 10자리, 생년월일은 6·8자리
        return f"사업자등록번호 {d[:3]}-{d[3:5]}-{d[5:]}"
    if len(d) == 8 and d[:2] in ("19", "20"):
        y, m, day = d[:4], int(d[4:6]), int(d[6:])
    elif len(d) == 6:
        yy = int(d[:2])
        y, m, day = str((2000 if yy <= datetime.now(KST).year % 100 else 1900) + yy), int(d[2:4]), int(d[4:])
    else:
        return s
    if not (1 <= m <= 12 and 1 <= day <= 31):
        return s
    return f"{y}. {m}. {day}.생"


def firm_info() -> str:
    tel = ", ".join(x for x in (f"전화: {settings.FIRM_TEL}" if settings.FIRM_TEL else "",
                                 f"팩스: {settings.FIRM_FAX}" if settings.FIRM_FAX else "") if x)
    return " / ".join(x for x in (settings.FIRM_NAME, settings.FIRM_ADDRESS, f"({tel})" if tel else "") if x)


def values(c, lawyer) -> dict[str, str | None]:
    r = getattr(c, "retainer", None) or {}
    return {
        LAWYER: getattr(lawyer, "name", None) or None,
        LAWYER_EMAIL: getattr(lawyer, "email", None) or None,
        DATE: today(),
        CLIENT_BIRTH: birth_text(r.get("birth")),
        FIRM_INFO: firm_info(),
    }


def fill(text: str, c, lawyer) -> str:
    if not text or "[" not in text:
        return text
    for token, value in values(c, lawyer).items():
        if value:
            text = text.replace(token, value)
    return text


def _check_label(inner: str) -> str:
    """'확인 필요: 관할법원 — …' → '관할법원 — …'. 콜론이 없으면 표시 글자 그대로."""
    parts = re.split(r"[:：]", inner, maxsplit=1)
    return (parts[1].strip() if len(parts) == 2 else "") or inner.strip()


def blanks(text: str, c, lawyer) -> list[dict]:
    """fill 뒤에도 남은 빈칸 — mark(본문에 있는 그대로의 표시), label(무엇), why(언제·어떻게 채워지는지), auto(저절로 채워지는지)."""
    if not text or "[" not in text:
        return []
    why = {
        LAWYER: "수임을 확정하면 담당 변호사 이름이 자동으로 들어갑니다." if lawyer is None
        else "담당 변호사 계정에 이름이 없습니다.",
        LAWYER_EMAIL: "수임을 확정하면 담당 변호사 이메일이 자동으로 들어갑니다." if lawyer is None
        else "담당 변호사 계정에 등록된 이메일이 없습니다. 계정에 이메일이 등록되면 자동으로 들어갑니다.",
        CLIENT_BIRTH: "의뢰인이 수임약정에 서명할 때 적는 생년월일(회사는 사업자등록번호)이 자동으로 들어갑니다.",
        DATE: "작성일이 자동으로 들어갑니다.",
        FIRM_INFO: "법인 주소·연락처가 자동으로 들어갑니다.",
    }
    out: list[dict] = []
    for token in (LAWYER, LAWYER_EMAIL, CLIENT_BIRTH, DATE, FIRM_INFO):
        if token in text:
            out.append({"mark": token, "label": token[1:-1], "why": why[token], "auto": True})
    seen: set[str] = set()
    for m in CHECK_RE.finditer(text):
        if m.group(0) in seen:
            continue
        seen.add(m.group(0))
        label = _check_label(m.group(1))
        out.append({"mark": m.group(0), "label": "확인 필요" if label.replace(" ", "") == "확인필요" else label,
                    "why": "문진·자료만으로는 정하지 못한 곳입니다. 확인해서 직접 채워 주세요.", "auto": False})
    return out


def blank_out(text: str) -> str:
    """서면에 나가는 글에서 아직 비어 있는 표시를 빈칸으로. [담당변호사 서명]은 그림 자리라 그대로 둔다."""
    if not text or "[" not in text:
        return text
    for token in (LAWYER_EMAIL, LAWYER, DATE, CLIENT_BIRTH, FIRM_INFO):
        text = text.replace(token, BLANK)
    return CHECK_RE.sub(BLANK, text)


def lawyer_of(db, c):
    from app.models.user import User

    return db.get(User, c.lawyer_id) if getattr(c, "lawyer_id", None) else None
