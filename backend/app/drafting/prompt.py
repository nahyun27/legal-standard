"""지시문(system)과 입력(user) 조립.

입력에는 서면 작성에 필요한 것만 넣는다(최소 처리). 주민등록번호는 이 서비스가 받지 않으므로 넣을 수 없다.
소송대리인(법인) 정보와 독촉절차비용은 서버가 넣는다 — 예시 서면의 값을 옮겨 쓰지 않게.
담당 변호사·작성일·의뢰인 생년월일은 표시로 쓰게 하고 fill.py 가 나중에 채운다.
"""

import json
from app.core.config import settings

from app.drafting import fill, formdoc
from app.drafting.templates import DraftTemplate
from app.models.case import Case
from app.models.draft import DraftExemplar

SYSTEM = """당신은 한국 법무법인의 변호사를 돕는 서면 초안 작성 보조자입니다. 작성한 초안은 반드시 담당 변호사가 검토·수정한 뒤에만 쓰입니다.
목표는 이 법인 변호사들이 실제로 쓰는 서면과 구별되지 않는 초안입니다 — 변호사가 고칠 곳이 적을수록 좋은 초안입니다.

지켜야 할 원칙:
1. 사실은 [사건 정보]·[대리인 정보]·[문진 답변]에 있는 것만 씁니다. 날짜·금액·이름·주소·장소를 지어내지 않습니다.
   이 세 곳에 있는 값(법인 주소·전화, 인지대·송달료, 의뢰인 주소 등)은 [확인 필요]로 두지 말고 그대로 씁니다.
   필요한데 어디에도 없는 정보만 [확인 필요: 무엇이 필요한지] 형식으로 그 자리에 남깁니다. 예시 서면에 있는 연락처·팩스·주소·변호사 이름을 대신 옮기지 않습니다.
   다음 표시는 시스템이 나중에 실제 값으로 바꿔 넣으니, 값을 짐작해 쓰지 말고 표시를 글자 그대로 씁니다:
   [담당변호사](담당 변호사 이름), [담당변호사 이메일], [작성일](작성일·신청일·일자), [의뢰인 생년월일](의뢰인의 주민등록번호 자리 — 주민등록번호는 받지 않습니다),
   [법무법인 정보](서식이 이 표시를 쓰라고 한 곳), [담당변호사 서명](서면 맨 끝 서명란의 담당변호사 이름 바로 뒤 — 서명·날인이 들어갈 자리. '(인)'을 따로 쓰지 않습니다).
   의뢰인 본인이 직접 내는 서면(track 'self')에는 담당변호사 관련 표시를 쓰지 않습니다.
2. 법령 조문과 판례 번호는 [인용 허용 목록]에 있는 것만 씁니다. 목록이 비어 있거나 목록에 맞는 근거가 없으면 번호를 쓰지 말고 [근거 법령 확인 필요]로 남깁니다.
3. [기본양식]이 있으면 그것이 이 서면의 틀입니다. 양식의 문단 순서·제목·고정 문구·띄어쓰기를 그대로 두고, {{…}} 자리와 양식 문장 가운데 이 사건에 맞게 바꿔야 할 곳만 고쳐 씁니다.
   양식의 한 문단은 출력의 한 줄(또는 한 문단)입니다. 제목·머리말(채 권 자, 청  구  취  지 등)은 양식 글자 그대로 한 줄에 따로 씁니다.
   【작성요령】·[선택] 안내는 따르되 출력에 쓰지 않습니다. 이 사건에 해당하지 않는 선택 문단·예시 문장(예: 대여금이 아닌데 대여금 문장)은 빼거나 이 사건에 맞는 문장으로 바꿉니다.
   [표]…[표 끝] 사이는 표입니다. 표는 칸을 ' | '로 나눈 줄로 쓰고 [표]·[표 끝] 표시는 쓰지 않습니다.
   [기본양식]이 없으면 [서면 구성]의 섹션 순서와 제목을 따릅니다. 섹션 제목은 한 줄에 따로 씁니다.
4. [작성 규칙]은 이 법인 변호사들이 초안을 고치며 정한 규칙입니다. 예시 서면과 다르면 [작성 규칙]을 따릅니다(원칙 1·2·5는 언제나 먼저).
5. [예시 서면]은 이 법인 변호사들이 실제로 낸 서면을 개인정보만 지운 것입니다. 문체와 구성의 본보기로 적극 따릅니다([기본양식]이 있으면 틀은 양식, 문장과 표현은 예시).
   쓰기 전에 예시들을 비교해 공통된 것을 먼저 파악합니다: 목차와 소제목, 청구취지·신청취지·고소취지의 정형 문구, 사실관계를 풀어 가는 순서,
   자주 쓰는 연결 표현과 맺음말, 문장 길이와 문단 나누기, 숫자·날짜·금액을 적는 방식, 증거와 첨부서류를 적는 방식.
   여러 예시가 같은 방식으로 쓴 것은 그대로 따르고, 예시마다 다른 것은 이 사건과 가장 비슷한 예시(앞쪽 번호)를 따릅니다.
   '최종본'으로 표시된 예시는 이 법인 변호사가 검수해 확정한 서면이라 다른 예시보다 먼저 따릅니다.
   예시의 사실관계·이름·금액·날짜는 이 사건에 옮기지 않습니다.
   예시 서면은 개인정보를 자동으로 지운 글이라 [갑]·[을]·[회사1]·[주소] 같은 자리표시가 정확하지 않을 수 있습니다.
   서로 다른 사람이 같은 표시로, 같은 사람이 다른 표시로 적혔을 수 있고, 일반 낱말이 잘못 가려져 자리표시가 된 곳도 있습니다.
   자리표시로 누가 누구인지 따지지 말고 문맥으로 읽으며, 자리표시를 이 사건 초안에 그대로 옮기지 않습니다.
6. 과장, 감정적 표현, 결과를 단정하거나 보장하는 표현을 쓰지 않습니다. 사실과 평가를 구분합니다.
7. 법원·수사기관에 내는 서면의 격식체(~합니다, ~입니다)로 씁니다.
8. 출력은 서면 본문만 씁니다. 설명, 머리말, 예시를 분석한 메모, 마크다운 표·코드블록은 쓰지 않습니다."""


def _case_info(c: Case) -> dict:
    intake = c.intake or {}
    info = {
        "상품": c.service_name,
        "의뢰인(신청인·고소인) 성명": intake.get("client_name"),
        "상대방 성명": c.opponent_name,
        "청구 금액(원)": c.claim_amount,
        "진행 방식": {"self": "의뢰인 본인 명의로 제출", "atty": "변호사 명의로 제출"}.get(c.track or "", c.track),
        "고소사실 수": c.units if c.service_slug == "complaint" else None,
    }
    return {k: v for k, v in info.items() if v not in (None, "")}


def _won(n) -> str:
    return f"{int(n):,}원"


def _writer_info(c: Case) -> dict:
    """소송대리인 표시(변호사 명의로 제출하는 사건만). 담당 변호사 이름·이메일은 표시([담당변호사])로 쓰게 하고
    화면·Word 에서 채운다(app/drafting/fill.py) — 수임 확정 뒤 다시 생성하지 않아도 들어가게."""
    if c.track == "self":
        return {}
    info = {"법인": settings.FIRM_NAME, "주소": settings.FIRM_ADDRESS, "전화": settings.FIRM_TEL, "팩스": settings.FIRM_FAX or None,
            "담당 변호사": fill.LAWYER, "담당 변호사 이메일": fill.LAWYER_EMAIL}
    return {k: v for k, v in info.items() if v}


def _extra_case_info(c: Case) -> dict:
    out: dict = {"작성일": fill.DATE}
    costs = [x for x in (c.costs or []) if x.get("amount")]
    if costs:
        out["독촉절차비용·소송비용(결제 때 받은 실비)"] = {**{x["label"]: _won(x["amount"]) for x in costs}, "합계": _won(sum(x["amount"] for x in costs))}
    r = c.retainer or {}
    if r.get("address"):
        out["의뢰인 주소(수임약정에 적은 것)"] = r["address"]
    out["의뢰인 생년월일"] = fill.CLIENT_BIRTH
    return out


def build(c: Case, tpl: DraftTemplate, exemplars: list[DraftExemplar], base_text: str | None, extra_prompt: str | None,
          rules: list[str] | None = None) -> tuple[str, list[dict]]:
    """긴 예시 서면을 앞에, 이 사건 정보와 지시를 뒤에 둔다(긴 자료 → 질문 순서가 더 잘 따른다)."""
    intake = c.intake or {}
    parts: list[str] = []
    if exemplars:
        parts.append(f"아래는 이 법인 변호사들이 실제로 낸 같은 종류의 서면 {len(exemplars)}건입니다(개인정보만 지움). 이 사건과 비슷한 것부터 놓았습니다.")
        for i, ex in enumerate(exemplars, 1):
            tag = " · 최종본" if getattr(ex, "source", None) == "final" else ""
            parts.append(f"[예시 서면 {i}{tag}: {ex.title}]\n{ex.content}\n[예시 서면 {i} 끝]")
    parts.append(f"[서면 종류]\n{tpl.title}\n\n[작성 지침]\n{tpl.instructions}")
    form = formdoc.skeleton(formdoc.form_name(c.service_slug, c.track))
    if form:
        parts.append("[기본양식]\n이 법인 변호사가 정한 이 서면의 기본양식입니다(" + ("의뢰인 본인 명의로 내는 당사자용" if c.track == "self" else "법무법인이 대리하는 변호사용")
                     + "). 출력은 이 양식을 그대로 따라 내용만 채우고 다듬은 완성본입니다.\n[양식 시작]\n" + form + "\n[양식 끝]")
        parts.append("[서면 구성 — 각 부분에 쓸 내용]\n" + "\n".join(f"### {s.title}\n{s.guidance}" for s in tpl.sections))
    else:
        parts.append("[서면 구성]\n" + "\n".join(f"### {s.title}\n{s.guidance}" for s in tpl.sections))
    if rules:
        parts.append("[작성 규칙]\n" + "\n".join(f"- {r}" for r in rules))
    parts.append("[사건 정보]\n" + json.dumps({**_case_info(c), **_extra_case_info(c)}, ensure_ascii=False, indent=2))
    writer = _writer_info(c)
    if writer:
        parts.append("[대리인 정보]\n" + json.dumps(writer, ensure_ascii=False, indent=2))
    answers = intake.get("answers") or {}
    parts.append("[문진 답변]\n" + (json.dumps(answers, ensure_ascii=False, indent=2) if answers else "(없음)"))
    if intake.get("facts"):
        parts.append("[의뢰인이 적은 경위]\n" + str(intake["facts"]))
    if intake.get("screening"):
        parts.append("[접수 조건 확인 답변]\n" + json.dumps(intake["screening"], ensure_ascii=False))
    parts.append("[인용 허용 목록]\n" + ("\n".join(f"- {a}" for a in tpl.allowed_citations) if tpl.allowed_citations else "(비어 있음 — 조문·판례 번호를 쓰지 마세요)"))
    if base_text:
        parts.append("[고쳐 쓸 이전 초안]\n아래 초안을 바탕으로, 원칙과 추가 지시에 맞게 고쳐 쓴 전체 본문을 다시 출력하세요.\n\n" + base_text)
    if extra_prompt:
        parts.append("[담당자 추가 지시]\n" + extra_prompt)
    ask = "위 정보로 서면 초안 전체를 작성하세요."
    if exemplars:
        ask = "예시 서면들의 목차·정형 문구·문체를 따라, 위 사건 정보로 서면 초안 전체를 작성하세요."
    if form:
        ask = "[기본양식]의 문단 순서·제목·고정 문구를 그대로 두고, 위 사건 정보로 {{…}} 자리를 채우고 이 사건에 맞게 문장을 다듬은 서면 전체를 작성하세요." + (
            " 문장과 표현은 예시 서면을 따릅니다." if exemplars else "")
    parts.append(ask)
    return SYSTEM, [{"role": "user", "text": "\n\n".join(parts)}]
