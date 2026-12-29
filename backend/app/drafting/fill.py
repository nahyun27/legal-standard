"""초안의 '시스템 표시'를 실제 값으로 바꾼다 — AI 호출 없이.

AI 는 사건마다 나중에 정해지거나 바뀌는 값(담당 변호사, 작성일, 수임약정 때 받는 의뢰인 생년월일)을
지어내지 않고 아래 표시를 그대로 쓴다. 화면·Word·서면 확정 때 이 모듈이 그 순간의 값으로 바꾸므로,
수임 확정으로 담당 변호사가 정해지면 다시 생성하지 않아도 초안에 이름이 들어간다.
값이 아직 없으면 표시를 그대로 둔다(무엇이 비었는지 보이게).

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


def lawyer_of(db, c):
    from app.models.user import User

    return db.get(User, c.lawyer_id) if getattr(c, "lawyer_id", None) else None
