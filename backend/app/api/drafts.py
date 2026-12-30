"""서면 초안 API(직원 전용). 관리자 화면의 사건 상세에서 쓴다.

- 초안은 고칠 때마다 새 버전이 된다. AI 생성·다시 생성(추가 프롬프트 저장)·직접 수정 모두 같다.
- 감사 기록에는 버전 번호·출처·모델만 남기고 본문과 추가 프롬프트 내용은 남기지 않는다(비밀유지).
- 초안은 고객에게 보이지 않는다. 고객에게 가는 서면은 기존 흐름대로 파일 업로드 → 변호사 검수를 거친다.
"""

import hashlib
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.admin import check_approve, do_approve, get_staff_user, require, staff_case
from app.core.audit import record
from app.core.catalog import get_product
from app.core.config import settings
from app.core.database import get_db
from app.core import storage
from app.drafting import docx, fill, formdoc, leaks, llm, prompt, service
from app.drafting.templates import template_for
from app.models.audit import AuditLog
from app.models.case import CaseFile, CaseStatus
from app.models.draft import DocumentDraft, DraftExemplar
from app.models.user import User
from app.schemas.draft import DraftGenerateIn, DraftSaveIn

router = APIRouter(prefix="/admin", tags=["admin-drafts"])

# 초안을 만들 수 있는 사건 상태 — 결제 전·종결 사건에는 만들지 않는다
DRAFTABLE = (CaseStatus.REVIEWING, CaseStatus.IN_PROGRESS, CaseStatus.LAWYER_REVIEW)


def draft_dict(d: DocumentDraft, names: dict[int, str], leak: list[dict] | None = None, c=None, lawyer=None) -> dict:
    """content 는 시스템 표시([담당변호사]·[작성일] 등)를 지금 값으로 채워서 준다(fill.py). [담당변호사 서명]은 그대로.
    아직 값이 없는 표시와 [확인 필요: …]는 본문에 남기고 blanks 로 '무엇이·왜 비었는지'를 함께 준다(화면은 빈칸 + 설명)."""
    content = fill.fill(d.content, c, lawyer) if c is not None else d.content
    return {
        "id": d.id, "version": d.version, "content": content, "source": d.source, "status": d.status, "error": d.error,
        "blanks": fill.blanks(content, c, lawyer) if d.status == "ready" else [],
        "model": d.model, "extra_prompt": d.extra_prompt, "base_version": d.base_version, "exemplar_ids": d.exemplar_ids,
        "flagged_citations": d.flagged_citations, "input_tokens": d.input_tokens, "output_tokens": d.output_tokens,
        "latency_ms": d.latency_ms, "created_by_name": names.get(d.created_by or 0) or ("자동 생성(결제 완료)" if d.source == "ai" and not d.created_by else None), "created_at": d.created_at,
        "leaks": leak or [],
    }


def _leaks(db: Session, c, rows: list[DocumentDraft]) -> dict[int, list[dict]]:
    """버전마다 '예시 서면에서 섞여 들어온 것 같은 낱말'. 이 사건에서 AI가 참고한 예시 서면 전체와 비교한다
    (직접 고친 버전도 같은 기준으로 다시 본다 — 지우면 경고도 사라진다). AI 호출 없음."""
    ids = sorted({i for d in rows for i in (d.exemplar_ids or [])})
    if not ids:
        return {}
    exemplars = [e.content for e in db.scalars(select(DraftExemplar).where(DraftExemplar.id.in_(ids))).all()]
    extras = "\n".join(d.extra_prompt for d in rows if d.extra_prompt)
    system, msgs = prompt.build(c, template_for(c.service_slug), [], None, extras or None, service.active_rules(db, c.service_slug))
    # 직접 고친 버전에는 채워진 값(담당 변호사 이름 등)이 글자로 들어 있을 수 있다 — 그것도 '이 사건 값'으로 본다
    known = system + "\n" + msgs[0]["text"] + "\n" + "\n".join(v for v in fill.values(c, fill.lawyer_of(db, c)).values() if v)
    return {d.id: leaks.find(d.content, exemplars, known) for d in rows if d.status == "ready"}


def _names(db: Session, rows: list[DocumentDraft]) -> dict[int, str]:
    ids = {d.created_by for d in rows if d.created_by}
    return dict(db.execute(select(User.id, User.name).where(User.id.in_(ids))).all()) if ids else {}


def _check_base(db: Session, case_id: int, base_version: int | None) -> None:
    if base_version is None:
        return
    base = service.get_version(db, case_id, base_version)
    if base is None or base.status != "ready":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="바탕으로 할 초안 버전을 찾을 수 없습니다.")


@router.get("/drafting/status")
def drafting_status(_: User = Depends(get_staff_user)) -> dict:
    return {"enabled": settings.drafting_enabled, "provider": settings.LLM_PROVIDER or None, "model": llm.model_name() or None}


@router.get("/cases/{case_id}/drafts")
def list_drafts(case_id: int, staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    c = staff_case(db, case_id)
    service.expire_stale(db, c.id)
    db.expire_all()  # 백그라운드 생성이 다른 세션에서 바꾼 내용을 다시 읽는다
    rows = db.scalars(select(DocumentDraft).where(DocumentDraft.case_id == c.id).order_by(DocumentDraft.version.desc())).all()
    tpl = template_for(c.service_slug)
    product = get_product(c.service_slug)
    names = _names(db, list(rows))
    found = _leaks(db, c, list(rows))
    lawyer = fill.lawyer_of(db, c)
    return {
        "items": [draft_dict(d, names, found.get(d.id), c, lawyer) for d in rows],
        "template": {"title": tpl.title, "placeholder": tpl.placeholder, "sections": [s.title for s in tpl.sections],
                     "allowed_citations": list(tpl.allowed_citations)},
        "can_generate": c.status in [s.value for s in DRAFTABLE],
        # 서면 확정(초안 → 서면 파일)은 서면 준비 단계에서만 — 검수 이후에는 서면을 바꿀 수 없다
        "can_adopt": c.status == CaseStatus.IN_PROGRESS,
        # 변호사는 확정하면서 검수까지 끝낸다 — 체크리스트와 수임약정 서명 여부(서명 전이면 검수 완료 불가)
        "is_lawyer": staff.is_lawyer,
        "case_status": c.status,
        "checklist": list(product.checklist_for(c.track)) if product else [],
        "retainer_ok": not (product and product.needs_retainer(c.track)) or bool(c.retainer),
        "adopted": _adopted(db, c.id),
        # 담당 변호사의 서명 이미지 — 미리보기의 [담당변호사 서명] 자리에 그린다(없으면 '(인)')
        "lawyer_name": getattr(lawyer, "name", None),
        "signature_url": f"/api/v1/admin/lawyers/{lawyer.id}/signature" if lawyer and lawyer.signature_file else None,
    }


def _adopted(db: Session, case_id: int) -> dict[int, int]:
    """서면으로 확정한 초안 버전 → 만든 서면 파일 id (지워진 파일은 뺀다)."""
    rows = db.scalars(select(AuditLog).where(AuditLog.action == "draft.adopt", AuditLog.target_type == "case", AuditLog.target_id == case_id).order_by(AuditLog.id)).all()
    alive = {i for (i,) in db.execute(select(CaseFile.id).where(CaseFile.case_id == case_id, CaseFile.kind == "document")).all()}
    return {int(a.detail["version"]): int(a.detail["file_id"]) for a in rows if a.detail and a.detail.get("file_id") in alive}


def _ready(db: Session, case_id: int, version: int) -> DocumentDraft:
    d = service.get_version(db, case_id, version)
    if d is None or d.status != "ready" or not d.content.strip():
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="완성된 초안 버전을 찾을 수 없습니다.")
    return d


def _docx_name(c, tpl, version: int) -> str:
    return f"{c.case_no}_{tpl.title}_v{version}.docx"


def _docx(db: Session, c, d: DocumentDraft, tpl, marks: bool = False) -> bytes:
    """표시를 지금 값으로 채우고, 담당 변호사 서명 이미지가 있으면 서명란에 넣는다. 변호사 기본양식 모양(app/drafting/forms/).
    marks: 화면 미리보기용 — 비어 있는 곳을 빈칸 대신 〔1〕〔2〕 번호로(관리자 화면 '비어 있는 곳' 번호와 같다)."""
    lawyer = fill.lawyer_of(db, c)
    sign = None
    if lawyer and lawyer.signature_file:
        try:
            sign = storage.open_path(lawyer.signature_file).read_bytes()
        except HTTPException:
            sign = None  # 파일이 사라졌으면 '(인)'으로
    if marks:
        found = [b["mark"] for b in fill.blanks(fill.fill(d.content, c, lawyer), c, lawyer)]

        def prep(t: str) -> str:
            t = fill.fill(t, c, lawyer)
            for i, m in enumerate(found, 1):
                t = t.replace(m, f"〔{i}〕")
            return fill.blank_out(t)
    else:
        def prep(t: str) -> str:
            return fill.blank_out(fill.fill(t, c, lawyer))
    return docx.build(prep(d.content), [s.title for s in tpl.sections], sign,
                      form=formdoc.form_name(c.service_slug, c.track), fill_text=prep)


def _final_text(c, d: DocumentDraft, lawyer) -> str:
    """서면에 나가는 글 — 표시를 지금 값으로 채우고, 아직 비어 있는 곳은 표시 글자 대신 빈칸으로('[확인 필요 …]'가 찍혀 나가지 않게)."""
    return fill.blank_out(fill.fill(d.content, c, lawyer))


def make_document(db: Session, c, d: DocumentDraft, staff: User, request: Request, detail: dict) -> CaseFile:
    """초안 버전 → 서면 파일(.docx) 저장 + 기록. text_sha 는 그때 채운 글의 해시 — 검수 완료 때 값이 바뀌었는지 비교한다."""
    tpl = template_for(c.service_slug)
    data = _docx(db, c, d, tpl)
    text_sha = hashlib.sha256(_final_text(c, d, fill.lawyer_of(db, c)).encode()).hexdigest()
    stored = storage.save_bytes(data, ".docx")
    f = CaseFile(case_id=c.id, kind="document", filename=_docx_name(c, tpl, d.version), stored_name=stored,
                 content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                 size=len(data), sha256=hashlib.sha256(data).hexdigest(), uploaded_by=staff.id)
    db.add(f)
    db.flush()
    record(db, "file.upload", actor_id=staff.id, target_type="case", target_id=c.id,
           detail={"file_id": f.id, "kind": "document", "filename": f.filename, "sha256": f.sha256, "from_draft": d.version}, request=request)
    record(db, "draft.adopt", actor_id=staff.id, target_type="case", target_id=c.id,
           detail={"version": d.version, "file_id": f.id, "text_sha": text_sha, **detail}, request=request)
    return f


def refresh_adopted(db: Session, c, staff: User, request: Request) -> CaseFile | None:
    """검수 완료 직전 — 검수 대상(최신 서면 파일)이 초안에서 확정한 파일이고, 그 뒤 값(의뢰인 서명 정보·담당 변호사 등)이
    바뀌었으면 같은 초안 버전으로 다시 만든다(AI 없이 빈칸만 다시 채움). 직접 올린 파일은 건드리지 않는다."""
    docs = [f for f in c.files if f.kind == "document"]
    if not docs:
        return None
    latest = max(docs, key=lambda f: f.id)
    log = next((a for a in db.scalars(select(AuditLog).where(AuditLog.action == "draft.adopt", AuditLog.target_type == "case",
                                                              AuditLog.target_id == c.id)).all()
                if a.detail and a.detail.get("file_id") == latest.id), None)
    if log is None:
        return None
    d = service.get_version(db, c.id, int(log.detail["version"]))
    if d is None or d.status != "ready":
        return None
    if log.detail.get("text_sha") == hashlib.sha256(_final_text(c, d, fill.lawyer_of(db, c)).encode()).hexdigest():
        return None
    f = make_document(db, c, d, staff, request, {"refreshed_from": latest.id})
    db.refresh(c)
    return f


@router.get("/cases/{case_id}/drafts/{version}/docx")
def download_docx(case_id: int, version: int, request: Request, marks: bool = False, staff: User = Depends(get_staff_user),
                  db: Session = Depends(get_db)) -> Response:
    """초안을 Word 파일로 받기 — 한글·워드에서 직접 고친 뒤 '서면 올리기'로 올릴 수 있다.
    marks=1 은 화면 미리보기(같은 파일을 그려 보여 준다, 빈칸에 번호) — 내보내기 기록은 남기지 않는다."""
    c = staff_case(db, case_id)
    d = _ready(db, c.id, version)
    tpl = template_for(c.service_slug)
    data = _docx(db, c, d, tpl, marks)
    if not marks:
        record(db, "draft.export", actor_id=staff.id, target_type="case", target_id=c.id, detail={"version": version, "format": "docx"}, request=request)
        db.commit()
    name = _docx_name(c, tpl, version)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f"attachment; filename=\"draft_v{version}.docx\"; filename*=UTF-8''{quote(name)}",
                             "Cache-Control": "no-store"})


class AdoptIn(BaseModel):
    # 예시 서면에서 섞여 든 것 같은 낱말이 남아 있으면, 확인했다는 표시가 있어야 확정한다
    ack_leaks: bool = False
    # 빈칸(담당 변호사·생년월일 등 아직 정해지지 않은 값, [확인 필요] 자리)이 남아 있어도 확인했다는 표시가 있어야 확정한다
    ack_blanks: bool = False
    # 변호사가 확정하면서 검수 체크리스트까지 확인하면 검수 요청 없이 바로 검수 완료
    checklist: list[str] | None = None


@router.post("/cases/{case_id}/drafts/{version}/adopt")
def adopt_draft(case_id: int, version: int, payload: AdoptIn, request: Request, background: BackgroundTasks,
                staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    """이 초안 버전을 서면 파일(.docx)로 확정 — '서면 올리기'와 같은 서면 파일이 된다.
    checklist 를 함께 보내면(변호사) 같은 자리에서 검수 완료까지 — 전제(수임약정 서명·체크리스트)를 먼저 확인해 반쯤 끝난 상태를 남기지 않는다."""
    c = staff_case(db, case_id)
    require(c, CaseStatus.IN_PROGRESS)
    required = check_approve(c, staff, payload.checklist) if payload.checklist is not None else None
    d = _ready(db, c.id, version)
    rows = db.scalars(select(DocumentDraft).where(DocumentDraft.case_id == c.id)).all()
    found = _leaks(db, c, list(rows)).get(d.id) or []  # 화면과 같은 기준(이 사건에서 참고한 예시 서면 전체)
    if found and not payload.ack_leaks:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=f"예시 서면에서 섞여 든 것 같은 낱말 {len(found)}개가 남아 있습니다. 확인한 뒤 다시 눌러 주세요.")
    lawyer = fill.lawyer_of(db, c)
    empty = fill.blanks(fill.fill(d.content, c, lawyer), c, lawyer)
    if empty and not payload.ack_blanks:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=f"비어 있는 곳 {len(empty)}개가 남아 있습니다({', '.join(b['label'] for b in empty[:3])}{' 등' if len(empty) > 3 else ''}). 확인한 뒤 다시 눌러 주세요.")
    f = make_document(db, c, d, staff, request, {"leaks_acknowledged": len(found), "blanks_acknowledged": len(empty)})
    if required is not None:
        db.refresh(c)  # 방금 넣은 서면 파일을 c.files 에 반영
        do_approve(db, c, staff, required, request, background)
        return {"file_id": f.id, "filename": f.filename, "approved": True}
    db.commit()
    return {"file_id": f.id, "filename": f.filename, "approved": False}


class FillBlankIn(BaseModel):
    mark: str = Field(min_length=3, max_length=500)    # 본문에 있는 '[확인 필요: …]' 표시 그대로
    value: str = Field(min_length=1, max_length=500)   # 그 자리에 넣을 글


@router.post("/cases/{case_id}/drafts/{version}/fill")
def fill_blank(case_id: int, version: int, payload: FillBlankIn, request: Request,
               staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    """빈칸 채우기 — '[확인 필요: …]' 한 곳(같은 표시는 모두)을 적은 글로 바꿔 새 버전(직접 수정)으로 저장한다. AI 호출 없음.
    서면 준비 단계까지만(검수가 시작되면 서면을 바꿀 수 없다)."""
    c = staff_case(db, case_id)
    require(c, CaseStatus.REVIEWING, CaseStatus.IN_PROGRESS)
    d = _ready(db, c.id, version)
    value = " ".join(payload.value.split())
    if not fill.CHECK_RE.fullmatch(payload.mark) or payload.mark not in d.content or not value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="채울 빈칸을 찾지 못했습니다. 화면을 새로고침한 뒤 다시 시도해 주세요.")
    new = service.save_human(db, c, d.content.replace(payload.mark, value), d.version, staff.id)
    record(db, "draft.save", actor_id=staff.id, target_type="case", target_id=c.id,
           detail={"version": new.version, "base_version": d.version, "filled_blank": True, "flagged": len(new.flagged_citations)}, request=request)
    db.commit()
    return draft_dict(new, {staff.id: staff.name}, None, c, fill.lawyer_of(db, c))


@router.post("/cases/{case_id}/drafts/generate")
def generate_draft(case_id: int, payload: DraftGenerateIn, background: BackgroundTasks, request: Request,
                   staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    c = staff_case(db, case_id)
    require(c, *DRAFTABLE)
    if not settings.drafting_enabled:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI 초안 생성이 아직 설정되지 않았습니다.")
    service.expire_stale(db, c.id)
    if db.scalar(select(DocumentDraft.id).where(DocumentDraft.case_id == c.id, DocumentDraft.status == "generating")):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="이미 초안을 생성하고 있습니다. 끝난 뒤 다시 시도해 주세요.")
    _check_base(db, c.id, payload.base_version)
    extra = (payload.extra_prompt or "").strip() or None
    d = service.start_ai(db, c, extra, payload.base_version, staff.id)
    record(db, "draft.generate", actor_id=staff.id, target_type="case", target_id=c.id,
           detail={"version": d.version, "base_version": d.base_version, "model": d.model, "extra_prompt": bool(extra)}, request=request)
    db.commit()
    background.add_task(service.run_ai, db.get_bind(), d.id)
    return draft_dict(d, {staff.id: staff.name})


@router.post("/cases/{case_id}/drafts")
def save_draft(case_id: int, payload: DraftSaveIn, request: Request, staff: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    """직접 수정 — 새 버전(source=human)으로 저장한다. 인용 대조도 다시 한다."""
    c = staff_case(db, case_id)
    require(c, *DRAFTABLE)
    _check_base(db, c.id, payload.base_version)
    d = service.save_human(db, c, payload.content, payload.base_version, staff.id)
    record(db, "draft.save", actor_id=staff.id, target_type="case", target_id=c.id,
           detail={"version": d.version, "base_version": d.base_version, "flagged": len(d.flagged_citations)}, request=request)
    db.commit()
    return draft_dict(d, {staff.id: staff.name}, None, c, fill.lawyer_of(db, c))
