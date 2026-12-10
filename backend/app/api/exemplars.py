"""예시 서면(AI 초안 참고 자료, RAG) 관리 API — 관리자 화면 "예시 서면".

흐름: 변호사가 원본 파일을 올린다 → 서버가 메모리에서 글자를 뽑아 정규식으로 1차 비식별화해 돌려준다(원본은 저장하지 않음)
→ (AI 가 켜져 있으면) 1차 결과만 조각내어 법인 AWS 모델로 2차 비식별화 → 변호사가 결과를 보고 고친 뒤 저장.
저장할 때 서버가 한 번 더 검사해 주민번호·전화·계좌 등이 남아 있으면 막는다. 저장한 사람이 비식별화 확인자가 된다.

권한: 보기 = 직원, 올리기·고치기·지우기 = 변호사 또는 관리자.
본문은 감사 기록에 남기지 않는다(건수·길이만).
"""

import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.admin import get_staff_user
from app.core.audit import record
from app.core.config import settings
from app.core.database import get_db
from app.core.timeutil import now
from app.drafting import deidentify, llm
from app.models.draft import DraftExemplar
from app.models.user import User

router = APIRouter(prefix="/admin/exemplars", tags=["admin-exemplars"])

MAX_UPLOAD = 15 * 1024 * 1024
SLUG = re.compile(r"^[a-z][a-z0-9-]{1,39}$")


def get_editor(user: User = Depends(get_staff_user)) -> User:
    if not (user.is_lawyer or user.is_admin):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="예시 서면은 변호사 또는 관리자만 올리고 고칠 수 있습니다.")
    return user


class AiPassIn(BaseModel):
    text: str = Field(min_length=1, max_length=deidentify.AI_CHUNK + 2000)
    known: list[str] = Field(default_factory=list, max_length=200)


class ExemplarIn(BaseModel):
    service_slug: str = Field(min_length=2, max_length=40)
    # 비우면 "{상품} 예시 n" 으로 붙인다(파일 이름은 의뢰인 이름이 들어가기 쉬워 쓰지 않는다)
    title: str | None = Field(default=None, max_length=200)
    content: str = Field(min_length=50, max_length=deidentify.MAX_CHARS)
    note: str | None = Field(default=None, max_length=2000)
    ai_used: bool = False


class ExemplarPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=50, max_length=deidentify.MAX_CHARS)
    note: str | None = Field(default=None, max_length=2000)
    active: bool | None = None


def _blocked(content: str) -> dict:
    rep = deidentify.check(content)
    if rep.blocking:
        labels = {"rrn": "주민등록번호", "phone": "전화번호", "email": "이메일", "card": "카드번호", "account": "계좌번호", "brn": "사업자등록번호"}
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            detail=f"아직 지워지지 않은 정보가 있습니다: {', '.join(labels.get(k, k) for k in rep.blocking)}. 고친 뒤 다시 저장해 주세요.")
    return rep.as_dict()


def _clean(s: str | None) -> str | None:
    """제목·메모도 본문과 같은 정규식 비식별화를 거친다."""
    s = (s or "").strip()
    return deidentify.regex_pass(s)[0] if s else None


def _title(db: Session, slug: str, given: str | None) -> str:
    t = _clean(given)
    if t:
        return t[:200]
    n = db.scalar(select(func.count()).select_from(DraftExemplar).where(DraftExemplar.service_slug == slug)) or 0
    return f"{slug} 예시 {n + 1}"


def _names(db: Session, ids: set[int]) -> dict[int, str]:
    ids = {i for i in ids if i}
    return dict(db.execute(select(User.id, User.name).where(User.id.in_(ids))).all()) if ids else {}


def _item(e: DraftExemplar, names: dict[int, str], with_content: bool = False) -> dict:
    d = {
        "id": e.id, "service_slug": e.service_slug, "title": e.title, "note": e.note, "active": e.active,
        "chars": len(e.content), "checked_by_name": names.get(e.deidentified_checked_by or 0),
        "created_by_name": names.get(e.created_by or 0), "checked_at": e.checked_at, "created_at": e.created_at,
        "updated_at": e.updated_at, "report": e.deid_report,
    }
    if with_content:
        d["content"] = e.content
    return d


@router.get("/status")
def exemplar_status(_: User = Depends(get_staff_user)) -> dict:
    return {"ai_enabled": settings.drafting_enabled, "chunk": deidentify.AI_CHUNK, "max_chars": deidentify.MAX_CHARS,
            "max_exemplars": settings.DRAFT_MAX_EXEMPLARS}


@router.post("/deidentify")
async def deidentify_upload(request: Request, file: UploadFile | None = File(default=None), text: str | None = Form(default=None),
                            staff: User = Depends(get_editor), db: Session = Depends(get_db)) -> dict:
    """원본을 받아 1차 비식별화 결과만 돌려준다. 원본·결과 모두 저장하지 않는다."""
    if file is not None and file.filename:
        data = await file.read(MAX_UPLOAD + 1)
        await file.close()
        if len(data) > MAX_UPLOAD:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="파일은 15MB 까지 올릴 수 있습니다.")
        try:
            raw = deidentify.extract_text(file.filename, data)
        except deidentify.ExtractError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e)) from None
        del data
    elif text and text.strip():
        raw = text
    else:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="파일을 올리거나 본문을 붙여 넣어 주세요.")
    truncated = len(deidentify.normalize(raw)) > deidentify.MAX_CHARS
    out, rep = deidentify.regex_pass(raw)
    del raw
    if len(out.strip()) < 50:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="본문이 너무 짧습니다.")
    record(db, "exemplar.deidentify", actor_id=staff.id, target_type="exemplar", target_id=None,
           detail={"chars": len(out), "counts": rep.counts, "names": rep.names, "companies": rep.companies}, request=request)
    db.commit()
    return {"text": out, "report": rep.as_dict(), "chunks": deidentify.split_chunks(out), "truncated": truncated,
            "guess_slug": deidentify.guess_slug(out)}


@router.post("/ai-pass")
def ai_pass(payload: AiPassIn, _: User = Depends(get_editor)) -> dict:
    """1차 결과의 한 조각을 AI 로 2차 비식별화. 정규식을 다시 거친 글만 받는다(원본이 모델로 가지 않게)."""
    if not settings.drafting_enabled:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI 가 아직 켜져 있지 않습니다. 1차 결과를 직접 확인해 주세요.")
    chunk, _rep = deidentify.regex_pass(payload.text)  # 혹시 원문이 섞여 와도 1차를 먼저 거친다
    try:
        out, warns = deidentify.ai_pass(chunk, payload.known)
    except llm.LLMError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(e)) from None
    return {"text": out, "warnings": warns}


@router.get("")
def list_exemplars(service_slug: str | None = None, _: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    q = select(DraftExemplar).order_by(DraftExemplar.id.desc())
    if service_slug:
        q = q.where(DraftExemplar.service_slug == service_slug)
    rows = db.scalars(q).all()
    names = _names(db, {r.deidentified_checked_by for r in rows} | {r.created_by for r in rows})
    return {"items": [_item(r, names) for r in rows]}


@router.get("/{exemplar_id}")
def get_exemplar(exemplar_id: int, _: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    e = db.get(DraftExemplar, exemplar_id)
    if not e:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return _item(e, _names(db, {e.deidentified_checked_by, e.created_by}), with_content=True)


@router.post("")
def create_exemplar(payload: ExemplarIn, request: Request, staff: User = Depends(get_editor), db: Session = Depends(get_db)) -> dict:
    if not SLUG.match(payload.service_slug):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="상품을 골라 주세요.")
    content = deidentify.normalize(payload.content)
    rep = _blocked(content)
    rep["ai_used"] = payload.ai_used
    e = DraftExemplar(service_slug=payload.service_slug, title=_title(db, payload.service_slug, payload.title), content=content,
                      note=_clean(payload.note),
                      deidentified_checked_by=staff.id, checked_at=now(), created_by=staff.id, deid_report=rep, active=True)
    db.add(e)
    db.flush()
    record(db, "exemplar.create", actor_id=staff.id, target_type="exemplar", target_id=e.id,
           detail={"service_slug": e.service_slug, "chars": len(content), "suspects": len(rep["suspects"]), "ai_used": payload.ai_used}, request=request)
    db.commit()
    return _item(e, {staff.id: staff.name}, with_content=True)


@router.patch("/{exemplar_id}")
def update_exemplar(exemplar_id: int, payload: ExemplarPatch, request: Request, staff: User = Depends(get_editor), db: Session = Depends(get_db)) -> dict:
    e = db.get(DraftExemplar, exemplar_id)
    if not e:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    changed = []
    if payload.content is not None:
        content = deidentify.normalize(payload.content)
        rep = _blocked(content)
        rep["ai_used"] = bool((e.deid_report or {}).get("ai_used"))
        e.content, e.deid_report = content, rep
        # 본문을 고친 사람이 다시 확인한 것으로 본다
        e.deidentified_checked_by, e.checked_at = staff.id, now()
        changed.append("content")
    if payload.title is not None:
        e.title = _clean(payload.title) or e.title
        changed.append("title")
    if payload.note is not None:
        e.note = _clean(payload.note)
        changed.append("note")
    if payload.active is not None:
        e.active = payload.active
        changed.append("active")
    e.updated_at = now()
    record(db, "exemplar.update", actor_id=staff.id, target_type="exemplar", target_id=e.id, detail={"fields": changed, "active": e.active}, request=request)
    db.commit()
    return _item(e, _names(db, {e.deidentified_checked_by, e.created_by}), with_content=True)


@router.delete("/{exemplar_id}")
def delete_exemplar(exemplar_id: int, request: Request, staff: User = Depends(get_editor), db: Session = Depends(get_db)) -> dict:
    e = db.get(DraftExemplar, exemplar_id)
    if not e:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    db.delete(e)
    record(db, "exemplar.delete", actor_id=staff.id, target_type="exemplar", target_id=exemplar_id, detail={"service_slug": e.service_slug}, request=request)
    db.commit()
    return {"ok": True}
