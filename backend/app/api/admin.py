"""관리자(백오피스) API.

권한: 회원·권한 관리 = 관리자(is_admin) / 사건 처리 = 직원(관리자 또는 변호사) / 검수 완료 = 변호사(is_lawyer)만.
모든 조치와 개인정보 열람은 audit_logs 에 남긴다(개인정보 접속기록 보관, 기획서 "처리 로그 전량 문서화").
"""

import csv
import io
from datetime import datetime, time, timedelta
from math import ceil

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.cases import charge_dict, file_dict, retainer_state
from app.core import citations, mfa, storage, toss
from app.core.audit import record
from app.core.catalog import get_product
from app.core.config import settings
from app.core.conflict import find_conflicts, name_key
from app.core.database import get_db
from app.core.fees import split_vat
from app.core.deps import get_current_user
from app.core.notify import notify
from app.core.timeutil import KST, add_business_days, aware, kst_day_start, now
from app.models.audit import AuditLog
from app.models.case import OPEN_STATUSES, STATUS_LABEL, Case, CaseFile, CaseStatus, Charge, Payment
from app.models.ops import ConflictParty, Notification
from app.models.user import User
from app.schemas.case import AcceptIn, ApproveIn, ChargeIn, CitationIn, DeliverIn, MfaCodeIn, NoteIn, QuoteIn, ReasonIn, RolesIn

router = APIRouter(prefix="/admin", tags=["admin"])

PAGE_SIZE = 20


def get_staff_pre_mfa(user: User = Depends(get_current_user)) -> User:
    """직원인지만 확인(2단계 인증 전). /me 와 2단계 인증 등록·확인에만 쓴다."""
    if not user.is_staff:
        raise HTTPException(status.HTTP_404_NOT_FOUND)  # 관리자 화면의 존재를 알리지 않는다
    return user


def get_staff_user(request: Request, user: User = Depends(get_staff_pre_mfa)) -> User:
    """직원 + (요구되면) 2단계 인증 통과. 운영 환경에서는 항상 요구된다."""
    if settings.mfa_required:
        if not user.mfa_enabled:
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail="MFA_SETUP_REQUIRED")
        if not mfa.mfa_passed(request, user):
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail="MFA_REQUIRED")
    return user


def get_admin_user(user: User = Depends(get_staff_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return user


def page_meta(total: int, page: int) -> dict:
    return {"total": total, "page": page, "pages": max(1, ceil(total / PAGE_SIZE)), "size": PAGE_SIZE}


def mask_phone(p: str | None) -> str | None:
    return f"{p[:3]}-****-{p[-4:]}" if p and len(p) >= 10 else p


# ---------- 내 권한 · 대시보드 -------------------------------------------------


@router.get("/me")
def admin_me(request: Request, user: User = Depends(get_staff_pre_mfa)) -> dict:
    return {
        "id": user.id, "name": user.name, "is_admin": user.is_admin, "is_lawyer": user.is_lawyer,
        "mfa_required": settings.mfa_required, "mfa_enabled": user.mfa_enabled, "mfa_passed": mfa.mfa_passed(request, user),
        "mfa_method": "totp" if user.totp_enabled_at else "email" if user.mfa_email_enabled_at else None,
        "mfa_email": mfa.mask_email(user.email) if user.email else None,
        "has_signature": bool(user.signature_file),
    }


# ---------- 변호사 서명 이미지 -------------------------------------------------
# 초안의 [담당변호사 서명] 자리(서면 맨 끝 서명란)에 미리보기·Word·서면 확정 모두 이 그림이 들어간다. 없으면 '(인)'.

SIGNATURE_MAX = 2 * 1024 * 1024


def png_ok(data: bytes) -> bool:
    return data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 24 and data[12:16] == b"IHDR"


@router.post("/me/signature")
async def upload_signature(request: Request, file: UploadFile = File(...), user: User = Depends(get_staff_user),
                           db: Session = Depends(get_db)) -> dict:
    if not user.is_lawyer:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="서명은 변호사 계정만 등록할 수 있습니다.")
    data = await file.read(SIGNATURE_MAX + 1)
    if len(data) > SIGNATURE_MAX:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="서명 이미지는 2MB 이하로 올려 주세요.")
    if not png_ok(data):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="PNG 이미지만 올릴 수 있습니다.")
    old = user.signature_file
    user.signature_file = storage.save_bytes(data, ".png")
    record(db, "user.signature", actor_id=user.id, target_type="user", target_id=user.id, detail={"action": "upload", "size": len(data)}, request=request)
    db.commit()
    if old:
        storage.remove(old)
    return {"has_signature": True}


@router.delete("/me/signature")
def delete_signature(request: Request, user: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    old = user.signature_file
    if old:
        user.signature_file = None
        record(db, "user.signature", actor_id=user.id, target_type="user", target_id=user.id, detail={"action": "delete"}, request=request)
        db.commit()
        storage.remove(old)
    return {"has_signature": False}


@router.get("/lawyers/{user_id}/signature")
def lawyer_signature(user_id: int, _: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> Response:
    u = db.get(User, user_id)
    if u is None or not u.signature_file:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="등록된 서명이 없습니다.")
    return Response(storage.open_path(u.signature_file).read_bytes(), media_type="image/png", headers={"Cache-Control": "private, no-store"})


@router.post("/mfa/setup")
def mfa_setup(user: User = Depends(get_staff_pre_mfa), db: Session = Depends(get_db)) -> dict:
    if user.mfa_enabled:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="이미 2단계 인증을 등록했습니다.")
    if not user.totp_secret:
        user.totp_secret = mfa.new_secret()
        db.commit()
    return mfa.provisioning(user)


@router.post("/mfa/enable")
def mfa_enable(payload: MfaCodeIn, request: Request, response: Response, user: User = Depends(get_staff_pre_mfa), db: Session = Depends(get_db)) -> dict:
    if user.mfa_enabled:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="이미 2단계 인증을 등록했습니다.")
    if not mfa.verify_code(user, payload.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="인증 코드가 맞지 않습니다.")
    user.totp_enabled_at = now()
    record(db, "mfa.enable", actor_id=user.id, target_type="user", target_id=user.id, request=request)
    db.commit()
    mfa.set_mfa_cookie(response, user)
    return {"status": "ok"}


@router.post("/mfa/verify")
def mfa_verify(payload: MfaCodeIn, request: Request, response: Response, user: User = Depends(get_staff_pre_mfa), db: Session = Depends(get_db)) -> dict:
    if not user.totp_enabled_at:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="2단계 인증을 먼저 등록해 주세요.")
    if not mfa.verify_code(user, payload.code):
        record(db, "mfa.fail", actor_id=user.id, target_type="user", target_id=user.id, request=request)
        db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="인증 코드가 맞지 않습니다.")
    mfa.set_mfa_cookie(response, user)
    return {"status": "ok"}


@router.post("/mfa/email/send")
def mfa_email_send(user: User = Depends(get_staff_pre_mfa), db: Session = Depends(get_db)) -> dict:
    """이메일 코드 보내기 — 등록 전(이메일 방식으로 등록하려는 경우)이나 이메일 방식을 등록한 직원만.
    인증 앱을 등록한 직원에게는 막는다(더 약한 방식으로 우회하지 못하게)."""
    if user.totp_enabled_at:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="인증 앱으로 2단계 인증을 등록한 계정입니다. 인증 앱 코드를 입력해 주세요.")
    return {"sent_to": mfa.send_email_code(db, user)}


@router.post("/mfa/email/verify")
def mfa_email_verify(payload: MfaCodeIn, request: Request, response: Response, user: User = Depends(get_staff_pre_mfa), db: Session = Depends(get_db)) -> dict:
    """이메일 코드 확인. 아직 아무 방식도 등록하지 않았다면 이것으로 이메일 방식이 등록된다."""
    if user.totp_enabled_at:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="인증 앱으로 2단계 인증을 등록한 계정입니다. 인증 앱 코드를 입력해 주세요.")
    if not mfa.verify_email_code(db, user, payload.code):
        record(db, "mfa.fail", actor_id=user.id, target_type="user", target_id=user.id, request=request)
        db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="인증 코드가 맞지 않습니다.")
    if not user.mfa_email_enabled_at:
        user.mfa_email_enabled_at = now()
        user.totp_secret = None  # 앱 등록을 시작했다가 이메일로 바꾼 경우 남은 비밀값 정리
        record(db, "mfa.enable", actor_id=user.id, target_type="user", target_id=user.id, request=request, reason="이메일 코드")
        db.commit()
    mfa.set_mfa_cookie(response, user)
    return {"status": "ok"}


@router.get("/stats")
def stats(_: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    t = now()
    # "오늘"·"7일"은 한국 날짜 기준(UTC 자정으로 자르면 오전 9시 전 결제가 전날로 잡힌다)
    today = kst_day_start()
    week = kst_day_start(6)
    month = t - timedelta(days=30)
    users = select(func.count(User.id)).where(User.withdrawn_at.is_(None))
    by_status = dict(db.execute(select(Case.status, func.count(Case.id)).group_by(Case.status)).all())
    paid = select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.status == "done")
    return {
        "users": {
            "total": db.scalar(users) or 0,
            "onboarded": db.scalar(users.where(User.onboarded_at.is_not(None))) or 0,
            "new_7d": db.scalar(users.where(User.created_at >= week)) or 0,
            "marketing": db.scalar(users.where(User.marketing_consent.is_(True))) or 0,
            "by_provider": dict(db.execute(select(User.social_provider, func.count(User.id)).where(User.withdrawn_at.is_(None)).group_by(User.social_provider)).all()),
        },
        "cases": {
            "by_status": {s.value: by_status.get(s.value, 0) for s in CaseStatus},
            "open": sum(by_status.get(s.value, 0) for s in OPEN_STATUSES),
            "overdue": db.scalar(select(func.count(Case.id)).where(Case.status.in_([s.value for s in OPEN_STATUSES]), Case.due_at < t)) or 0,
            "paid_today": db.scalar(select(func.count(Case.id)).where(Case.paid_at >= today)) or 0,
        },
        "revenue": {
            "today": db.scalar(paid.where(Payment.approved_at >= today)) or 0,
            "d7": db.scalar(paid.where(Payment.approved_at >= week)) or 0,
            "total": db.scalar(paid) or 0,
        },
        "kpi": kpis(db, month),
        "status_labels": {s.value: STATUS_LABEL[s] for s in CaseStatus},
    }


def kpis(db: Session, since) -> dict:
    """기획서 핵심 관리지표(최근 30일): 건당 검수시간 45분 이하, 납기 준수율 95%, T1→후속 전환율 25%."""
    reviewed = db.scalars(select(Case.review_seconds).where(Case.approved_at >= since, Case.review_seconds.is_not(None))).all()
    delivered = db.scalars(select(Case).where(Case.delivered_at >= since)).all()
    on_time = [c for c in delivered if c.due_at and aware(c.delivered_at) <= aware(c.due_at)]
    finished = db.scalar(select(func.count(Case.id)).where(Case.status == CaseStatus.DELIVERED)) or 0
    followups = db.scalar(select(func.count(Case.id)).where(Case.parent_case_id.is_not(None), Case.paid_at.is_not(None))) or 0
    return {
        "avg_review_minutes": round(sum(reviewed) / len(reviewed) / 60, 1) if reviewed else None,
        "reviewed_30d": len(reviewed),
        "on_time_rate": round(len(on_time) / len(delivered) * 100) if delivered else None,
        "delivered_30d": len(delivered),
        "followup_rate": round(followups / finished * 100) if finished else None,
        "followups": followups,
    }


# ---------- 통계 리포트 -------------------------------------------------------
# 기간별 추이·구성. 매출 정보라 관리자만. 날짜는 한국 시각 기준으로 묶는다.

def _bucket(dt, unit: str) -> str:
    d = aware(dt).astimezone(KST).date()
    if unit == "week":
        d = d - timedelta(days=d.weekday())  # 월요일 시작
    if unit == "month":
        return d.strftime("%Y-%m")
    return d.isoformat()


def _buckets(since, unit: str) -> list[str]:
    keys: list[str] = []
    d = aware(since).astimezone(KST).date()
    end = now().astimezone(KST).date()
    while d <= end:
        k = _bucket(datetime.combine(d, time.min, tzinfo=KST), unit)
        if k not in keys:
            keys.append(k)
        d += timedelta(days=1)
    return keys


@router.get("/stats/report")
def stats_report(days: int = Query(default=30, ge=7, le=366), _: User = Depends(get_admin_user), db: Session = Depends(get_db)) -> dict:
    since = kst_day_start(days - 1)
    unit = "day" if days <= 31 else "week" if days <= 120 else "month"
    keys = _buckets(since, unit)
    series = {k: {"key": k, "revenue": 0, "charges": 0, "refunds": 0, "signups": 0, "paid_cases": 0} for k in keys}

    def add(dt, field: str, v: int = 1) -> None:
        k = _bucket(dt, unit)
        if k in series:
            series[k][field] += v

    pays = db.scalars(select(Payment).where(Payment.approved_at >= since)).all()
    for p in pays:
        if p.approved_at:
            add(p.approved_at, "charges" if p.charge_id else "revenue", p.amount)
    refunds = db.scalars(select(Payment).where(Payment.status == "canceled", Payment.canceled_at >= since)).all()
    for p in refunds:
        add(p.canceled_at, "refunds", p.amount)
    signups = db.scalars(select(User).where(User.created_at >= since)).all()
    for u in signups:
        add(u.created_at, "signups")
    paid_cases = db.scalars(select(Case).where(Case.paid_at >= since)).all()
    for c in paid_cases:
        add(c.paid_at, "paid_cases")

    gross = sum(p.amount for p in pays if p.approved_at)
    refunded = sum(p.amount for p in refunds)

    # 상품·방식별(이 기간에 결제된 사건 기준, 본 결제 금액)
    by_service: dict[str, dict] = {}
    by_track: dict[str, dict] = {}
    for c in paid_cases:
        prod = get_product(c.service_slug)
        row = by_service.setdefault(c.service_slug, {"slug": c.service_slug, "name": prod.name if prod else c.service_slug, "count": 0, "amount": 0})
        row["count"] += 1
        row["amount"] += c.total
        tk = c.track if c.track in ("self", "atty") else "other"
        t = by_track.setdefault(tk, {"track": tk, "count": 0, "amount": 0})
        t["count"] += 1
        t["amount"] += c.total

    # 접수 흐름(이 기간에 문진을 제출한 사건 기준, 결제 대기 자동 취소 포함)
    created = db.scalars(select(Case).where(Case.created_at >= since)).all()
    funnel = [
        {"key": "created", "label": "문진 제출", "count": len(created)},
        {"key": "paid", "label": "결제", "count": sum(1 for c in created if c.paid_at)},
        {"key": "accepted", "label": "수임 확정", "count": sum(1 for c in created if c.accepted_at)},
        {"key": "delivered", "label": "발송 완료", "count": sum(1 for c in created if c.delivered_at)},
    ]
    rejected = sum(1 for c in created if c.rejected_at)

    delivered = db.scalars(select(Case).where(Case.delivered_at >= since, Case.paid_at.is_not(None))).all()
    lead = [(aware(c.delivered_at) - aware(c.paid_at)).total_seconds() / 86400 for c in delivered]

    providers: dict[str, int] = {}
    for u in signups:
        providers[u.social_provider] = providers.get(u.social_provider, 0) + 1

    return {
        "days": days, "unit": unit, "since": since,
        "totals": {
            "gross": gross, "refunds": refunded, "net": gross - refunded,
            "paid_cases": len(paid_cases), "avg_order": round(sum(c.total for c in paid_cases) / len(paid_cases)) if paid_cases else None,
            "signups": len(signups), "signups_onboarded": sum(1 for u in signups if u.onboarded_at),
            "rejected": rejected, "avg_lead_days": round(sum(lead) / len(lead), 1) if lead else None, "delivered": len(lead),
        },
        "series": list(series.values()),
        "by_service": sorted(by_service.values(), key=lambda r: (-r["amount"], -r["count"])),
        "by_track": sorted(by_track.values(), key=lambda r: ["self", "atty", "other"].index(r["track"])),
        "funnel": funnel,
        "providers": providers,
    }


# ---------- 주문·결제 ---------------------------------------------------------

PAY_STATUS_LABEL = {"ready": "결제 대기", "done": "결제 완료", "canceled": "환불·취소", "failed": "실패"}


@router.get("/payments")
def list_payments(
    q: str | None = None,
    status_: str | None = Query(default=None, alias="status"),
    kind: str | None = Query(default=None, pattern="^(case|charge)$"),
    days: int | None = Query(default=None, ge=1, le=3660),
    page: int = Query(default=1, ge=1),
    _: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
) -> dict:
    """결제 한 건 = 한 줄(사건 본 결제와 추가 요금 결제 모두). 결제창을 열기만 한 대기 건은 기본 목록에서 뺀다."""
    stmt = select(Payment).join(Case, Case.id == Payment.case_id)
    if status_:
        stmt = stmt.where(Payment.status == status_)
    else:
        stmt = stmt.where(Payment.status != "ready")
    if kind == "case":
        stmt = stmt.where(Payment.charge_id.is_(None))
    elif kind == "charge":
        stmt = stmt.where(Payment.charge_id.is_not(None))
    if days:
        stmt = stmt.where(Payment.created_at >= kst_day_start(days - 1))
    if q:
        like = f"%{q.strip()}%"
        digits = "".join(ch for ch in q if ch.isdigit())
        conds = [Payment.order_id.ilike(like), Case.service_name.ilike(like), Case.opponent_name.ilike(like)]
        if digits:
            conds.append(Case.id == int(digits[-5:]))
        stmt = stmt.where(or_(*conds))
    sub = stmt.subquery()
    total = db.scalar(select(func.count()).select_from(sub)) or 0
    summary = {
        st: {"count": n, "amount": amt or 0}
        for st, n, amt in db.execute(select(sub.c.status, func.count(), func.sum(sub.c.amount)).group_by(sub.c.status)).all()
    }
    rows = db.scalars(stmt.order_by(Payment.id.desc()).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)).all()
    items = []
    for p in rows:
        c = p.case
        client = db.get(User, c.user_id)
        items.append({
            "id": p.id, "order_id": p.order_id, "amount": p.amount, "status": p.status, "status_label": PAY_STATUS_LABEL.get(p.status, p.status),
            "method": p.method, "simulated": p.simulated, "receipt_url": p.receipt_url,
            "created_at": p.created_at, "approved_at": p.approved_at, "canceled_at": p.canceled_at, "cancel_reason": p.cancel_reason,
            "kind": "charge" if p.charge_id else "case", "charge_label": p.charge.label if p.charge else None,
            "case_id": c.id, "case_no": c.case_no, "service_name": c.service_name,
            "client_name": (c.intake or {}).get("client_name") or (client.name if client else None),
        })
    return {"items": items, "summary": summary, "status_labels": PAY_STATUS_LABEL, **page_meta(total, page)}


# ---------- 회원 -------------------------------------------------------------


def user_row(u: User) -> dict:
    return {
        "id": u.id, "name": u.name, "phone": mask_phone(u.phone), "email": u.email, "social_provider": u.social_provider,
        "status": u.status, "is_admin": u.is_admin, "is_lawyer": u.is_lawyer,
        "created_at": u.created_at, "last_login_at": u.last_login_at,
    }


@router.get("/users")
def list_users(
    q: str | None = None,
    status_: str | None = Query(default=None, alias="status"),
    role: str | None = None,
    page: int = Query(default=1, ge=1),
    _: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(User)
    if q:
        like = f"%{q.strip()}%"
        digits = "".join(ch for ch in q if ch.isdigit())
        conds = [User.name.ilike(like), User.email.ilike(like)]
        if digits:
            conds.append(User.phone.like(f"%{digits}%"))
        if q.strip().isdigit():
            conds.append(User.id == int(q.strip()))
        stmt = stmt.where(or_(*conds))
    if status_ == "active":
        stmt = stmt.where(User.onboarded_at.is_not(None), User.is_active.is_(True))
    elif status_ == "pending":
        stmt = stmt.where(User.onboarded_at.is_(None), User.is_active.is_(True))
    elif status_ == "suspended":
        stmt = stmt.where(User.suspended_at.is_not(None))
    elif status_ == "withdrawn":
        stmt = stmt.where(User.withdrawn_at.is_not(None))
    if role == "staff":
        stmt = stmt.where(or_(User.is_admin.is_(True), User.is_lawyer.is_(True)))
    elif role == "lawyer":
        stmt = stmt.where(User.is_lawyer.is_(True))
    elif role == "admin":
        stmt = stmt.where(User.is_admin.is_(True))
    elif role == "customer":
        stmt = stmt.where(User.is_admin.is_(False), User.is_lawyer.is_(False))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(User.id.desc()).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)).all()
    return {"items": [user_row(u) for u in rows], **page_meta(total, page)}


@router.get("/users/{user_id}")
def user_detail(user_id: int, request: Request, admin: User = Depends(get_admin_user), db: Session = Depends(get_db)) -> dict:
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="회원을 찾을 수 없습니다.")
    # 전체 연락처 등 개인정보를 보는 행위 자체를 기록한다
    record(db, "user.view", actor_id=admin.id, target_type="user", target_id=u.id, request=request)
    db.commit()
    cases = db.scalars(select(Case).where(Case.user_id == u.id).order_by(Case.id.desc())).all()
    return {
        **user_row(u), "phone": u.phone,
        "terms_agreed_at": u.terms_agreed_at, "privacy_agreed_at": u.privacy_agreed_at,
        "marketing_consent": u.marketing_consent, "marketing_consent_at": u.marketing_consent_at,
        "onboarded_at": u.onboarded_at, "suspended_at": u.suspended_at, "withdrawn_at": u.withdrawn_at,
        "cases": [case_row(c, db) for c in cases],
        "logs": logs_for(db, "user", u.id),
    }


@router.post("/users/{user_id}/suspend")
def suspend(user_id: int, payload: ReasonIn, request: Request, admin: User = Depends(get_admin_user), db: Session = Depends(get_db)) -> dict:
    u = db.get(User, user_id)
    if u is None or u.withdrawn_at:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="정지할 수 있는 회원이 아닙니다.")
    if u.id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="본인 계정은 정지할 수 없습니다.")
    u.is_active, u.suspended_at = False, now()
    u.token_version += 1  # 로그인 중인 세션도 즉시 끊는다
    record(db, "user.suspend", actor_id=admin.id, target_type="user", target_id=u.id, reason=payload.reason, request=request)
    db.commit()
    return user_row(u)


@router.post("/users/{user_id}/unsuspend")
def unsuspend(user_id: int, payload: ReasonIn, request: Request, admin: User = Depends(get_admin_user), db: Session = Depends(get_db)) -> dict:
    u = db.get(User, user_id)
    if u is None or u.withdrawn_at or not u.suspended_at:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="정지된 회원이 아닙니다.")
    u.is_active, u.suspended_at = True, None
    record(db, "user.unsuspend", actor_id=admin.id, target_type="user", target_id=u.id, reason=payload.reason, request=request)
    db.commit()
    return user_row(u)


@router.post("/users/{user_id}/roles")
def set_roles(user_id: int, payload: RolesIn, request: Request, admin: User = Depends(get_admin_user), db: Session = Depends(get_db)) -> dict:
    u = db.get(User, user_id)
    if u is None or not u.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="권한을 줄 수 있는 회원이 아닙니다.")
    if u.id == admin.id and payload.is_admin is False:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="본인의 관리자 권한은 해제할 수 없습니다(다른 관리자가 해야 합니다).")
    if not u.is_onboarded:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="가입을 마친(실명 확인된) 회원에게만 권한을 줄 수 있습니다.")
    before = {"is_admin": u.is_admin, "is_lawyer": u.is_lawyer}
    if payload.is_admin is not None:
        u.is_admin = payload.is_admin
    if payload.is_lawyer is not None:
        u.is_lawyer = payload.is_lawyer
    record(db, "user.roles", actor_id=admin.id, target_type="user", target_id=u.id, reason=payload.reason,
           detail={"before": before, "after": {"is_admin": u.is_admin, "is_lawyer": u.is_lawyer}}, request=request)
    db.commit()
    return user_row(u)


# ---------- 사건 -------------------------------------------------------------


def case_row(c: Case, db: Session) -> dict:
    client = db.get(User, c.user_id)
    lawyer = db.get(User, c.lawyer_id) if c.lawyer_id else None
    return {
        "id": c.id, "case_no": c.case_no, "service_slug": c.service_slug, "service_name": c.service_name, "track": c.track,
        "status": c.status, "status_label": c.status_label, "client_name": (c.intake or {}).get("client_name") or (client.name if client else None),
        "opponent_name": c.opponent_name, "total": c.total, "lawyer_name": lawyer.name if lawyer else None,
        "created_at": c.created_at, "paid_at": c.paid_at, "due_at": c.due_at,
        "overdue": bool(c.due_at and c.status in [s.value for s in OPEN_STATUSES] and aware(c.due_at) < now()),
    }


def logs_for(db: Session, target_type: str, target_id: int) -> list[dict]:
    rows = db.execute(
        select(AuditLog, User.name).outerjoin(User, User.id == AuditLog.actor_id)
        .where(AuditLog.target_type == target_type, AuditLog.target_id == target_id).order_by(AuditLog.id.desc()).limit(200)
    ).all()
    return [{"id": a.id, "action": a.action, "actor_name": n, "reason": a.reason, "detail": a.detail, "created_at": a.created_at} for a, n in rows]


def staff_case(db: Session, case_id: int) -> Case:
    c = db.get(Case, case_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="사건을 찾을 수 없습니다.")
    return c


def require(c: Case, *allowed: CaseStatus) -> None:
    if c.status not in [s.value for s in allowed]:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=f"현재 상태({c.status_label})에서는 할 수 없는 작업입니다.")


@router.get("/cases")
def list_cases(
    q: str | None = None,
    status_: str | None = Query(default=None, alias="status"),
    mine: bool = False,
    page: int = Query(default=1, ge=1),
    staff: User = Depends(get_staff_user),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(Case).where(Case.status != CaseStatus.CANCELED)
    if status_ == "open":
        stmt = stmt.where(Case.status.in_([s.value for s in OPEN_STATUSES]))
    elif status_:
        stmt = stmt.where(Case.status == status_)
    if mine:
        stmt = stmt.where(Case.lawyer_id == staff.id)
    if q:
        like = f"%{q.strip()}%"
        digits = "".join(ch for ch in q if ch.isdigit())
        conds = [Case.opponent_name.ilike(like), Case.service_name.ilike(like)]
        if digits:
            # 사건번호 LS261023-00012 의 뒤 숫자로 찾기
            conds.append(Case.id == int(digits[-5:]))
        stmt = stmt.where(or_(*conds))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    # 마감이 급한 순서 → 최신순
    rows = db.scalars(stmt.order_by(Case.due_at.is_(None), Case.due_at, Case.id.desc()).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)).all()
    return {"items": [case_row(c, db) for c in rows], **page_meta(total, page)}


@router.get("/cases/{case_id}")
def case_detail(case_id: int, request: Request, staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    c = staff_case(db, case_id)
    # 실제 검수시간 측정 — 변호사가 검수 대기 사건을 처음 연 시각부터 잰다
    if staff.is_lawyer and c.status == CaseStatus.LAWYER_REVIEW and c.review_started_at is None:
        c.review_started_at = now()
    record(db, "case.view", actor_id=staff.id, target_type="case", target_id=c.id, request=request)
    db.commit()
    parent = db.get(Case, c.parent_case_id) if c.parent_case_id else None
    children = db.scalars(select(Case).where(Case.parent_case_id == c.id, Case.status != CaseStatus.CANCELED)).all()
    notes = db.scalars(select(Notification).where(Notification.case_id == c.id).order_by(Notification.id.desc())).all()
    client = db.get(User, c.user_id)
    reviewer = db.get(User, c.reviewer_id) if c.reviewer_id else None
    product = get_product(c.service_slug)
    return {
        **case_row(c, db),
        "intake": c.intake, "claim_amount": c.claim_amount, "fee": c.fee, "vat": c.vat, "costs": c.costs, "source": c.source,
        "client": {"id": client.id, "name": client.name, "phone": client.phone, "email": client.email} if client else None,
        "lawyer_id": c.lawyer_id, "reviewer_name": reviewer.name if reviewer else None,
        "approved_file_id": c.approved_file_id, "review_checklist": c.review_checklist,
        "checklist": list(product.checklist_for(c.track)) if product else [],
        # 서면 파일 id → 그 파일을 만든 초안 버전(초안에서 확정한 파일은 '초안 vN 미리보기'로 검수한다)
        "doc_drafts": _doc_drafts(db, c.id),
        "reject_reason": c.reject_reason, "delivery_note": c.delivery_note,
        "accepted_at": c.accepted_at, "submitted_at": c.submitted_at, "approved_at": c.approved_at,
        "delivered_at": c.delivered_at, "rejected_at": c.rejected_at,
        "files": [{**file_dict(f), "sha256": f.sha256} for f in c.files],
        "payments": [{"id": p.id, "order_id": p.order_id, "amount": p.amount, "status": p.status, "method": p.method, "simulated": p.simulated,
                      "approved_at": p.approved_at, "canceled_at": p.canceled_at, "cancel_reason": p.cancel_reason} for p in c.payments],
        "conflicts": find_conflicts(db, c),
        "consents": c.consents, "quote_note": c.quote_note, "review_seconds": c.review_seconds,
        "parent": {"id": parent.id, "case_no": parent.case_no, "service_name": parent.service_name} if parent else None,
        "children": [{"id": x.id, "case_no": x.case_no, "service_name": x.service_name, "status_label": x.status_label} for x in children],
        "notifications": [{"id": n.id, "event": n.event, "channel": n.channel, "to": n.to, "status": n.status, "error": n.error, "created_at": n.created_at} for n in notes],
        "is_quote": bool(product and product.is_quote),
        "units": c.units, "retainer": retainer_state(c), "retainer_record": c.retainer,
        "charges": [charge_dict(x) for x in c.charges],
        "addons": [{"key": a.key, "label": a.label, "per": a.per, "options": a.options} for a in (product.addons if product else ())],
        "logs": logs_for(db, "case", c.id),
    }


@router.get("/lawyers")
def lawyers(_: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(User).where(User.is_lawyer.is_(True), User.is_active.is_(True)).order_by(User.name)).all()
    load = dict(db.execute(select(Case.lawyer_id, func.count(Case.id)).where(Case.status.in_([s.value for s in OPEN_STATUSES])).group_by(Case.lawyer_id)).all())
    # has_signature — 수임 확정 때 서명을 아직 등록하지 않은 변호사면 먼저 등록하라고 안내한다(서면 서명란에 들어간다)
    return [{"id": u.id, "name": u.name, "open_cases": load.get(u.id, 0), "limit": settings.MAX_OPEN_CASES_PER_LAWYER,
             "has_signature": bool(u.signature_file)} for u in rows]


@router.post("/cases/{case_id}/accept")
def accept(case_id: int, payload: AcceptIn, request: Request, staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    """수임 확정 — 담당 변호사 배정 + 표준 납기 설정. 수임 판단은 변호사가 한다(기획서 IX 원칙 2)."""
    c = staff_case(db, case_id)
    require(c, CaseStatus.REVIEWING)
    if not staff.is_lawyer:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="수임 확정은 변호사만 할 수 있습니다.")
    lawyer = db.get(User, payload.lawyer_id)
    if lawyer is None or not lawyer.is_lawyer or not lawyer.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="담당 변호사를 선택해 주세요.")
    # 1인당 처리 한도(기획서 IX 원칙 3) — 검수가 형식화되지 않도록 진행 건수에 상한을 둔다
    load = db.scalar(select(func.count(Case.id)).where(Case.lawyer_id == lawyer.id, Case.status.in_([s.value for s in OPEN_STATUSES]))) or 0
    if load >= settings.MAX_OPEN_CASES_PER_LAWYER:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=f"{lawyer.name} 변호사는 진행 중 사건이 한도({settings.MAX_OPEN_CASES_PER_LAWYER}건)에 찼습니다. 다른 변호사에게 배정해 주세요.")
    product = get_product(c.service_slug)
    c.status, c.lawyer_id, c.accepted_at = CaseStatus.IN_PROGRESS, lawyer.id, now()
    c.due_at = add_business_days(c.accepted_at, product.turnaround_days if product else 5)
    record(db, "case.accept", actor_id=staff.id, target_type="case", target_id=c.id,
           detail={"lawyer_id": lawyer.id, "conflicts_shown": len(find_conflicts(db, c)), "due_at": c.due_at.isoformat()}, request=request)
    db.commit()
    notify(db, db.get(User, c.user_id), "accepted", c)
    if product and product.needs_retainer(c.track):
        notify(db, db.get(User, c.user_id), "retainer", c)
    return case_row(c, db)


@router.post("/cases/{case_id}/reject")
def reject(case_id: int, payload: ReasonIn, request: Request, staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    """수임 불성립 → 전액 환불(기획서 VII "수임 불성립 시 전액 반환 원칙")."""
    c = staff_case(db, case_id)
    require(c, CaseStatus.REVIEWING)
    if not staff.is_lawyer:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="수임 불성립 판단은 변호사만 할 수 있습니다.")
    for p in c.payments:
        if p.status != "done":
            continue
        if not p.simulated:
            p.raw = {**(p.raw or {}), "cancel": toss.cancel(p.payment_key or "", f"수임 불성립: {payload.reason}")}
        p.status, p.canceled_at, p.cancel_reason = "canceled", now(), payload.reason
    c.status, c.rejected_at, c.reject_reason = CaseStatus.REJECTED, now(), payload.reason
    record(db, "case.reject", actor_id=staff.id, target_type="case", target_id=c.id, reason=payload.reason, request=request)
    db.commit()
    notify(db, db.get(User, c.user_id), "rejected", c)
    return case_row(c, db)


@router.post("/cases/{case_id}/files")
def upload_document(
    case_id: int, request: Request, kind: str = Form("document"), file: UploadFile = File(...),
    staff: User = Depends(get_staff_user), db: Session = Depends(get_db),
) -> dict:
    c = staff_case(db, case_id)
    if kind not in ("document", "evidence"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="파일 종류가 올바르지 않습니다.")
    if kind == "document":
        # 서면은 준비 단계에서만 바꿀 수 있다 — 검수 이후에 파일을 바꿔치기할 수 없게
        require(c, CaseStatus.IN_PROGRESS)
    stored, size, digest = storage.save(file)
    f = CaseFile(case_id=c.id, kind=kind, filename=(file.filename or "file")[:255], stored_name=stored, content_type=file.content_type, size=size, sha256=digest, uploaded_by=staff.id)
    db.add(f)
    db.flush()
    record(db, "file.upload", actor_id=staff.id, target_type="case", target_id=c.id, detail={"file_id": f.id, "kind": kind, "filename": f.filename, "sha256": digest}, request=request)
    db.commit()
    return file_dict(f)


@router.post("/cases/{case_id}/submit-review")
def submit_review(case_id: int, request: Request, staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    c = staff_case(db, case_id)
    require(c, CaseStatus.IN_PROGRESS)
    if not any(f.kind == "document" for f in c.files):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="검수 요청 전에 서면 파일을 올려 주세요.")
    c.status, c.submitted_at = CaseStatus.LAWYER_REVIEW, now()
    record(db, "case.submit_review", actor_id=staff.id, target_type="case", target_id=c.id, request=request)
    db.commit()
    return case_row(c, db)


def _doc_drafts(db: Session, case_id: int) -> dict[str, int]:
    """서면 파일 id → 그 파일을 만든 초안 버전(초안에서 확정한 파일만)."""
    rows = db.scalars(select(AuditLog).where(AuditLog.action == "draft.adopt", AuditLog.target_type == "case", AuditLog.target_id == case_id)).all()
    return {str(a.detail["file_id"]): int(a.detail["version"]) for a in rows if a.detail and a.detail.get("file_id")}


def check_approve(c, staff: User, checklist: list[str]) -> set[str]:
    """검수 완료 전제 — 변호사만, (필요한 상품이면) 의뢰인 수임약정 서명, 체크리스트 전 항목. 확인한 항목 집합을 돌려준다."""
    if not staff.is_lawyer:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="검수 완료는 변호사만 할 수 있습니다.")
    product = get_product(c.service_slug)
    if product and product.needs_retainer(c.track) and not c.retainer:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="의뢰인이 전자 수임약정에 아직 서명하지 않았습니다. 서명 후 검수를 마칠 수 있습니다.")
    required = set(product.checklist_for(c.track) if product else ())
    if not required.issubset(set(checklist)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="검수 체크리스트를 모두 확인해 주세요.")
    return required


def do_approve(db: Session, c, staff: User, required: set[str], request: Request, background: BackgroundTasks) -> None:
    """검수 완료 처리 — 승인한 서면(최신본)을 고정한다. 서면 준비 단계에서 변호사가 바로 마치면 검수 요청을 겸한다."""
    # 검수 대상이 초안에서 확정한 파일이면, 그 뒤 바뀐 값(의뢰인 서명 정보 등)으로 다시 만들어 그것을 최종본으로
    from app.api.drafts import refresh_adopted

    refresh_adopted(db, c, staff, request)
    direct = c.status == CaseStatus.IN_PROGRESS
    if direct:
        c.submitted_at = now()
        record(db, "case.submit_review", actor_id=staff.id, target_type="case", target_id=c.id, detail={"direct": True}, request=request)
    doc = max((f for f in c.files if f.kind == "document"), key=lambda f: f.id)
    started = c.review_started_at or c.submitted_at
    elapsed = int((now() - aware(started)).total_seconds()) if started else None
    c.review_seconds = elapsed
    c.status, c.reviewer_id, c.approved_at, c.approved_file_id, c.review_checklist = CaseStatus.APPROVED, staff.id, now(), doc.id, sorted(required)
    record(db, "case.approve", actor_id=staff.id, target_type="case", target_id=c.id,
           detail={"file_id": doc.id, "sha256": doc.sha256, "review_seconds": elapsed, "direct": direct}, request=request)
    db.commit()
    notify(db, db.get(User, c.user_id), "approved", c)  # 발송 전에 의뢰인이 확정 서면을 확인하게
    # 최종본에서 배우기(예시 서면 검토 대기에 넣기·AI 초안과 비교) — 응답 뒤 백그라운드, 실패해도 검수에는 영향 없음
    from app.drafting.learn import run_after_approve

    background.add_task(run_after_approve, db.get_bind(), c.id)


@router.post("/cases/{case_id}/approve")
def approve(case_id: int, payload: ApproveIn, request: Request, background: BackgroundTasks,
            staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    """검수 완료 — 변호사만, 체크리스트 전 항목 확인 필수. 변호사는 서면 준비 단계에서 검수 요청 없이 바로 마칠 수 있다."""
    c = staff_case(db, case_id)
    if c.status not in (CaseStatus.LAWYER_REVIEW, CaseStatus.IN_PROGRESS):
        require(c, CaseStatus.LAWYER_REVIEW)
    required = check_approve(c, staff, payload.checklist)
    if not any(f.kind == "document" for f in c.files):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="검수할 서면 파일이 없습니다. 서면을 먼저 확정하거나 올려 주세요.")
    do_approve(db, c, staff, required, request, background)
    return case_row(c, db)


@router.post("/cases/{case_id}/send-back")
def send_back(case_id: int, payload: ReasonIn, request: Request, staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    """검수 반려 — 반려 사유는 템플릿·문진 개선 데이터가 된다."""
    c = staff_case(db, case_id)
    require(c, CaseStatus.LAWYER_REVIEW)
    if not staff.is_lawyer:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="검수 반려는 변호사만 할 수 있습니다.")
    c.status, c.review_started_at = CaseStatus.IN_PROGRESS, None
    record(db, "case.send_back", actor_id=staff.id, target_type="case", target_id=c.id, reason=payload.reason, request=request)
    db.commit()
    return case_row(c, db)


@router.post("/cases/{case_id}/deliver")
def deliver(case_id: int, payload: DeliverIn, request: Request, staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    c = staff_case(db, case_id)
    require(c, CaseStatus.APPROVED)
    if not c.approved_file_id:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="검수 승인된 서면이 없습니다.")
    c.status, c.delivered_at, c.delivery_note = CaseStatus.DELIVERED, now(), payload.note
    record(db, "case.deliver", actor_id=staff.id, target_type="case", target_id=c.id, reason=payload.note, request=request)
    db.commit()
    notify(db, db.get(User, c.user_id), "delivered", c)
    return case_row(c, db)


@router.post("/cases/{case_id}/delivery-note")
def edit_delivery_note(case_id: int, payload: DeliverIn, request: Request, staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    """발송·제출 내역 고치기(등기번호·접수번호를 잘못 적은 경우) — 고친 전후를 기록에 남긴다. 고객 알림은 다시 보내지 않는다."""
    c = staff_case(db, case_id)
    require(c, CaseStatus.DELIVERED)
    before = c.delivery_note
    if (payload.note or "").strip() == (before or "").strip():
        return case_row(c, db)
    c.delivery_note = payload.note.strip()
    record(db, "case.delivery_note", actor_id=staff.id, target_type="case", target_id=c.id,
           detail={"before": before, "after": c.delivery_note}, request=request)
    db.commit()
    return case_row(c, db)


@router.post("/cases/{case_id}/charges")
def create_charge(case_id: int, payload: ChargeIn, request: Request, staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    """추가 요금 청구(기일·조사 출석) — 금액은 catalog 의 정찰가 선택지로만. 고객이 내 사건에서 결제한다."""
    c = staff_case(db, case_id)
    if c.status not in (CaseStatus.IN_PROGRESS, CaseStatus.LAWYER_REVIEW, CaseStatus.APPROVED, CaseStatus.DELIVERED):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="수임이 확정된 사건에만 추가 요금을 청구할 수 있습니다.")
    if not staff.is_lawyer:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="추가 요금 청구는 변호사만 할 수 있습니다.")
    product = get_product(c.service_slug)
    addon = product.addon(payload.addon) if product else None
    if addon is None or payload.option not in addon.options:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="이 상품에 정해진 추가 요금이 아닙니다.")
    fee, vat = split_vat(addon.options[payload.option])
    ch = Charge(case_id=c.id, addon=addon.key, option=payload.option, label=f"{addon.label} ({payload.option})",
                note=payload.note, fee=fee, vat=vat, total=fee + vat, created_by=staff.id)
    db.add(ch)
    db.flush()
    record(db, "case.charge", actor_id=staff.id, target_type="case", target_id=c.id, reason=payload.note,
           detail={"charge_id": ch.id, "addon": addon.key, "option": payload.option, "total": ch.total}, request=request)
    db.commit()
    notify(db, db.get(User, c.user_id), "charge", c)
    return charge_dict(ch)


@router.post("/cases/{case_id}/charges/{charge_id}/cancel")
def cancel_charge(case_id: int, charge_id: int, payload: ReasonIn, request: Request, staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    """결제 전 청구만 취소한다(결제 후 환불은 결제사 취소로 따로 처리)."""
    c = staff_case(db, case_id)
    ch = db.get(Charge, charge_id)
    if ch is None or ch.case_id != c.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="청구를 찾을 수 없습니다.")
    if ch.status != "pending":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="결제 전 청구만 취소할 수 있습니다.")
    ch.status = "canceled"
    record(db, "case.charge_cancel", actor_id=staff.id, target_type="case", target_id=c.id, reason=payload.reason, detail={"charge_id": ch.id}, request=request)
    db.commit()
    return charge_dict(ch)


@router.post("/cases/{case_id}/quote")
def send_quote(case_id: int, payload: QuoteIn, request: Request, staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    """심화 사건(개별 견적) — 변호사가 금액과 안내를 정하면 결제 대기로 돌아가 고객이 결제한다. 결제 후 다시 수임 검토."""
    c = staff_case(db, case_id)
    require(c, CaseStatus.REVIEWING)
    product = get_product(c.service_slug)
    if not product or not product.is_quote or c.paid_at:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="개별 견적 사건에만 견적을 보낼 수 있습니다.")
    if not staff.is_lawyer:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="견적은 변호사만 정할 수 있습니다.")
    c.fee, c.vat = payload.fee, payload.fee // 10
    c.total, c.costs, c.quote_note, c.status = c.fee + c.vat, [], payload.note, CaseStatus.PENDING_PAYMENT
    record(db, "case.quote", actor_id=staff.id, target_type="case", target_id=c.id, reason=payload.note, detail={"fee": c.fee}, request=request)
    db.commit()
    notify(db, db.get(User, c.user_id), "quoted", c)
    return case_row(c, db)


@router.post("/cases/{case_id}/citations")
def check_citations(case_id: int, payload: CitationIn, request: Request, staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    """서면의 인용 부분을 붙여 넣으면 판례 번호·법령명의 실존 여부를 조회한다. 결과는 처리 기록에 남긴다."""
    c = staff_case(db, case_id)
    items = citations.check(payload.text)
    record(db, "case.citations", actor_id=staff.id, target_type="case", target_id=c.id,
           detail={"found": sum(i["status"] == "found" for i in items), "not_found": [i["ref"] for i in items if i["status"] == "not_found"],
                   "unknown": sum(i["status"] == "unknown" for i in items)}, request=request)
    db.commit()
    return {"items": items, "api_configured": bool(settings.LAW_API_OC)}


@router.post("/cases/{case_id}/notes")
def add_note(case_id: int, payload: NoteIn, request: Request, staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    c = staff_case(db, case_id)
    record(db, "case.note", actor_id=staff.id, target_type="case", target_id=c.id, reason=payload.text, request=request)
    db.commit()
    return {"status": "ok"}


# ---------- 이해충돌 명단 ------------------------------------------------------


@router.get("/conflict-list")
def conflict_list(admin: User = Depends(get_admin_user), db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(ConflictParty).order_by(ConflictParty.id).limit(20)).all()
    return {"count": db.scalar(select(func.count(ConflictParty.id))) or 0,
            "updated_at": db.scalar(select(func.max(ConflictParty.created_at))),
            "sample": [{"name": r.name, "role": r.role, "note": r.note} for r in rows]}


@router.post("/conflict-list")
def upload_conflict_list(request: Request, file: UploadFile = File(...), admin: User = Depends(get_admin_user), db: Session = Depends(get_db)) -> dict:
    """법인 본체의 의뢰인·상대방 명단 CSV(열: 이름, 구분, 메모)로 명단을 통째로 교체한다."""
    raw = file.file.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="5MB 이하 CSV 만 올릴 수 있습니다.")
    text = None
    for enc in ("utf-8-sig", "cp949"):  # 엑셀에서 저장한 CSV 는 cp949 인 경우가 많다
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="CSV 인코딩을 읽지 못했습니다(UTF-8 또는 CP949).")
    rows = []
    for i, r in enumerate(csv.reader(io.StringIO(text))):
        if not r or not r[0].strip() or (i == 0 and r[0].strip() in ("이름", "성명", "name")):
            continue
        key = name_key(r[0])
        if key:
            rows.append(ConflictParty(name=r[0].strip()[:100], key=key, role=(r[1].strip()[:30] if len(r) > 1 and r[1].strip() else None),
                                      note=(r[2].strip() if len(r) > 2 and r[2].strip() else None), imported_by=admin.id))
    if not rows:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="읽을 수 있는 이름이 없습니다. 첫 열에 이름을 넣어 주세요.")
    db.query(ConflictParty).delete()
    db.add_all(rows)
    record(db, "conflict_list.replace", actor_id=admin.id, detail={"count": len(rows), "filename": file.filename}, request=request)
    db.commit()
    return {"count": len(rows)}


# ---------- 감사 로그 ---------------------------------------------------------


@router.get("/audit-logs")
def audit_logs(
    action: str | None = None,
    page: int = Query(default=1, ge=1),
    _: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action.like(f"{action}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(AuditLog.id.desc()).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)).all()
    names = {u.id: u.name for u in db.scalars(select(User).where(User.id.in_({r.actor_id for r in rows if r.actor_id}))).all()}
    items = [{"id": r.id, "action": r.action, "actor_id": r.actor_id, "actor_name": names.get(r.actor_id) if r.actor_id else "시스템",
              "target_type": r.target_type, "target_id": r.target_id, "reason": r.reason, "detail": r.detail, "ip": r.ip, "created_at": r.created_at} for r in rows]
    return {"items": items, **page_meta(total, page)}
