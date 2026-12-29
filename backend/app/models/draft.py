"""서면 초안(AI 생성·직접 수정)과 초안 예시 서면.

초안은 고칠 때마다 새 버전으로 쌓는다(덮어쓰지 않는다). 버전마다 누가·어떤 모델로·어떤 추가 프롬프트로 만들었는지,
어느 예시 서면을 참고했는지 남긴다 — 기획서 VIII "AI 로그 보존"을 B 체제에서 미리 쌓아 두는 것.
초안은 직원 화면에서만 보인다. 고객에게 나가는 것은 변호사 검수를 거친 서면 파일뿐이다(검수 흐름은 그대로).
사건 정보는 비밀유지 대상 — 초안 본문을 로그·감사 기록에 남기지 않는다.
"""

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class DocumentDraft(Base):
    __tablename__ = "document_drafts"
    __table_args__ = (UniqueConstraint("case_id", "version", name="uq_document_drafts_case_version"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source: Mapped[str] = mapped_column(String(10), nullable=False)  # ai | human
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="ready")  # generating | ready | failed
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # 다시 생성할 때 담당자가 덧붙인 지시(예: "청구원인을 더 짧게"). 템플릿·프롬프트 개선 자료가 된다.
    extra_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 어느 버전을 바탕으로 고쳤는지(AI 고쳐 쓰기·직접 수정). 처음부터 생성하면 None
    base_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    exemplar_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # 허용 목록에 없는 법령·판례 인용 — [{"kind", "ref"}]. 변호사가 원문을 확인해야 한다.
    flagged_citations: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DraftExemplar(Base):
    """초안 생성 때 문체·구성의 본보기로 넣는 잘 쓴 서면. 반드시 비식별화한 본문만 넣는다.

    같은 상품(service_slug)의 활성·비식별화 확인된 예시 중 사건의 문진 답변·경위와 낱말이 많이 겹치는 것부터 고른다
    (drafting/retrieve.py, BM25). 뜻으로 비교하는 임베딩 검색으로 바꾸려면 drafting/service.py 의 pick_exemplars 만 바꾸면 된다.
    """

    __tablename__ = "draft_exemplars"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    service_slug: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 비식별화(이름·주민번호·주소·계좌 제거)를 확인한 변호사. 확인 전에는 생성에 쓰지 않는다.
    deidentified_checked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    # 관리자 화면 업로드(0009): 올린 사람·확인 시각·비식별화 결과 요약(건수·남은 의심 낱말 — 본문은 넣지 않는다)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deid_report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # 0011: upload(관리자 화면에서 올림) | final(변호사가 검수 승인한 우리 사건 최종본을 비식별화해 자동으로 넣음)
    source: Mapped[str] = mapped_column(String(10), nullable=False, default="upload", server_default="upload")
    # 최종본이면 어느 사건에서 왔는지(사건당 하나). 사건을 지우면 끊긴다
    case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id", ondelete="SET NULL"), nullable=True, unique=True, index=True)


class DraftStyleRule(Base):
    """상품별 '이 법인 변호사의 작성 규칙'. 초안 지시문에 들어가며 예시 서면보다 우선한다.

    AI 가 AI 초안과 변호사 최종본의 차이에서 제안(pending)하고, 변호사·관리자가 승인(active)해야 쓰인다.
    직접 적어 넣은 규칙(source=human)은 바로 쓰인다. 사건 고유 사실·이름·금액은 넣지 않는다.
    """

    __tablename__ = "draft_style_rules"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    service_slug: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending", server_default="pending")  # pending | active | off
    source: Mapped[str] = mapped_column(String(10), nullable=False, default="ai", server_default="ai")  # ai | human
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
