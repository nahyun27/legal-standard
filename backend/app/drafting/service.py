"""초안 버전 만들기와 백그라운드 생성.

생성은 1~2분 걸릴 수 있어 요청 안에서 기다리지 않는다: "generating" 버전을 먼저 만들어 돌려주고,
응답 뒤 백그라운드에서 모델을 불러 채운다(화면은 몇 초마다 다시 읽는다). 백그라운드는 요청과 다른 DB 세션을 쓴다.
서버가 생성 도중 재시작되면 그 버전은 "generating"으로 남는다 — STALE_AFTER 가 지나면 실패로 바꾼다.
"""

import logging
import time
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.timeutil import aware, now
from app.drafting import citations, llm, prompt, retrieve
from app.drafting.templates import template_for
from app.models.case import Case
from app.models.draft import DocumentDraft, DraftExemplar, DraftStyleRule

log = logging.getLogger(__name__)

STALE_AFTER = timedelta(minutes=10)
FINAL_BOOST = 1.3
MAX_RULES = 40


def active_rules(db: Session, slug: str) -> list[str]:
    """그 상품에 쓰는(승인된) 작성 규칙. 먼저 만든 것부터."""
    rows = db.scalars(select(DraftStyleRule).where(DraftStyleRule.service_slug == slug, DraftStyleRule.status == "active")
                      .order_by(DraftStyleRule.id).limit(MAX_RULES)).all()
    return [r.text for r in rows]


def next_version(db: Session, case_id: int) -> int:
    return (db.scalar(select(func.max(DocumentDraft.version)).where(DocumentDraft.case_id == case_id)) or 0) + 1


def get_version(db: Session, case_id: int, version: int) -> DocumentDraft | None:
    return db.scalar(select(DocumentDraft).where(DocumentDraft.case_id == case_id, DocumentDraft.version == version))


def expire_stale(db: Session, case_id: int) -> None:
    rows = db.scalars(select(DocumentDraft).where(DocumentDraft.case_id == case_id, DocumentDraft.status == "generating")).all()
    changed = False
    for d in rows:
        if d.created_at and now() - aware(d.created_at) > STALE_AFTER:
            d.status, d.error = "failed", "생성 시간이 초과되었습니다. 다시 생성해 주세요."
            changed = True
    if changed:
        db.commit()


def pick_exemplars(db: Session, slug: str, intake: dict | None = None) -> list[DraftExemplar]:
    """같은 상품의 활성·비식별화 확인된 예시 중 이 사건과 비슷한 것부터, 개수·글자 수 상한 안에서 고른다.
    비슷함은 문진 답변·경위와의 낱말 겹침(drafting/retrieve.py). 사건 내용이 없으면 최신순."""
    rows = db.scalars(
        select(DraftExemplar)
        .where(DraftExemplar.service_slug == slug, DraftExemplar.active.is_(True), DraftExemplar.deidentified_checked_by.is_not(None))
        .order_by(DraftExemplar.id.desc())
    ).all()
    query = retrieve.case_query(intake)
    if query.strip():
        # 변호사 최종본은 같은 점수면 앞에 오도록 조금 더 쳐 준다
        scored = [(sc * (FINAL_BOOST if ex.source == "final" else 1), ex) for sc, ex in retrieve.rank(query, rows)]
        ordered = [ex for _, ex in sorted(scored, key=lambda x: (-x[0], x[1].source != "final", -x[1].id))]
    else:
        ordered = sorted(rows, key=lambda ex: (ex.source != "final", -ex.id))
    picked, budget = [], settings.DRAFT_EXEMPLAR_CHAR_BUDGET
    for ex in ordered:
        if len(picked) >= settings.DRAFT_MAX_EXEMPLARS:
            break
        if len(ex.content) > budget:
            continue
        picked.append(ex)
        budget -= len(ex.content)
    return picked


def save_human(db: Session, c: Case, content: str, base_version: int | None, user_id: int) -> DocumentDraft:
    d = DocumentDraft(
        case_id=c.id, version=next_version(db, c.id), content=content, source="human", status="ready",
        base_version=base_version, exemplar_ids=[], created_by=user_id,
        flagged_citations=citations.flag(content, template_for(c.service_slug).allowed_citations),
    )
    db.add(d)
    db.flush()
    return d


def start_ai(db: Session, c: Case, extra_prompt: str | None, base_version: int | None, user_id: int | None) -> DocumentDraft:
    d = DocumentDraft(
        case_id=c.id, version=next_version(db, c.id), content="", source="ai", status="generating",
        model=llm.model_name(), extra_prompt=extra_prompt or None, base_version=base_version,
        exemplar_ids=[], flagged_citations=[], created_by=user_id,
    )
    db.add(d)
    db.flush()
    return d


def auto_start(db: Session, c: Case) -> int | None:
    """결제 완료 직후 첫 AI 초안을 자동으로 시작한다(변호사가 사건을 열 때 이미 초안이 있게).
    AI 가 꺼져 있거나, 개별 견적 상품(심화 상담)이거나, 이미 초안이 있으면 하지 않는다. 시작했으면 버전 id."""
    from app.core.audit import record
    from app.core.catalog import get_product
    from app.models.case import CaseStatus

    product = get_product(c.service_slug)
    if not settings.drafting_enabled or c.status != CaseStatus.REVIEWING or product is None or product.is_quote:
        return None
    if db.scalar(select(DocumentDraft.id).where(DocumentDraft.case_id == c.id).limit(1)):
        return None
    d = start_ai(db, c, None, None, None)
    record(db, "draft.generate", actor_id=None, target_type="case", target_id=c.id,
           detail={"version": d.version, "model": d.model, "auto": True})
    db.commit()
    return d.id


def run_ai(bind: Engine | Connection, draft_id: int) -> None:
    """백그라운드에서 실행. 실패해도 예외를 밖으로 내지 않고 버전에 실패 사유를 남긴다(사건 본문은 남기지 않는다)."""
    with Session(bind=bind) as db:
        d = db.get(DocumentDraft, draft_id)
        if d is None or d.status != "generating":
            return
        c = db.get(Case, d.case_id)
        tpl = template_for(c.service_slug)
        base = get_version(db, c.id, d.base_version) if d.base_version else None
        exemplars = pick_exemplars(db, c.service_slug, c.intake)
        system, messages = prompt.build(c, tpl, exemplars, base.content if base else None, d.extra_prompt, active_rules(db, c.service_slug))
        started = time.monotonic()
        try:
            text, usage = llm.generate(system, messages)
        except (llm.DraftingDisabled, llm.LLMError) as e:
            d.status, d.error = "failed", str(e)
        except Exception as e:  # noqa: BLE001 — 어떤 실패든 "생성 중"에 멈춰 있지 않게
            log.exception("draft generation failed (draft_id=%s)", draft_id)
            d.status, d.error = "failed", f"초안 생성 중 오류가 났습니다({type(e).__name__})."
        else:
            d.content, d.status = text, "ready"
            d.model = usage.get("model") or d.model
            d.input_tokens, d.output_tokens = usage.get("input_tokens"), usage.get("output_tokens")
            d.exemplar_ids = [ex.id for ex in exemplars]
            d.flagged_citations = citations.flag(text, tpl.allowed_citations)
        d.latency_ms = int((time.monotonic() - started) * 1000)
        db.commit()
