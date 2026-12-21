"""이용 후기.

- 의뢰인: 서면 전달을 마친(delivered) 본인 사건에만, 사건당 하나 쓴다. 쓰면 승인 대기.
- 관리자: 승인하거나 숨긴다. 광고 금칙어가 들어 있으면 승인하지 않는다(프론트 src/lib/copy.ts BANNED_AD_WORDS 와 같은 목록).
- 공개: 승인된 후기만, 이름은 성만 남기고 가린다. 승인된 후기가 없으면 빈 목록 — 예시 후기를 만들어 넣지 않는다.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.admin import get_admin_user
from app.core.audit import record
from app.core.catalog import get_product
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.timeutil import now
from app.models.case import Case, CaseStatus
from app.models.review import Review
from app.models.user import User

router = APIRouter(tags=["reviews"])

BANNED_AD_WORDS = ('무료', '공짜', '최저가', '최저', '1/10', '절약', '할인', '이벤트', '최고', '1위', '전문', '직접 작성', '수작업',
                   '승소 보장', '100% 승소', '바로 움직', '반드시')
# 금칙어는 아니지만 결과를 약속하는 것으로 읽힐 수 있는 말 — 관리자에게 표시만 한다
CAUTION_WORDS = ('승소', '이겼', '인용', '받아냈', '돌려받았', '처벌받', '구속', '보장', '확실')


class ReviewIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    title: str = Field(min_length=2, max_length=80)
    body: str = Field(min_length=10, max_length=1000)


class ReviewDecision(BaseModel):
    status: str = Field(pattern="^(approved|hidden|pending)$")
    note: str | None = Field(default=None, max_length=300)


def words_in(text: str, words: tuple[str, ...]) -> list[str]:
    return [w for w in words if w in text]


def mask_name(name: str | None) -> str:
    name = (name or '').strip()
    return f"{name[0]}○○" if name else "의뢰인"


def product_name(c: Case) -> str:
    p = get_product(c.service_slug)
    return p.name if p else (c.service_name or '')


def own_review_dict(r: Review) -> dict:
    return {"id": r.id, "rating": r.rating, "title": r.title, "body": r.body, "status": r.status, "created_at": r.created_at}


@router.get("/cases/{case_id}/review")
def get_my_review(case_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    c = db.get(Case, case_id)
    if c is None or c.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    r = db.scalar(select(Review).where(Review.case_id == case_id))
    return {"can_write": c.status == CaseStatus.DELIVERED and r is None, "review": own_review_dict(r) if r else None}


@router.post("/cases/{case_id}/review")
def write_review(case_id: int, payload: ReviewIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    c = db.get(Case, case_id)
    if c is None or c.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    if c.status != CaseStatus.DELIVERED:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="서면을 받은 뒤에 후기를 남길 수 있습니다.")
    if db.scalar(select(Review).where(Review.case_id == case_id)):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="이 사건의 후기는 이미 남기셨습니다.")
    r = Review(case_id=c.id, user_id=user.id, rating=payload.rating, title=payload.title.strip(), body=payload.body.strip(), status="pending")
    db.add(r)
    db.flush()
    record(db, "review.create", actor_id=user.id, target_type="review", target_id=r.id, detail={"case": c.id, "rating": r.rating}, request=request)
    db.commit()
    return own_review_dict(r)


@router.get("/reviews")
def public_reviews(limit: int = Query(default=12, ge=1, le=50), db: Session = Depends(get_db)) -> dict:
    rows = db.execute(
        select(Review, Case, User).join(Case, Case.id == Review.case_id).outerjoin(User, User.id == Review.user_id)
        .where(Review.status == "approved").order_by(Review.reviewed_at.desc(), Review.id.desc()).limit(limit)
    ).all()
    return {"items": [{"id": r.id, "rating": r.rating, "title": r.title, "body": r.body, "service": product_name(c),
                       "name": mask_name(u.name if u else None), "created_at": r.created_at} for r, c, u in rows]}


@router.get("/admin/reviews")
def admin_reviews(state: str | None = Query(default=None, alias="status"), _: User = Depends(get_admin_user), db: Session = Depends(get_db)) -> list[dict]:
    q = select(Review, Case, User).join(Case, Case.id == Review.case_id).outerjoin(User, User.id == Review.user_id).order_by(Review.id.desc())
    if state:
        q = q.where(Review.status == state)
    out = []
    for r, c, u in db.execute(q).all():
        text = f"{r.title} {r.body}"
        out.append({**own_review_dict(r), "case_id": c.id, "case_no": c.case_no, "service": product_name(c), "name": u.name if u else None,
                    "masked": mask_name(u.name if u else None), "admin_note": r.admin_note, "reviewed_at": r.reviewed_at,
                    "banned": words_in(text, BANNED_AD_WORDS), "caution": words_in(text, CAUTION_WORDS)})
    return out


@router.post("/admin/reviews/{review_id}")
def decide_review(review_id: int, payload: ReviewDecision, request: Request, admin: User = Depends(get_admin_user), db: Session = Depends(get_db)) -> dict:
    r = db.get(Review, review_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    if payload.status == "approved":
        banned = words_in(f"{r.title} {r.body}", BANNED_AD_WORDS)
        if banned:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"광고 금칙어가 들어 있어 공개할 수 없습니다: {', '.join(banned)}")
    r.status, r.admin_note, r.reviewed_at = payload.status, payload.note, now()
    record(db, "review.decide", actor_id=admin.id, target_type="review", target_id=r.id, detail={"status": r.status}, request=request)
    db.commit()
    return own_review_dict(r)
