"""변호사 최종본에서 배우기 — 검수 승인 뒤 백그라운드에서 한 번 돈다.

1) 최종본을 비식별화해 예시 서면 '검토 대기'에 넣는다(source=final). 승인해야 초안에 쓰인다.
2) AI 초안이 있었으면 최종본과 비교해 얼마나 그대로 남았는지(kept)를 사건에 남긴다 — 초안 품질 지표.
3) AI 가 켜져 있으면 "변호사가 고친 점"을 다른 사건에도 쓸 수 있는 일반 규칙 문장으로 뽑아 둔다(notes).
   작성 규칙 화면에서 이 메모들을 모아 규칙을 제안받고, 변호사가 승인한 것만 지시문에 들어간다.

사건 본문은 로그·감사 기록에 남기지 않는다. 실패해도 검수 흐름에는 영향이 없다.
"""

import logging
import re
from difflib import SequenceMatcher

from sqlalchemy import func, select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from app.core import storage
from app.core.config import settings
from app.core.timeutil import now
from app.drafting import deidentify, fill, llm
from app.models.case import Case
from app.models.draft import DocumentDraft, DraftExemplar

log = logging.getLogger(__name__)

MAX_WORDS = 15_000
MAX_NOTES = 10

NOTES_SYSTEM = """당신은 한국 법무법인의 서면 품질 담당자입니다. 같은 사건에 대해 AI가 쓴 [AI 초안]과 담당 변호사가 고쳐 확정한 [최종본]을 받습니다.
변호사가 무엇을 어떻게 고쳤는지 비교해, 같은 종류의 다른 사건 초안에도 그대로 적용할 수 있는 작성 규칙으로 정리하세요.

- 한 줄에 규칙 하나, "- " 로 시작합니다. 많아야 10개, 중요한 것부터.
- 구체적으로 씁니다: 어떤 섹션에서, 무엇을, 어떻게(가능하면 변호사가 쓴 정형 문구를 그대로 인용).
  예: "- 신청취지는 '채무자는 채권자에게 금 ○○원 및 이에 대하여 … 지급하라'는 문구로 쓴다."
- 이 사건에만 해당하는 사실, 사람·회사 이름, 금액, 날짜, 주소, 사건번호는 절대 쓰지 않습니다(○○ 로 둡니다).
- 오타·띄어쓰기 수정이나 사실관계를 채워 넣은 것처럼 이 사건에만 해당하는 고침은 규칙으로 만들지 않습니다.
- 고친 점이 거의 없으면 "- (없음)" 한 줄만 씁니다. 설명이나 머리말은 쓰지 않습니다."""


def _words(t: str) -> list[str]:
    return re.findall(r"\S+", t or "")[:MAX_WORDS]


def kept_ratio(ai: str, final: str) -> float:
    """최종본 낱말 중 AI 초안에서 그대로 이어져 남은 비율(0~1)."""
    a, b = _words(ai), _words(final)
    if not b:
        return 0.0
    m = SequenceMatcher(None, a, b, autojunk=False)
    return round(sum(x.size for x in m.get_matching_blocks()) / len(b), 3)


def _known_names(c: Case) -> list[tuple[str, str]]:
    pairs = []
    client = ((c.intake or {}).get("client_name") or "").strip()
    if len(client) >= 2:
        pairs.append((client, "[갑]"))
    if c.opponent_name and len(c.opponent_name.strip()) >= 2:
        pairs.append((c.opponent_name.strip(), "[을]"))
    return pairs


def mask(text: str, c: Case) -> str:
    """사건에서 아는 이름을 먼저 가리고, 규칙(정규식) 비식별화를 거친다."""
    for name, ph in _known_names(c):
        text = text.replace(name, ph)
    return deidentify.regex_pass(text)[0]


def final_text(c: Case) -> str:
    f = next((x for x in c.files if x.id == c.approved_file_id), None)
    if f is None:
        raise deidentify.ExtractError("검수 승인된 서면 파일이 없습니다.")
    data = storage.open_path(f.stored_name).read_bytes()
    return deidentify.normalize(deidentify.extract_text(f.filename, data))


def _latest_ai(db: Session, case_id: int) -> DocumentDraft | None:
    return db.scalar(select(DocumentDraft).where(DocumentDraft.case_id == case_id, DocumentDraft.source == "ai", DocumentDraft.status == "ready")
                     .order_by(DocumentDraft.version.desc()).limit(1))


def notes_from(ai: str, final: str) -> list[str]:
    text, _ = llm.generate(NOTES_SYSTEM, [{"role": "user", "text": f"[AI 초안]\n{ai}\n[AI 초안 끝]\n\n[최종본]\n{final}\n[최종본 끝]"}], max_tokens=4000)
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("- "):
            continue
        line = line[2:].strip()
        if not line or "(없음)" in line:
            continue
        out.append(line[:300])
    return out[:MAX_NOTES]


def _exemplar_title(db: Session, slug: str) -> str:
    n = db.scalar(select(func.count()).select_from(DraftExemplar).where(DraftExemplar.service_slug == slug)) or 0
    return f"{slug} 예시 {n + 1}"


def learn_from_final(bind: Engine | Connection, case_id: int) -> bool:
    """반환: 예시 서면 검토 대기에 새로 넣었으면 True(호출한 쪽이 AI 확인을 이어서 돌린다)."""
    with Session(bind=bind) as db:
        c = db.get(Case, case_id)
        if c is None or not c.approved_file_id:
            return False
        metrics: dict = {"at": now().isoformat(), "file_id": c.approved_file_id}
        added = False
        try:
            final = final_text(c)
        except deidentify.ExtractError as e:
            c.draft_metrics = {**metrics, "error": str(e)}
            db.commit()
            return False
        except Exception as e:  # noqa: BLE001
            log.warning("learn: 최종본을 읽지 못함 (case_id=%s, %s)", case_id, type(e).__name__)
            c.draft_metrics = {**metrics, "error": "최종본 파일을 읽지 못했습니다."}
            db.commit()
            return False
        metrics["final_chars"] = len(final)

        ai = _latest_ai(db, case_id)
        if ai is not None and ai.content.strip():
            # AI 본문의 표시([담당변호사] 등)를 최종본과 같은 값으로 채운 뒤 비교한다 — 채운 자리를 '고친 곳'으로 세지 않게
            ai_text = fill.fill(ai.content, c, fill.lawyer_of(db, c)).replace(fill.SIGN, "")
            metrics.update(ai_version=ai.version, ai_chars=len(ai_text), kept=kept_ratio(ai_text, final))
            if settings.drafting_enabled:
                try:
                    metrics["notes"] = [mask(n, c) for n in notes_from(ai_text, final)]
                except (llm.LLMError, llm.DraftingDisabled) as e:
                    metrics["notes_error"] = str(e)[:200]
                except Exception as e:  # noqa: BLE001
                    log.warning("learn: 고친 점 정리 실패 (case_id=%s, %s)", case_id, type(e).__name__)
                    metrics["notes_error"] = "고친 점을 정리하지 못했습니다."

        exists = db.scalar(select(DraftExemplar.id).where(DraftExemplar.case_id == case_id))
        body = mask(final, c)
        if not exists and len(body.strip()) >= 50:
            rep = deidentify.check(body).as_dict()
            if settings.drafting_enabled:
                rep["ai_state"] = "queued"
            db.add(DraftExemplar(service_slug=c.service_slug, title=_exemplar_title(db, c.service_slug), content=body[: deidentify.MAX_CHARS],
                                 deid_report=rep, created_by=c.reviewer_id, active=True, deidentified_checked_by=None,
                                 source="final", case_id=case_id))
            metrics["exemplar"] = True
            added = True
        c.draft_metrics = metrics
        db.commit()
        return added


def run_after_approve(bind: Engine | Connection, case_id: int) -> None:
    """검수 승인 뒤 백그라운드. 예시를 새로 넣었으면 그 건의 AI 개인정보 확인까지 이어서 한다."""
    try:
        added = learn_from_final(bind, case_id)
    except Exception:  # noqa: BLE001 — 검수 흐름에 영향 없게
        log.exception("learn_from_final failed (case_id=%s)", case_id)
        return
    if added and settings.drafting_enabled:
        from app.api.exemplars import run_ai_pending

        run_ai_pending(bind)


