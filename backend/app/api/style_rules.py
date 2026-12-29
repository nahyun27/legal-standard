"""작성 규칙(상품별)과 초안 품질.

- 규칙: AI 가 '변호사가 고친 점' 메모(검수 승인 때 사건마다 쌓임, drafting/learn.py)를 모아 제안 → 변호사·관리자가 승인해야 초안에 쓰인다.
  직접 적어 넣은 규칙은 바로 쓰인다.
- 품질: 검수 승인된 사건마다 최종본에 AI 초안이 얼마나 그대로 남았는지(kept). 높을수록 변호사가 덜 고쳤다는 뜻.
"""

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.admin import get_staff_user
from app.api.exemplars import SLUG, get_editor
from app.core.audit import record
from app.core.config import settings
from app.core.database import get_db
from app.core.timeutil import aware, now
from app.drafting import deidentify, llm
from app.models.case import Case
from app.models.draft import DraftStyleRule
from app.models.user import User

router = APIRouter(prefix="/admin/style-rules", tags=["admin-style-rules"])

MAX_NOTE_CASES = 40

SUGGEST_SYSTEM = """당신은 한국 법무법인의 서면 품질 담당자입니다. 한 종류의 서면에 대해, 변호사들이 AI 초안을 고친 점을 사건마다 정리한 [고친 점 메모]와
이미 있는 [현재 규칙]을 받습니다. 메모를 모아 앞으로 AI 초안에 넣을 작성 규칙을 제안하세요.

- 한 줄에 규칙 하나, "- " 로 시작합니다. 많아야 10개, 여러 사건에서 되풀이된 것부터.
- 한 사건에서만 나온 것은 꼭 필요한 정형 문구일 때만 넣습니다.
- [현재 규칙]에 이미 있는 내용은 다시 쓰지 않습니다. 현재 규칙과 어긋나는 고침이 되풀이되면 "(현재 규칙 바꾸기) " 로 시작해 새 문안을 씁니다.
- 구체적으로 씁니다: 어떤 섹션에서, 무엇을, 어떻게. 변호사가 쓴 정형 문구가 있으면 그대로 인용합니다.
- 사람·회사 이름, 금액, 날짜, 주소, 사건번호는 쓰지 않습니다(○○ 로 둡니다).
- 새로 제안할 것이 없으면 "- (없음)" 한 줄만 씁니다. 설명이나 머리말은 쓰지 않습니다."""


class RuleIn(BaseModel):
    service_slug: str = Field(min_length=2, max_length=40)
    text: str = Field(min_length=4, max_length=600)


class RulePatch(BaseModel):
    text: str | None = Field(default=None, min_length=4, max_length=600)
    status: str | None = Field(default=None, pattern="^(pending|active|off)$")


class SuggestIn(BaseModel):
    service_slug: str = Field(min_length=2, max_length=40)


def _slug(s: str) -> str:
    if not SLUG.match(s) or s == "unclassified":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="상품을 골라 주세요.")
    return s


def _clean(t: str) -> str:
    return deidentify.regex_pass(" ".join(t.split()))[0][:600]


def _rule(r: DraftStyleRule) -> dict:
    return {"id": r.id, "service_slug": r.service_slug, "text": r.text, "status": r.status, "source": r.source,
            "created_at": r.created_at, "updated_at": r.updated_at}


def _measured(db: Session, slug: str | None = None) -> list[Case]:
    q = select(Case).where(Case.draft_metrics.is_not(None), Case.approved_at.is_not(None)).order_by(Case.approved_at.desc())
    if slug:
        q = q.where(Case.service_slug == slug)
    return list(db.scalars(q).all())


def _avg(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 3) if xs else None


def quality(db: Session) -> list[dict]:
    """상품별 초안 품질. kept = 최종본 중 AI 초안 그대로 남은 비율 평균."""
    since = now() - timedelta(days=30)
    by: dict[str, dict] = {}
    for c in _measured(db):
        m = c.draft_metrics or {}
        row = by.setdefault(c.service_slug, {"service_slug": c.service_slug, "approved": 0, "with_ai": 0, "kept": [], "recent": [], "notes": 0})
        row["approved"] += 1
        if isinstance(m.get("kept"), (int, float)):
            row["with_ai"] += 1
            row["kept"].append(m["kept"])
            if c.approved_at and aware(c.approved_at) >= since:
                row["recent"].append(m["kept"])
        row["notes"] += len(m.get("notes") or [])
    out = []
    for r in by.values():
        out.append({**r, "kept": _avg(r["kept"]), "recent": _avg(r["recent"]), "recent_n": len(r["recent"])})
    return sorted(out, key=lambda r: -r["approved"])


@router.get("")
def list_rules(service_slug: str | None = None, _: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    q = select(DraftStyleRule).order_by(DraftStyleRule.id)
    if service_slug:
        q = q.where(DraftStyleRule.service_slug == service_slug)
    rules = [_rule(r) for r in db.scalars(q).all()]
    cases = []
    if service_slug:
        for c in _measured(db, service_slug)[:30]:
            m = c.draft_metrics or {}
            cases.append({"id": c.id, "approved_at": c.approved_at, "kept": m.get("kept"), "notes": m.get("notes") or [],
                          "error": m.get("error") or m.get("notes_error"), "ai_version": m.get("ai_version")})
    return {"rules": rules, "quality": quality(db), "cases": cases, "ai_enabled": settings.drafting_enabled}


@router.post("")
def add_rule(payload: RuleIn, request: Request, staff: User = Depends(get_editor), db: Session = Depends(get_db)) -> dict:
    r = DraftStyleRule(service_slug=_slug(payload.service_slug), text=_clean(payload.text), status="active", source="human",
                       created_by=staff.id, approved_by=staff.id)
    db.add(r)
    db.flush()
    record(db, "style_rule.create", actor_id=staff.id, target_type="style_rule", target_id=r.id, detail={"service_slug": r.service_slug}, request=request)
    db.commit()
    return _rule(r)


@router.post("/suggest")
def suggest(payload: SuggestIn, request: Request, staff: User = Depends(get_editor), db: Session = Depends(get_db)) -> dict:
    slug = _slug(payload.service_slug)
    notes = [n for c in _measured(db, slug)[:MAX_NOTE_CASES] for n in ((c.draft_metrics or {}).get("notes") or [])]
    if not notes:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            detail="아직 모인 '고친 점'이 없습니다. AI 초안을 쓴 사건을 변호사가 검수 승인하면 사건마다 쌓입니다.")
    current = db.scalars(select(DraftStyleRule).where(DraftStyleRule.service_slug == slug, DraftStyleRule.status.in_(("active", "pending")))).all()
    text = "[현재 규칙]\n" + ("\n".join(f"- {r.text}" for r in current) or "(없음)") + "\n\n[고친 점 메모]\n" + "\n".join(f"- {n}" for n in notes)
    try:
        out, _ = llm.generate(SUGGEST_SYSTEM, [{"role": "user", "text": text}], max_tokens=4000)
    except llm.DraftingDisabled:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI 가 꺼져 있습니다.") from None
    except llm.LLMError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(e)) from None
    have = {r.text for r in current}
    added = []
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("- ") or "(없음)" in line:
            continue
        t = _clean(line[2:])
        if len(t) < 4 or t in have:
            continue
        r = DraftStyleRule(service_slug=slug, text=t, status="pending", source="ai", created_by=staff.id)
        db.add(r)
        have.add(t)
        added.append(r)
        if len(added) >= 10:
            break
    db.flush()
    record(db, "style_rule.suggest", actor_id=staff.id, target_type="style_rule", target_id=None,
           detail={"service_slug": slug, "notes": len(notes), "added": len(added)}, request=request)
    db.commit()
    return {"added": [_rule(r) for r in added], "notes": len(notes)}


@router.patch("/{rule_id}")
def update_rule(rule_id: int, payload: RulePatch, request: Request, staff: User = Depends(get_editor), db: Session = Depends(get_db)) -> dict:
    r = db.get(DraftStyleRule, rule_id)
    if not r:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    if payload.text is not None:
        r.text = _clean(payload.text)
    if payload.status is not None:
        if payload.status == "active" and r.status != "active":
            r.approved_by = staff.id
        r.status = payload.status
    r.updated_at = now()
    record(db, "style_rule.update", actor_id=staff.id, target_type="style_rule", target_id=r.id,
           detail={"status": r.status, "text_changed": payload.text is not None}, request=request)
    db.commit()
    return _rule(r)


@router.delete("/{rule_id}")
def delete_rule(rule_id: int, request: Request, staff: User = Depends(get_editor), db: Session = Depends(get_db)) -> dict:
    r = db.get(DraftStyleRule, rule_id)
    if not r:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    db.delete(r)
    record(db, "style_rule.delete", actor_id=staff.id, target_type="style_rule", target_id=rule_id, detail={"service_slug": r.service_slug}, request=request)
    db.commit()
    return {"ok": True}
