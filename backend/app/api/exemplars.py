"""예시 서면(AI 초안 참고 자료, RAG) 관리 API — 관리자 화면 "예시 서면".

흐름 A(올려 두기 — 기본): 변호사가 파일 여러 개를 올리면 서버가 메모리에서 글자를 뽑아 정규식으로 비식별화하고,
  지운 본만 "검토 대기"(deidentified_checked_by 없음)로 저장한다. 원본은 저장하지 않는다. 검토 대기는 초안 생성에 쓰지 않는다.
  나중에 담당자가 열어 고치고(필요하면 AI 2차) "개인정보 없음"을 확인해 승인하면 그때부터 참고 자료로 쓰인다.
  승인할 때 주민번호·전화·계좌 등이 남아 있으면 막는다.
흐름 B(바로 저장): 변호사가 원본 파일을 올린다 → 서버가 메모리에서 글자를 뽑아 정규식으로 1차 비식별화해 돌려준다(원본은 저장하지 않음)
→ (AI 가 켜져 있으면) 1차 결과만 조각내어 법인 AWS 모델로 2차 비식별화 → 변호사가 결과를 보고 고친 뒤 저장.
저장할 때 서버가 한 번 더 검사해 주민번호·전화·계좌 등이 남아 있으면 막는다. 저장한 사람이 비식별화 확인자가 된다.

권한: 보기 = 직원, 올리기·고치기·지우기 = 변호사 또는 관리자.
본문은 감사 기록에 남기지 않는다(건수·길이만).
"""

import logging
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from app.api.admin import get_staff_user
from app.core.audit import record
from app.core.config import settings
from app.core.database import get_db
from app.core.timeutil import now
from app.drafting import deidentify, llm
from app.models.draft import DraftExemplar
from app.models.user import User

log = logging.getLogger(__name__)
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
    service_slug: str | None = Field(default=None, min_length=2, max_length=40)
    # 검토 대기 → 승인(이 요청을 보낸 사람이 비식별화 확인자가 된다)
    approve: bool = False
    ai_used: bool | None = None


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
        "updated_at": e.updated_at, "report": e.deid_report, "pending": e.deidentified_checked_by is None,
        "ai_current": _ai_current(e.deid_report or {}), "source": e.source,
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


@router.post("/upload")
async def upload_pending(request: Request, files: list[UploadFile] = File(default=[]), text: str | None = Form(default=None),
                         staff: User = Depends(get_editor), db: Session = Depends(get_db)) -> dict:
    """여러 파일을 받아 비식별화한 본만 "검토 대기"로 저장한다. 원본은 저장하지 않는다."""
    jobs: list[tuple[str, bytes | None, str | None]] = []
    for f in files[:30]:
        data = await f.read(MAX_UPLOAD + 1)
        await f.close()
        jobs.append((f.filename or "파일", data, None))
    if text and text.strip():
        jobs.append(("붙여넣은 본문", None, text))
    if not jobs:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="파일을 올리거나 본문을 붙여 넣어 주세요.")
    results = []
    for name, data, raw in jobs:
        try:
            if data is not None:
                if len(data) > MAX_UPLOAD:
                    raise deidentify.ExtractError("파일은 15MB 까지 올릴 수 있습니다.")
                raw = deidentify.extract_text(name, data)
            out, rep = deidentify.regex_pass(raw or "")
            if len(out.strip()) < 50:
                raise deidentify.ExtractError("본문이 너무 짧습니다.")
        except deidentify.ExtractError as e:
            results.append({"name": name, "ok": False, "error": str(e)})
            continue
        except Exception:
            log.exception("exemplar upload: 글자 처리 실패")  # 본문·파일 이름은 남기지 않는다
            results.append({"name": name, "ok": False, "error": "파일을 처리하지 못했습니다. 다른 형식(DOCX·HWPX)으로 저장해 다시 올려 주세요."})
            continue
        finally:
            data = raw = None
        slug = deidentify.guess_slug(out) or "unclassified"
        d = rep.as_dict()
        d["guessed"] = slug != "unclassified"
        try:
            # 파일 하나가 저장에 실패해도 나머지는 살린다(파일마다 세이브포인트)
            with db.begin_nested():
                e = DraftExemplar(service_slug=slug, title=_title(db, slug, None), content=out, deid_report=d,
                                  created_by=staff.id, active=True, deidentified_checked_by=None)
                db.add(e)
                db.flush()
        except Exception:
            log.exception("exemplar upload: 저장 실패")
            results.append({"name": name, "ok": False, "error": "저장하지 못했습니다. 다른 형식(DOCX·HWPX)으로 저장해 다시 올려 주세요."})
            continue
        results.append({"name": name, "ok": True, "id": e.id, "service_slug": slug, "leftovers": rep.blocking})
    saved = [r for r in results if r["ok"]]
    record(db, "exemplar.upload", actor_id=staff.id, target_type="exemplar", target_id=None,
           detail={"files": len(jobs), "saved": len(saved), "failed": len(jobs) - len(saved)}, request=request)
    db.commit()
    # 응답에 파일 이름은 돌려주지만 저장하지는 않는다(의뢰인 이름이 들어 있을 수 있음)
    return {"results": results}


@router.post("/redo-pending")
def redo_pending(request: Request, staff: User = Depends(get_editor), db: Session = Depends(get_db)) -> dict:
    """검토 대기 건에 개인정보 지우기(정규식)를 다시 돌린다 — 규칙을 고친 뒤 이미 올린 서면에도 적용하려고.
    이미 지운 자리표시([갑]·[주소] 등)는 그대로 두고, 놓쳤던 것만 더 지운다. 승인된 건은 건드리지 않는다."""
    rows = db.scalars(select(DraftExemplar).where(DraftExemplar.deidentified_checked_by.is_(None))).all()
    changed = 0
    for e in rows:
        out, rep = deidentify.regex_pass(e.content)
        if out == e.content:
            continue
        d = rep.as_dict()
        old = e.deid_report or {}
        d["ai_used"] = bool(old.get("ai_used"))
        d["guessed"] = bool(old.get("guessed"))
        d.update({k: old[k] for k in ("ai_state", "ai_started", "ai_error", "ai_warnings", "ai_v") if k in old})
        if e.service_slug == "unclassified" and (slug := deidentify.guess_slug(out)):
            e.service_slug, d["guessed"] = slug, True
        e.content, e.deid_report = out, d
        changed += 1
    record(db, "exemplar.redo", actor_id=staff.id, target_type="exemplar", target_id=None,
           detail={"pending": len(rows), "changed": changed}, request=request)
    db.commit()
    return {"pending": len(rows), "changed": changed}


# ---------- 검토 대기 전체를 AI 로 한 번 더(백그라운드) ----------
# 상태는 각 서면의 deid_report 에 남긴다(워커가 2개라 메모리에 두지 않는다):
#   ai_state = queued(차례 기다림) | running(처리 중) , 끝나면 ai_used=True 와 함께 지운다. 실패하면 ai_error.
# 서버가 중간에 재시작되면 queued 가 남는데, 버튼을 다시 누르면 이어서 돈다. running 이 오래되면(15분) 다시 맡는다.
AI_STALE = timedelta(minutes=15)
_PH = re.compile(r"\[[^\]\n]{1,12}\]")


def _rep(e: DraftExemplar, **kw) -> None:
    e.deid_report = {k: v for k, v in {**(e.deid_report or {}), **kw}.items() if v is not None}  # 새 dict 로 바꿔야 저장된다


AI_PARALLEL = 3  # 한 서면의 조각을 몇 개씩 동시에 보낼지(조각 하나에 1분 안팎)


def _ai_whole(text: str) -> tuple[str, list[str]]:
    """조각을 AI_PARALLEL 개씩 동시에 보낸다. 이미 쓰인 자리표시는 본문 전체에서 모아 알려 준다.
    한 조각이라도 실패하면 예외가 그대로 올라가 그 서면은 실패로 남는다(본문은 바뀌지 않는다)."""
    chunks = deidentify.split_chunks(text)
    known = sorted(set(_PH.findall(text)))
    with ThreadPoolExecutor(max_workers=AI_PARALLEL) as pool:
        results = list(pool.map(lambda ch: deidentify.ai_pass(ch, known), chunks))
    warns = [f"{i + 1}번째 조각: {x}" for i, (_, w) in enumerate(results) for x in w]
    return "\n".join(o for o, _ in results), warns


def _claim(db: Session, ex_id: int) -> str | None:
    """한 건을 맡는다. 다른 워커가 이미 맡았으면 None."""
    q = select(DraftExemplar).where(DraftExemplar.id == ex_id, DraftExemplar.deidentified_checked_by.is_(None))
    e = db.scalars(q.with_for_update(skip_locked=True)).first()
    r = (e.deid_report or {}) if e else {}
    if not e or r.get("ai_state") not in ("queued", "running"):
        db.rollback()
        return None
    if r.get("ai_state") == "running" and r.get("ai_started", "") > (now() - AI_STALE).isoformat():
        db.rollback()
        return None
    _rep(e, ai_state="running", ai_started=now().isoformat())
    content = e.content
    db.commit()
    return content


def run_ai_pending(bind: Engine | Connection) -> None:
    with Session(bind=bind) as db:
        ids = db.scalars(select(DraftExemplar.id).where(DraftExemplar.deidentified_checked_by.is_(None)).order_by(DraftExemplar.id)).all()
        fails = 0
        for ex_id in ids:
            content = _claim(db, ex_id)
            if content is None:
                continue
            err = None
            try:
                out, warns = _ai_whole(content)
            except llm.DraftingDisabled:
                err, out, warns = "AI 가 꺼져 있습니다.", None, []
            except llm.LLMError as x:
                err, out, warns = str(x)[:200], None, []
            except Exception as x:  # noqa: BLE001 — 한 건이 실패해도 멈춰 있지 않게
                log.exception("exemplar ai batch failed (id=%s)", ex_id)
                err, out, warns = f"AI 처리 중 오류({type(x).__name__})", None, []
            e = db.get(DraftExemplar, ex_id)
            if e is None:
                continue
            if out is not None and e.content == content and e.deidentified_checked_by is None:
                rep = deidentify.check(out).as_dict()
                old = e.deid_report or {}
                e.content = out
                e.deid_report = {**rep, "guessed": bool(old.get("guessed")), "ai_used": True, "ai_v": deidentify.AI_VERSION, "ai_warnings": warns[:20]}
                fails = 0
            elif out is not None:
                _rep(e, ai_state=None, ai_started=None)  # 그사이 사람이 고쳤으면 덮어쓰지 않는다
            else:
                _rep(e, ai_state=None, ai_started=None, ai_error=err)
                fails += 1
            db.commit()
            if fails >= 3:  # 연달아 실패하면(권한·한도 문제 등) 나머지는 기다림 표시를 지우고 멈춘다
                for rest in db.scalars(select(DraftExemplar).where(DraftExemplar.deidentified_checked_by.is_(None))).all():
                    if (rest.deid_report or {}).get("ai_state") == "queued":
                        _rep(rest, ai_state=None, ai_error="앞선 서면들이 연달아 실패해 멈췄습니다. 잠시 뒤 다시 눌러 주세요.")
                db.commit()
                return


def _ai_status(db: Session) -> dict:
    rows = db.scalars(select(DraftExemplar).where(DraftExemplar.deidentified_checked_by.is_(None))).all()
    reps = [r.deid_report or {} for r in rows]
    return {"ai_enabled": settings.drafting_enabled, "pending": len(rows),
            "done": sum(1 for r in reps if _ai_current(r)),
            "waiting": sum(1 for r in reps if r.get("ai_state") in ("queued", "running")),
            "failed": sum(1 for r in reps if r.get("ai_error") and not _ai_current(r)),
            # 실패 이유별 건수(많은 순 3개) — 화면에 그대로 보여 원인을 알 수 있게
            "errors": Counter(r["ai_error"] for r in reps if r.get("ai_error") and not _ai_current(r)).most_common(3)}


def _ai_current(r: dict) -> bool:
    """지금 판의 AI 지시문으로 확인을 마쳤는가(예전 판으로 확인한 건은 '한 번에 확인'이 다시 돌린다)."""
    return bool(r.get("ai_used")) and (r.get("ai_v") or 1) >= deidentify.AI_VERSION


@router.get("/ai-pending")
def ai_pending_status(_: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    return _ai_status(db)


@router.post("/ai-pending")
def ai_pending_start(request: Request, background: BackgroundTasks, staff: User = Depends(get_editor), db: Session = Depends(get_db)) -> dict:
    """AI 를 아직 거치지 않은 검토 대기 건을 모두 차례에 올리고 백그라운드로 돌린다. 다시 누르면 남은 것만 이어서 돈다."""
    if not settings.drafting_enabled:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI 가 아직 켜져 있지 않습니다.")
    queued = 0
    for e in db.scalars(select(DraftExemplar).where(DraftExemplar.deidentified_checked_by.is_(None))).all():
        r = e.deid_report or {}
        if _ai_current(r) or r.get("ai_state") == "running":
            continue
        _rep(e, ai_state="queued", ai_error=None)
        queued += 1
    record(db, "exemplar.ai_batch", actor_id=staff.id, target_type="exemplar", target_id=None, detail={"queued": queued}, request=request)
    db.commit()
    background.add_task(run_ai_pending, db.get_bind())
    return _ai_status(db)


@router.post("/ai-pending/stop")
def ai_pending_stop(request: Request, staff: User = Depends(get_editor), db: Session = Depends(get_db)) -> dict:
    """차례를 기다리는 건을 모두 빼서 멈춘다. 지금 AI 에 가 있는 한 건은 끝나면 결과가 저장된다.
    서버가 재시작돼 일이 끊긴 뒤 '확인 중'으로 남은 표시를 지우는 데도 쓴다."""
    stopped = 0
    for e in db.scalars(select(DraftExemplar).where(DraftExemplar.deidentified_checked_by.is_(None))).all():
        if (e.deid_report or {}).get("ai_state") in ("queued", "running"):
            _rep(e, ai_state=None, ai_started=None)
            stopped += 1
    record(db, "exemplar.ai_batch_stop", actor_id=staff.id, target_type="exemplar", target_id=None, detail={"stopped": stopped}, request=request)
    db.commit()
    return _ai_status(db)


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


class BulkApproveIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)


def _bulk_skip_reason(e: DraftExemplar | None) -> str | None:
    """한 번에 승인할 수 없는 이유. 지금 판 지시문으로 AI 확인을 마쳤고, 번호가 남지 않았고, 상품이 정해진 대기 건만 된다."""
    if not e:
        return "없는 서면"
    if e.deidentified_checked_by is not None:
        return "이미 승인됨"
    r = e.deid_report or {}
    if r.get("ai_state") in ("queued", "running"):
        return "AI 확인 중"
    if not _ai_current(r):
        return "AI 확인 전"
    if e.service_slug == "unclassified":
        return "상품 미분류"
    if deidentify.check(e.content).blocking:
        return "남은 개인정보"
    return None


@router.post("/approve-bulk")
def approve_bulk(payload: BulkApproveIn, request: Request, staff: User = Depends(get_editor), db: Session = Depends(get_db)) -> dict:
    """AI 확인을 마친 대기 건을 골라 한 번에 승인한다. 조건이 안 맞는 건은 건너뛰고 이유를 돌려준다."""
    approved, skipped = [], []
    for ex_id in dict.fromkeys(payload.ids):
        e = db.get(DraftExemplar, ex_id)
        why = _bulk_skip_reason(e)
        if why:
            skipped.append({"id": ex_id, "reason": why})
            continue
        old = e.deid_report or {}
        e.deid_report = {**old, **deidentify.check(e.content).as_dict(), "ai_used": True, "ai_v": old.get("ai_v")}
        e.deidentified_checked_by, e.checked_at, e.updated_at = staff.id, now(), now()
        approved.append(ex_id)
    record(db, "exemplar.approve_bulk", actor_id=staff.id, target_type="exemplar", target_id=None,
           detail={"approved": approved, "skipped": len(skipped)}, request=request)
    db.commit()
    return {"approved": approved, "skipped": skipped}


@router.get("")
def list_exemplars(service_slug: str | None = None, pending: bool | None = None, _: User = Depends(get_staff_user), db: Session = Depends(get_db)) -> dict:
    q = select(DraftExemplar).order_by(DraftExemplar.id.desc())
    if service_slug:
        q = q.where(DraftExemplar.service_slug == service_slug)
    if pending is True:
        q = q.where(DraftExemplar.deidentified_checked_by.is_(None))
    elif pending is False:
        q = q.where(DraftExemplar.deidentified_checked_by.is_not(None))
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
    approved = e.deidentified_checked_by is not None
    old_rep = e.deid_report or {}
    ai_used = payload.ai_used if payload.ai_used is not None else bool(old_rep.get("ai_used"))
    # 이번 편집에서 처음 AI 를 거쳤으면 지금 판 지시문이다. 원래 AI 확인 건이면 예전 판 표시를 그대로 둔다
    ai_v = old_rep.get("ai_v") if old_rep.get("ai_used") else (deidentify.AI_VERSION if ai_used else None)
    if payload.content is not None:
        content = deidentify.normalize(payload.content)
        if approved or payload.approve:
            rep = _blocked(content)  # 쓰이는(쓰일) 예시는 번호가 남아 있으면 막는다
        else:
            rep = deidentify.check(content).as_dict()  # 검토 대기 중 임시 저장은 막지 않는다
        rep["ai_used"] = ai_used
        if ai_v:
            rep["ai_v"] = ai_v
        e.content, e.deid_report = content, rep
        if approved:
            # 쓰이는 예시의 본문을 고친 사람이 다시 확인한 것으로 본다
            e.deidentified_checked_by, e.checked_at = staff.id, now()
        changed.append("content")
    if payload.approve and not approved:
        if payload.content is None:
            rep = _blocked(e.content)
            rep["ai_used"] = ai_used
            if ai_v:
                rep["ai_v"] = ai_v
            e.deid_report = rep
        if e.service_slug == "unclassified" and not payload.service_slug:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="상품을 골라 주세요.")
        e.deidentified_checked_by, e.checked_at = staff.id, now()
        changed.append("approve")
    if payload.service_slug is not None:
        if not SLUG.match(payload.service_slug) or payload.service_slug == "unclassified":
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="상품을 골라 주세요.")
        if payload.service_slug != e.service_slug:
            # 사람이 고른 분류 — "자동 분류" 표시를 지우고, 자동 제목이면 새 상품 기준으로 다시 붙인다
            if re.match(r"^[a-z][a-z0-9-]+ 예시 \d+$", e.title):
                e.title = _title(db, payload.service_slug, None)
            e.service_slug = payload.service_slug
        e.deid_report = {**(e.deid_report or {}), "guessed": False}
        changed.append("service_slug")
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
