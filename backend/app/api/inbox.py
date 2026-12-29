"""관리자 '할 일'과 '새 소식'. 대시보드와 상단 알림이 같이 쓴다(1분마다 다시 읽는다).

할 일 = 지금 직원이 손대야 하는 것만, 급한 순서로. 사건 단계에서 바로 계산하므로 따로 저장하지 않는다
(처리하면 저절로 빠진다). 새 소식 = 고객이 한 일(결제·서명·자료 올림·후기)과 자동 처리 결과를 감사 기록에서 읽는다.
읽음 여부는 화면(브라우저)이 마지막으로 본 시각으로 판단한다 — 서버에는 남기지 않는다.
"""
from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.admin import get_staff_user
from app.core.catalog import get_product
from app.core.database import get_db
from app.core.timeutil import KST, aware, kst_day_start, now
from app.models.audit import AuditLog
from app.models.case import OPEN_STATUSES, Case, CaseFile, CaseStatus, Charge
from app.models.draft import DocumentDraft, DraftExemplar, DraftStyleRule
from app.models.ops import Notification
from app.models.review import Review
from app.models.user import User

router = APIRouter(prefix="/admin", tags=["admin"])

SAMPLES = 4
# 새 소식으로 보여 줄 감사 기록(고객이 한 일 + 자동 처리)
FEED_ACTIONS = {
    "payment.confirm": "결제 완료",
    "case.retainer_sign": "수임약정 서명",
    "file.upload": "자료 올림",
    "review.create": "후기 작성",
    "case.cancel": "신청 취소",
    "draft.generate": "AI 초안 자동 생성",
    "payment.mismatch": "결제 금액 불일치",
    "payment.canceled_external": "결제사에서 취소",
}


def _ago(dt) -> str:
    m = int((now() - aware(dt)).total_seconds() // 60)
    if m < 60:
        return f"{max(m, 1)}분 전"
    if m < 60 * 24:
        return f"{m // 60}시간 전"
    return f"{m // (60 * 24)}일 전"


def _due(dt) -> str:
    d = aware(dt).astimezone(KST)
    return f"납기 {d.month}. {d.day}."


def _sample(c: Case, note: str | None = None) -> dict:
    return {"id": c.id, "case_no": c.case_no, "service": c.service_name, "client": (c.intake or {}).get("client_name"), "note": note}


def _item(key: str, tone: str, title: str, desc: str, href: str, cases: list[tuple[Case, str | None]] | None = None, count: int | None = None) -> dict:
    cases = cases or []
    return {"key": key, "tone": tone, "title": title, "desc": desc, "href": href,
            "count": count if count is not None else len(cases), "cases": [_sample(c, n) for c, n in cases[:SAMPLES]]}


def _needs_sign(c: Case) -> bool:
    p = get_product(c.service_slug)
    return bool(p and p.needs_retainer(c.track) and not c.retainer)


def todo(db: Session, staff: User) -> list[dict]:
    t = now()
    open_ = db.scalars(select(Case).where(Case.status.in_([s.value for s in OPEN_STATUSES])).order_by(Case.due_at.is_(None), Case.due_at, Case.id)).all()
    ids = [c.id for c in open_]
    # 사건별 최신 AI 초안 상태
    latest: dict[int, DocumentDraft] = {}
    if ids:
        for d in db.scalars(select(DocumentDraft).where(DocumentDraft.case_id.in_(ids)).order_by(DocumentDraft.version)).all():
            latest[d.case_id] = d
    has_doc = {cid for (cid,) in db.execute(select(CaseFile.case_id).where(CaseFile.case_id.in_(ids), CaseFile.kind == "document")).all()} if ids else set()

    def draft_note(c: Case) -> str:
        d = latest.get(c.id)
        if c.id in has_doc:
            return "서면 파일 올림 · 검수 요청 전"
        if d is None:
            return "초안 없음"
        return {"generating": "AI 초안 만드는 중", "failed": "AI 초안 실패", "ready": f"초안 v{d.version} 준비됨"}.get(d.status, "")

    items: list[dict] = []
    overdue = [c for c in open_ if c.due_at and aware(c.due_at) < t]
    if overdue:
        items.append(_item("overdue", "urgent", "납기 지난 사건", "표준 납기를 넘겼습니다. 먼저 처리하거나 의뢰인에게 안내해 주세요.",
                           "/admin/cases?status=open", [(c, f"{_due(c.due_at)} · {c.status_label}") for c in overdue]))
    soon_end = kst_day_start(-2)  # 내일 자정(한국 시각)까지
    soon = [c for c in open_ if c.due_at and t <= aware(c.due_at) < soon_end]
    if soon:
        items.append(_item("due_soon", "warn", "오늘·내일 납기", "납기가 다가온 사건입니다.", "/admin/cases?status=open",
                           [(c, f"{_due(c.due_at)} · {c.status_label}") for c in soon]))

    reviewing = [c for c in open_ if c.status == CaseStatus.REVIEWING]
    if reviewing:
        late = any(c.paid_at and t - aware(c.paid_at) > timedelta(hours=24) for c in reviewing)
        rows = []
        for c in reviewing:
            p = get_product(c.service_slug)
            head = "견적 보내기" if p and p.is_quote and not c.total else (f"결제 {_ago(c.paid_at)}" if c.paid_at else "")
            rows.append((c, " · ".join(x for x in (head, draft_note(c) if not (p and p.is_quote) else None) if x)))
        items.append(_item("reviewing", "urgent" if late else "normal", "수임 검토", "이해충돌을 확인하고 수임을 확정하거나 불성립(환불) 처리합니다."
                           + (" 결제 후 하루가 지난 건이 있습니다." if late else ""), "/admin/cases?status=reviewing", rows))

    failed = [c for c in open_ if (d := latest.get(c.id)) is not None and d.status == "failed"]
    if failed:
        items.append(_item("draft_failed", "warn", "AI 초안 생성 실패", "사건 화면에서 'AI 초안 생성'을 다시 눌러 주세요.", "/admin/cases?status=open",
                           [(c, (latest[c.id].error or "")[:40]) for c in failed]))

    drafting = [c for c in open_ if c.status == CaseStatus.IN_PROGRESS]
    if drafting:
        items.append(_item("in_progress", "normal", "서면 준비", "초안을 다듬어 서면 파일을 올리고 검수를 요청합니다.", "/admin/cases?status=in_progress",
                           [(c, " · ".join(x for x in (draft_note(c), "고객 서명 대기" if _needs_sign(c) else None) if x)) for c in drafting]))

    if staff.is_lawyer:
        rv = [c for c in open_ if c.status == CaseStatus.LAWYER_REVIEW]
        if rv:
            items.append(_item("lawyer_review", "normal", "변호사 검수", "체크리스트를 확인하고 승인하거나 반려합니다.", "/admin/cases?status=lawyer_review",
                               [(c, "고객 서명 대기 — 서명 후 승인 가능" if _needs_sign(c) else (f"검수 요청 {_ago(c.submitted_at)}" if c.submitted_at else None)) for c in rv]))

    ap = [c for c in open_ if c.status == CaseStatus.APPROVED]
    if ap:
        items.append(_item("approved", "normal", "발송·제출", "승인된 서면을 발송·제출하고 완료 처리합니다.", "/admin/cases?status=approved",
                           [(c, f"승인 {_ago(c.approved_at)}" if c.approved_at else None) for c in ap]))

    # 고객이 올린 자료 중 그 뒤로 직원이 사건을 열어 보지 않은 것
    if ids:
        ev = db.execute(select(CaseFile.case_id, func.max(CaseFile.created_at), func.count(CaseFile.id))
                        .join(Case, Case.id == CaseFile.case_id)
                        .where(CaseFile.case_id.in_(ids), CaseFile.kind == "evidence", CaseFile.uploaded_by == Case.user_id)
                        .group_by(CaseFile.case_id)).all()
        if ev:
            viewed = dict(db.execute(select(AuditLog.target_id, func.max(AuditLog.created_at))
                                     .join(User, User.id == AuditLog.actor_id)
                                     .where(AuditLog.action == "case.view", AuditLog.target_type == "case",
                                            AuditLog.target_id.in_([r[0] for r in ev]), (User.is_admin | User.is_lawyer))
                                     .group_by(AuditLog.target_id)).all())
            by_id = {c.id: c for c in open_}
            fresh = [(by_id[cid], f"{_ago(last)} 올림") for cid, last, _n in ev
                     if cid in by_id and (viewed.get(cid) is None or aware(viewed[cid]) < aware(last))]
            if fresh:
                items.append(_item("new_evidence", "info", "고객이 새 자료를 올림", "사건을 열면 이 목록에서 빠집니다.", "/admin/cases?status=open", fresh))

    week = t - timedelta(days=7)
    nf = db.execute(select(Notification.case_id, func.count(Notification.id)).where(Notification.status == "failed", Notification.created_at >= week)
                    .group_by(Notification.case_id)).all()
    if nf:
        cs = [db.get(Case, cid) for cid, _ in nf if cid]
        items.append(_item("notify_failed", "warn", "고객 알림 발송 실패", "최근 7일 동안 문자·메일이 가지 않은 사건입니다. 사건 화면 '고객 알림'에서 사유를 확인하세요.",
                           "/admin/cases?status=open", [(c, None) for c in cs if c], count=sum(n for _, n in nf)))

    old_charges = db.scalars(select(Charge).where(Charge.status == "pending", Charge.created_at < t - timedelta(days=3))).all()
    if old_charges:
        items.append(_item("charge_unpaid", "info", "추가 요금 미결제(3일 이상)", "고객에게 결제를 안내해 주세요.", "/admin/cases?status=open",
                           [(ch.case, ch.label) for ch in old_charges]))

    # 콘텐츠 — 예시 서면·작성 규칙(변호사·관리자), 후기(관리자)
    ex_pending = db.scalar(select(func.count(DraftExemplar.id)).where(DraftExemplar.deidentified_checked_by.is_(None))) or 0
    if ex_pending:
        items.append(_item("exemplars", "info", "예시 서면 검토 대기", "개인정보가 지워졌는지 확인하고 승인하면 AI 초안이 참고합니다.", "/admin/exemplars", count=ex_pending))
    rules = db.scalar(select(func.count(DraftStyleRule.id)).where(DraftStyleRule.status == "pending")) or 0
    if rules:
        items.append(_item("style_rules", "info", "작성 규칙 제안 대기", "승인한 규칙만 초안 지시문에 들어갑니다.", "/admin/style-rules", count=rules))
    if staff.is_admin:
        rv_n = db.scalar(select(func.count(Review.id)).where(Review.status == "pending")) or 0
        if rv_n:
            items.append(_item("reviews", "info", "이용 후기 검토 대기", "공개할 후기를 고릅니다.", "/admin/reviews", count=rv_n))
    order = {"urgent": 0, "warn": 1, "normal": 2, "info": 3}
    return sorted(items, key=lambda x: order[x["tone"]])


def feed(db: Session, limit: int = 20) -> list[dict]:
    staff_ids = select(User.id).where(User.is_admin | User.is_lawyer)
    rows = db.execute(
        select(AuditLog, User.name).outerjoin(User, User.id == AuditLog.actor_id)
        .where(AuditLog.action.in_(list(FEED_ACTIONS)), AuditLog.created_at >= now() - timedelta(days=14))
        # 직원이 직접 한 일(직원의 자료 올림·수동 초안 생성)은 빼고 고객이 한 일·자동 처리만
        .where((AuditLog.actor_id.is_(None)) | (AuditLog.actor_id.not_in(staff_ids)) | (AuditLog.action == "payment.confirm"))
        .order_by(AuditLog.id.desc()).limit(limit * 2)
    ).all()
    case_ids = {a.target_id for a, _ in rows if a.target_type == "case" and a.target_id}
    cases = {c.id: c for c in db.scalars(select(Case).where(Case.id.in_(case_ids)))} if case_ids else {}
    out = []
    for a, name in rows:
        d = a.detail or {}
        if a.action == "draft.generate" and not d.get("auto"):
            continue
        if a.action == "file.upload" and d.get("kind") != "evidence":
            continue
        c = cases.get(a.target_id) if a.target_type == "case" else None
        extra = {"file.upload": d.get("filename"), "payment.confirm": f"{d.get('amount', 0):,}원" if d.get("amount") else None}.get(a.action)
        out.append({
            "id": a.id, "action": a.action, "label": FEED_ACTIONS[a.action], "at": a.created_at,
            "who": (c.intake or {}).get("client_name") if c else name, "extra": extra,
            "tone": "warn" if a.action in ("payment.mismatch", "payment.canceled_external") else "normal",
            "case": {"id": c.id, "case_no": c.case_no, "service": c.service_name} if c else None,
            "href": f"/admin/cases/{c.id}" if c else ("/admin/reviews" if a.action == "review.create" else None),
        })
        if len(out) >= limit:
            break
    return out


@router.get("/inbox")
def inbox(staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    items = todo(db, staff)
    return {"todo": items, "feed": feed(db), "urgent": sum(i["count"] for i in items if i["tone"] in ("urgent", "warn")),
            "total": sum(i["count"] for i in items if i["tone"] != "info"), "at": now()}
