"""고객용 사건 API — 견적, 접수(문진 저장), 결제, 증거 업로드, 내 사건.

핵심 규칙: 고객은 변호사 검수를 마친 사건(APPROVED — 발송 전 확인용, DELIVERED)의 "검수 승인된 서면"만 볼 수 있다.
그 전 단계의 초안은 서버가 거부한다(기획서 IX 원칙 1 — 검수 없이 고객에게 나가는 경로를 시스템에서 차단).
"""

import secrets

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

import logging

from app.core import retainer, storage, toss
from app.core.audit import record
from app.core.catalog import Product, get_product, service_name
from app.core.config import settings
from app.core.conflict import name_key
from app.core.database import get_db
from app.core.deps import get_current_user, get_onboarded_user
from app.core.fees import quote
from app.core.notify import notify
from app.core.payments import mark_paid
from app.core.timeutil import aware, business_days_between, now
from app.drafting import service as draft_service
from app.models.case import Case, CaseFile, CaseStatus, Charge, Payment
from app.models.user import User
from app.schemas.case import ConfirmIn, IntakeIn, PaymentStartIn, RetainerSignIn

logger = logging.getLogger("payments")

# 결제 전 동의 문안 — 법무법인 최종안(2026-12-22, 청약철회·환불 규정 "화면 표시 문구").
# 문안을 바꾸면 settings.CONSENT_VERSION 을 올린다. 착수 후 청약철회 제한은 고지 상자(WITHDRAWAL_NOTICE)와
# 따로 받는 체크(agree_withdrawal)가 요건이다(전자상거래법 제17조 제2항 단서·제6항, 시행령 제21조) — 둘 다 기록한다.
CONSENT_ITEMS = {
    "agree_engagement": "표준 업무범위와 수임 조건(포함·불포함 업무, 처리 기간, 실비 별도)을 확인했습니다.",
    "agree_costs": "표시된 보수(수임료)에는 인지대·송달료 등 법원·행정기관에 내는 실비가 포함되어 있지 않음을 확인했습니다. 실비는 이 화면에 안내된 방법(제출할 때 직접 납부 또는 예상액을 함께 결제)으로 따로 냅니다.",
    "agree_withdrawal": "담당 변호사가 수임을 확정하여 착수한 뒤에는 청약철회를 할 수 없고 수임료가 반환되지 않는다는 점을 확인했으며, 이에 동의합니다.",
}
_LAW = "「전자상거래 등에서의 소비자보호에 관한 법률」 제17조 제2항에 따라 청약철회를 할 수 없고, 수임료는 반환되지 않습니다."


def withdrawal_notice(needs_retainer: bool) -> list[str]:
    """결제 버튼 바로 위 고지 상자. 「변호사에게 맡기기」(수임약정 서명 때 착수)는 셋째 문장이 다르다."""
    start = (f"수임이 확정된 뒤 전자 수임약정에 서명하시면 변호사가 바로 업무에 착수합니다. 착수 후에는 {_LAW}" if needs_retainer
             else f"수임이 확정되면 변호사가 바로 업무에 착수합니다. 착수 후에는 {_LAW}")
    return [
        "결제 후 담당 변호사가 24시간 안에 수임 여부를 검토합니다. 수임이 확정되지 않으면 결제금액은 전액 반환됩니다.",
        "수임 확정 전에는 '내 사건'에서 언제든지 신청을 취소하고 전액을 돌려받을 수 있습니다.",
        start,
        "실시하지 않은 출석 요금과 쓰지 않은 실비는 착수 후에도 반환됩니다.",
    ]


# 접수(결제) 전 개인정보 등 동의 — 법무법인 최종안(2026-12-22, 개인정보 동의 화면문안). 항목마다 따로 체크한다.
# 문안을 바꾸면 INTAKE_CONSENT_VERSION 을 올리고 프론트 src/data/legal/consents.ts 도 같이 고친다.
# 고유식별정보(운전면허·외국인등록·여권번호) 동의는 그 번호를 서면에 적는 상품이 생기면 더한다.
INTAKE_CONSENT_VERSION = "2026-12-22.2"  # .2: AI 처리 국가를 "미국"으로 확정
INTAKE_CONSENTS = {
    "terms": "이용약관에 동의합니다.",
    "privacy": "개인정보 수집·이용에 동의합니다.",
    "sensitive": "민감정보 처리에 동의합니다.",
    "genai": "생성형 인공지능 서비스 이용과 이에 따른 개인정보 국외 이전에 동의합니다.",
    "retainer": "수임 검토 후 전자 수임약정을 체결하는 데 동의합니다.",
}


def intake_consent_rules(product: Product, track: str | None) -> dict[str, bool]:
    """이 상품·방식에서 보여 줄 동의 항목과 필수 여부. 민감정보는 형사·가사만 필수, 수임약정은 「변호사에게 맡기기」만."""
    rules = {"terms": True, "privacy": True, "sensitive": product.sensitive_required, "genai": True}
    if product.needs_retainer(track):
        rules["retainer"] = True
    return rules


router = APIRouter(tags=["cases"])

EVIDENCE_OPEN = (CaseStatus.PENDING_PAYMENT, CaseStatus.REVIEWING, CaseStatus.IN_PROGRESS)


def quote_dict(q) -> dict:
    return {
        "fee": q.fee, "vat": q.vat,
        "costs": [{"label": c.label, "amount": c.amount, "note": c.note} for c in q.costs],
        "costs_total": q.costs_total, "total": q.total,
    }


def charge_dict(ch: Charge) -> dict:
    return {
        "id": ch.id, "label": ch.label, "option": ch.option, "note": ch.note, "fee": ch.fee, "vat": ch.vat, "total": ch.total,
        "status": ch.status, "created_at": ch.created_at, "paid_at": ch.paid_at,
    }


def retainer_state(c: Case) -> dict | None:
    """수임약정이 필요한 사건이면 서명 여부. 필요 없으면 None."""
    product = get_product(c.service_slug)
    if not product or not product.needs_retainer(c.track):
        return None
    signed = c.retainer or {}
    return {"required": True, "signed_at": signed.get("signed_at"), "version": signed.get("version")}


def file_dict(f: CaseFile) -> dict:
    return {"id": f.id, "kind": f.kind, "filename": f.filename, "size": f.size, "created_at": f.created_at}


def case_for_customer(c: Case, db: Session) -> dict:
    lawyer = db.get(User, c.lawyer_id) if c.lawyer_id else None
    files = [f for f in c.files if f.kind == "evidence"]
    if c.status in (CaseStatus.APPROVED, CaseStatus.DELIVERED) and c.approved_file_id:
        files += [f for f in c.files if f.id == c.approved_file_id]  # 검수 완료 뒤 — 발송 전에 의뢰인이 확인할 수 있게
    return {
        "id": c.id, "case_no": c.case_no, "service_slug": c.service_slug, "service_name": c.service_name, "track": c.track,
        "units": c.units, "retainer": retainer_state(c), "charges": [charge_dict(x) for x in c.charges if x.status != "canceled"],
        "status": c.status, "status_label": c.status_label,
        "opponent_name": c.opponent_name, "claim_amount": c.claim_amount, "intake": c.intake,
        "fee": c.fee, "vat": c.vat, "costs": c.costs, "total": c.total,
        "lawyer_name": lawyer.name if lawyer else None, "quote_note": c.quote_note, "parent_case_id": c.parent_case_id,
        "receipt_url": next((p.receipt_url for p in c.payments if p.status == "done" and p.receipt_url), None),
        "refunded": any(p.status == "canceled" for p in c.payments),
        "reject_reason": c.reject_reason, "delivery_note": c.delivery_note,
        "created_at": c.created_at, "paid_at": c.paid_at, "accepted_at": c.accepted_at,
        "approved_at": c.approved_at, "delivered_at": c.delivered_at, "rejected_at": c.rejected_at, "due_at": c.due_at,
        "files": [file_dict(f) for f in files],
    }


def own_case(db: Session, case_id: int, user: User) -> Case:
    c = db.get(Case, case_id)
    if c is None or c.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="사건을 찾을 수 없습니다.")
    return c


# ---------- 견적 -------------------------------------------------------------


def check_track(product: Product, track: str | None) -> str | None:
    """정찰가 상품은 그 상품에서 고를 수 있는 선택지여야 한다. 개별 견적 상품은 선택지가 없다."""
    if product.is_quote:
        return None
    if track not in (product.fees or {}):
        what = "진행 방식(서면만 받기 / 변호사에게 맡기기)" if set(product.fees or {}) == {"self", "atty"} else "가격 선택지"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"{what}을 선택해 주세요.")
    return track


def check_units(product: Product, units: int) -> int:
    if not product.unit_label:
        return 1
    if units > product.max_units:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{product.unit_label}이 {product.max_units}개를 넘으면 정찰가로 맡기 어렵습니다. 심화 사건 상담으로 신청해 주세요.",
        )
    return units


def check_screening(product: Product, answers: dict[str, str]) -> None:
    """정찰가 수임 조건(피의사건: 혐의 인정·혐의 1개·불구속) — 하나라도 다르면 접수하지 않는다."""
    for q in product.screening:
        if answers.get(q.key) != q.required:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"「{q.question}」 조건에 맞지 않아 정찰가로 맡기 어렵습니다. 심화 사건 상담으로 신청해 주세요.",
            )


@router.get("/catalog/quote")
def get_quote(
    service: str,
    track: str | None = None,
    units: int = Query(default=1, ge=1, le=10),
    claim_amount: int | None = Query(default=None, ge=0, le=100_000_000_000),
) -> dict:
    product = get_product(service)
    if product is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="지금은 접수할 수 없는 상품입니다.")
    track = check_track(product, track)
    units = check_units(product, units)
    return {
        "service_slug": product.slug, "service_name": service_name(product, track, units), "track": track, "units": units,
        "is_quote": product.is_quote, **quote_dict(quote(product, claim_amount, track, units)),
    }


# ---------- 접수 -------------------------------------------------------------


@router.post("/cases")
def create_case(payload: IntakeIn, request: Request, user: User = Depends(get_onboarded_user), db: Session = Depends(get_db)) -> dict:
    product = get_product(payload.service_slug)
    if product is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="지금은 접수할 수 없는 상품입니다.")
    track = check_track(product, payload.track)
    units = check_units(product, payload.units)
    check_screening(product, payload.screening)
    rules = intake_consent_rules(product, track)
    if not all(payload.intake_consents.get(k) for k, req in rules.items() if req):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="필수 동의 항목에 모두 동의해 주세요.")
    if product.needs_claim_amount and not payload.claim_amount:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="청구 금액을 입력해 주세요.")

    if payload.parent_case_id is not None:
        parent = db.get(Case, payload.parent_case_id)
        if parent is None or parent.user_id != user.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="이전 사건을 찾을 수 없습니다.")

    q = quote(product, payload.claim_amount, track, units)
    # 같은 상품의 결제 대기 사건이 있으면 새로 만들지 않고 덮어쓴다(뒤로가기·재시도로 사건이 쌓이지 않게)
    # 심화 사건은 덮어쓰지 않는다 — 결제 대기는 변호사가 견적을 보낸 사건이라 덮으면 견적이 사라진다
    c = None if product.is_quote else db.scalar(
        select(Case).where(Case.user_id == user.id, Case.service_slug == product.slug, Case.status == CaseStatus.PENDING_PAYMENT))
    if c is None:
        c = Case(user_id=user.id, service_slug=product.slug)
        db.add(c)
    c.track, c.units, c.service_name = track, units, service_name(product, track, units)
    c.intake = {"client_name": payload.client_name, "phone": payload.phone, "facts": payload.facts, "answers": payload.answers,
                **({"screening": payload.screening} if product.screening else {}),
                # 항목별로 문구·필수 여부·동의 여부를 남긴다(동의 일시·문구 버전·접속 IP 는 함께 받은 한 번의 제출 기준)
                "consents": {"version": INTAKE_CONSENT_VERSION, "agreed_at": now().isoformat(),
                             "ip": request.client.host if request.client else None,
                             "items": {k: {"text": INTAKE_CONSENTS[k], "required": req, "agreed": bool(payload.intake_consents.get(k))}
                                       for k, req in rules.items()}}}
    c.opponent_name = (payload.opponent_name or "").strip() or None
    c.opponent_key = name_key(c.opponent_name)
    c.parent_case_id = payload.parent_case_id
    c.claim_amount = payload.claim_amount
    c.fee, c.vat, c.costs, c.total = q.fee, q.vat, quote_dict(q)["costs"], q.total
    c.source = payload.source

    if product.is_quote:
        # 심화 사건(개별 견적)은 결제 없이 바로 수임 검토로
        c.status = CaseStatus.REVIEWING
        c.paid_at = None
    db.flush()
    record(db, "case.create", actor_id=user.id, target_type="case", target_id=c.id, detail={"service": product.slug, "track": track, "units": units, "total": c.total}, request=request)
    db.commit()
    db.refresh(c)
    return case_for_customer(c, db)


@router.get("/cases")
def my_cases(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(
        select(Case).where(Case.user_id == user.id, Case.status != CaseStatus.CANCELED).order_by(Case.id.desc())
    ).all()
    return [case_for_customer(c, db) for c in rows]


@router.get("/cases/{case_id}")
def get_case(case_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    return case_for_customer(own_case(db, case_id, user), db)


@router.post("/cases/{case_id}/cancel")
def cancel_case(case_id: int, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    c = own_case(db, case_id, user)
    if c.status != CaseStatus.PENDING_PAYMENT:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="결제 전 사건만 취소할 수 있습니다. 결제 후에는 고객센터로 문의해 주세요.")
    c.status = CaseStatus.CANCELED
    record(db, "case.cancel", actor_id=user.id, target_type="case", target_id=c.id, request=request)
    db.commit()
    return {"status": "ok"}


# ---------- 전자 수임약정 -----------------------------------------------------


def retainer_case(db: Session, case_id: int, user: User) -> tuple[Case, "Product"]:
    c = own_case(db, case_id, user)
    product = get_product(c.service_slug)
    if not product or not product.needs_retainer(c.track):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="수임약정이 필요 없는 사건입니다.")
    return c, product


@router.get("/cases/{case_id}/retainer")
def get_retainer(case_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    c, product = retainer_case(db, case_id, user)
    signed = c.retainer or {}
    if signed.get("text"):
        # 서명한 뒤에는 서명한 본문 그대로 — 그 뒤 문안 버전·담당변호사·실비가 바뀌어도 의뢰인이 서명한 계약서를 보여 준다
        return {"version": signed["version"], "contract": signed.get("contract"), "text": retainer.signed_view(signed),
                "sha256": signed["sha256"], "signed": signed}
    text = retainer_doc(db, c, product)
    return {"version": settings.RETAINER_VERSION, "contract": retainer.contract_code(product), "text": text,
            "sha256": retainer.digest(text), "signed": c.retainer}


def retainer_doc(db: Session, c: Case, product) -> str:
    owner = db.get(User, c.user_id)
    lawyer = db.get(User, c.lawyer_id) if c.lawyer_id else None
    return retainer.retainer_text(c, product, owner=owner, lawyer=lawyer)


@router.post("/cases/{case_id}/retainer")
def sign_retainer(case_id: int, payload: RetainerSignIn, request: Request, user: User = Depends(get_onboarded_user), db: Session = Depends(get_db)) -> dict:
    """수임 확정 뒤에만 서명한다(수임 여부를 변호사가 정하기 전에는 계약이 성립하지 않는다)."""
    c, product = retainer_case(db, case_id, user)
    if c.retainer:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="이미 서명한 수임약정입니다.")
    if c.status not in (CaseStatus.IN_PROGRESS, CaseStatus.LAWYER_REVIEW):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="수임이 확정된 뒤에 서명할 수 있습니다.")
    if not payload.agree:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="수임약정 내용에 동의해 주세요.")
    if not payload.agree_privacy:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="계약서의 개인정보 처리에 동의해 주세요.")
    if len(payload.address.strip()) < 5 or len(payload.birth.strip()) < 6:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="주소와 생년월일(또는 사업자등록번호)을 입력해 주세요.")
    if "".join(payload.name.split()) != "".join((c.intake.get("client_name") or "").split()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="문진에 적은 의뢰인 성명과 같게 입력해 주세요.")
    text = retainer_doc(db, c, product)
    if payload.sha256 != retainer.digest(text):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="수임약정 내용이 바뀌었습니다. 화면을 새로고침한 뒤 다시 확인해 주세요.")
    c.retainer = {
        "version": settings.RETAINER_VERSION, "signed_at": now().isoformat(), "name": payload.name.strip(),
        "ip": request.client.host if request.client else None, "sha256": payload.sha256,
        "contract": retainer.contract_code(product), "address": payload.address.strip(), "birth": payload.birth.strip(),
        "agree_privacy": True, "text": text,  # 서명한 본문 그대로 — 계약 내용 확인서·분쟁 대비
    }
    record(db, "case.retainer_sign", actor_id=user.id, target_type="case", target_id=c.id,
           detail={"version": settings.RETAINER_VERSION, "sha256": payload.sha256}, request=request)
    db.commit()
    return case_for_customer(c, db)


# ---------- 결제 -------------------------------------------------------------


@router.get("/consents/intake")
def intake_consents(service: str, track: str | None = None) -> dict:
    product = get_product(service)
    if product is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="지금은 접수할 수 없는 상품입니다.")
    rules = intake_consent_rules(product, track)
    return {"version": INTAKE_CONSENT_VERSION, "items": [{"key": k, "text": INTAKE_CONSENTS[k], "required": req} for k, req in rules.items()]}


def _needs_retainer(service: str | None, track: str | None) -> bool:
    product = get_product(service or "")
    return bool(product and product.needs_retainer(track))


@router.get("/consents/payment")
def payment_consents(service: str | None = None, track: str | None = None) -> dict:
    return {"version": settings.CONSENT_VERSION, "items": CONSENT_ITEMS, "notice": withdrawal_notice(_needs_retainer(service, track))}


@router.post("/cases/{case_id}/payment")
def start_payment(case_id: int, payload: PaymentStartIn, request: Request, user: User = Depends(get_onboarded_user), db: Session = Depends(get_db)) -> dict:
    c = own_case(db, case_id, user)
    if c.status != CaseStatus.PENDING_PAYMENT:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="이미 결제했거나 결제할 수 없는 사건입니다.")
    if c.total <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="결제 금액이 정해지지 않은 사건입니다.")
    # 누가 언제 어느 버전의 안내에 동의했는지 남긴다(청약철회 제한 고지의 증빙)
    c.consents = {"version": settings.CONSENT_VERSION, "agreed_at": now().isoformat(), "items": CONSENT_ITEMS,
                  "notice": withdrawal_notice(_needs_retainer(c.service_slug, c.track)),
                  "ip": request.client.host if request.client else None}
    # 토스 orderId: 영문·숫자·-·_ 6~64자. 시도마다 새로 발급(같은 orderId 재사용 불가).
    p = Payment(case_id=c.id, order_id=f"LS-{c.id}-{secrets.token_hex(6)}", amount=c.total, simulated=settings.payment_simulated)
    db.add(p)
    db.commit()
    return {
        "order_id": p.order_id, "amount": p.amount, "order_name": c.service_name,
        "customer_key": f"ls-user-{user.id}", "customer_name": c.intake.get("client_name") or user.name,
        "customer_phone": c.intake.get("phone") or user.phone,
        "client_key": settings.TOSS_CLIENT_KEY, "simulated": settings.payment_simulated,
    }


@router.post("/cases/{case_id}/charges/{charge_id}/payment")
def start_charge_payment(case_id: int, charge_id: int, payload: PaymentStartIn, user: User = Depends(get_onboarded_user), db: Session = Depends(get_db)) -> dict:
    """추가 요금(기일·조사 출석) 결제 시작. 금액은 변호사가 catalog 정찰가로 만든 청구 그대로다."""
    c = own_case(db, case_id, user)
    ch = db.get(Charge, charge_id)
    if ch is None or ch.case_id != c.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="청구를 찾을 수 없습니다.")
    if ch.status != "pending":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="이미 결제했거나 취소된 청구입니다.")
    p = Payment(case_id=c.id, charge_id=ch.id, order_id=f"LS-{c.id}-C{ch.id}-{secrets.token_hex(4)}", amount=ch.total, simulated=settings.payment_simulated)
    db.add(p)
    db.commit()
    return {
        "order_id": p.order_id, "amount": p.amount, "order_name": f"{c.service_name} 추가 · {ch.label}"[:100],
        "customer_key": f"ls-user-{user.id}", "customer_name": c.intake.get("client_name") or user.name,
        "customer_phone": c.intake.get("phone") or user.phone,
        "client_key": settings.TOSS_CLIENT_KEY, "simulated": settings.payment_simulated,
    }


@router.post("/payments/confirm")
def confirm_payment(payload: ConfirmIn, request: Request, background: BackgroundTasks, user: User = Depends(get_onboarded_user), db: Session = Depends(get_db)) -> dict:
    p = db.scalar(select(Payment).where(Payment.order_id == payload.order_id))
    if p is None or p.case.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="결제 정보를 찾을 수 없습니다.")
    c = p.case
    if p.status == "done":
        return case_for_customer(c, db)  # 새로고침 등 중복 호출
    # 본 결제는 결제 대기 사건, 추가 요금 결제는 미결제 청구여야 한다
    open_ = p.charge.status == "pending" if p.charge else c.status == CaseStatus.PENDING_PAYMENT
    if p.status != "ready" or not open_:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="이미 처리된 결제입니다.")
    # 금액은 서버에 저장된 값과 반드시 같아야 한다(클라이언트 변조 방지)
    if payload.amount != p.amount or p.amount != (p.charge.total if p.charge else c.total):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="결제 금액이 일치하지 않습니다.")

    if p.simulated:
        # 시뮬레이션은 결제를 만든 시점의 서버 설정으로만 정해진다 — 클라이언트가 켤 수 없다
        mark_paid(db, p, payment_key=f"SIMULATED-{p.order_id}", data=None, via="confirm", actor_id=user.id)
    else:
        data = toss.confirm(payload.payment_key, p.order_id, p.amount)
        if data.get("status") != "DONE":
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="결제가 완료되지 않았습니다.")
        mark_paid(db, p, payment_key=payload.payment_key, data=data, via="confirm", actor_id=user.id)
    db.commit()
    if not p.charge:
        notify(db, user, "paid", c)
        start_auto_draft(db, c, background)
    return case_for_customer(c, db)


@router.post("/payments/webhook")
async def toss_webhook(request: Request, background: BackgroundTasks, db: Session = Depends(get_db)) -> dict:
    """토스 결제 상태 변경 웹훅. 결제창에서 결제는 됐는데 고객이 성공 페이지에 오기 전에 창을 닫으면 승인 API 가
    호출되지 않는다 — 그 결제를 여기서(또는 app.cli reconcile-payments 대조 작업에서) 반영한다.
    웹훅 본문은 위조될 수 있으므로 믿지 않고, orderId 로 토스에 직접 다시 조회한 결과만 반영한다."""
    try:
        body = await request.json()
    except ValueError:
        return {"status": "ignored"}
    order_id = ((body or {}).get("data") or {}).get("orderId")
    if settings.payment_simulated or not order_id:
        return {"status": "ignored"}
    p = db.scalar(select(Payment).where(Payment.order_id == order_id))
    if p is None:
        return {"status": "ignored"}
    sync_payment(db, p, via="webhook", background=background)
    return {"status": "ok"}


def start_auto_draft(db: Session, c: Case, background: BackgroundTasks | None) -> None:
    """결제 완료 → 첫 AI 초안 자동 생성. 요청 안이면 응답 뒤 백그라운드로, 대조 작업(CLI)이면 그 자리에서 채운다.
    초안이 실패해도 결제 처리에는 영향이 없다."""
    try:
        draft_id = draft_service.auto_start(db, c)
    except Exception:  # noqa: BLE001
        logger.exception("auto draft start failed case=%s", c.id)
        db.rollback()
        return
    if draft_id is None:
        return
    if background is not None:
        background.add_task(draft_service.run_ai, db.get_bind(), draft_id)
    else:
        draft_service.run_ai(db.get_bind(), draft_id)


def sync_payment(db: Session, p: Payment, *, via: str, background: BackgroundTasks | None = None) -> str:
    """토스의 실제 결제 상태로 맞춘다. 반환: paid | canceled | unchanged | mismatch"""
    data = toss.get_by_order(p.order_id)
    if not data:
        return "unchanged"
    st = data.get("status")
    if st == "DONE" and p.status != "done":
        try:
            mark_paid(db, p, payment_key=data.get("paymentKey") or "", data=data, via=via, actor_id=None)
        except ValueError as exc:
            logger.error("payment mismatch order=%s: %s", p.order_id, exc)
            record(db, "payment.mismatch", actor_id=None, target_type="case", target_id=p.case_id, reason=str(exc))
            db.commit()
            return "mismatch"
        db.commit()
        if not p.charge:
            notify(db, db.get(User, p.case.user_id), "paid", p.case)
            start_auto_draft(db, p.case, background)
        return "paid"
    if st in ("CANCELED", "PARTIAL_CANCELED") and p.status == "done":
        p.status, p.canceled_at, p.cancel_reason = "canceled", now(), f"결제사에서 취소됨({via})"
        record(db, "payment.canceled_external", actor_id=None, target_type="case", target_id=p.case_id, detail={"order_id": p.order_id})
        db.commit()
        return "canceled"
    return "unchanged"


@router.get("/public/metrics")
def public_metrics(db: Session = Depends(get_db)) -> dict:
    """홈에 공개하는 실측 지표 — 처리 건수·평균 처리 영업일·납기 준수율. 사건 데이터에서 자동 집계하므로
    근거 자료가 항상 있다(기획서 X-3 "실적 표시는 객관적 근거 보관"). 표본이 적으면 공개하지 않는다."""
    done = db.scalars(select(Case).where(Case.status == CaseStatus.DELIVERED, Case.accepted_at.is_not(None))).all()
    if len(done) < settings.PUBLIC_METRICS_MIN_CASES:
        return {"available": False}
    days = [business_days_between(c.accepted_at, c.delivered_at) for c in done if c.delivered_at]
    on_time = [c for c in done if c.due_at and c.delivered_at and aware(c.delivered_at) <= aware(c.due_at)]
    return {
        "available": True, "delivered": len(done),
        "avg_business_days": round(sum(days) / len(days), 1) if days else None,
        "on_time_rate": round(len(on_time) / len(done) * 100) if done else None,
        "as_of": now().isoformat(),
    }


# ---------- 파일 -------------------------------------------------------------


@router.post("/cases/{case_id}/files")
def upload_evidence(case_id: int, request: Request, file: UploadFile = File(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    c = own_case(db, case_id, user)
    if c.status not in EVIDENCE_OPEN:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="지금 단계에서는 자료를 추가할 수 없습니다. 담당자에게 문의해 주세요.")
    if sum(1 for f in c.files if f.kind == "evidence") >= 30:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="자료는 사건당 30개까지 올릴 수 있습니다.")
    stored, size, digest = storage.save(file)
    f = CaseFile(case_id=c.id, kind="evidence", filename=(file.filename or "file")[:255], stored_name=stored, content_type=file.content_type, size=size, sha256=digest, uploaded_by=user.id)
    db.add(f)
    db.flush()
    record(db, "file.upload", actor_id=user.id, target_type="case", target_id=c.id, detail={"file_id": f.id, "kind": "evidence", "filename": f.filename}, request=request)
    db.commit()
    return file_dict(f)


def can_download(user: User, f: CaseFile) -> bool:
    if user.is_staff:
        return True
    c = f.case
    if c.user_id != user.id:
        return False
    if f.kind == "evidence":
        return True
    return c.status in (CaseStatus.APPROVED, CaseStatus.DELIVERED) and c.approved_file_id == f.id


@router.get("/files/{file_id}")
def download(file_id: int, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> FileResponse:
    f = db.get(CaseFile, file_id)
    if f is None or not can_download(user, f):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="파일을 찾을 수 없습니다.")
    record(db, "file.download", actor_id=user.id, target_type="case", target_id=f.case_id, detail={"file_id": f.id}, request=request)
    db.commit()
    return FileResponse(storage.open_path(f.stored_name), filename=f.filename, media_type=f.content_type or "application/octet-stream")
