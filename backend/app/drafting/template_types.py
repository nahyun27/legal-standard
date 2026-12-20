"""서면 템플릿 자료형 — 분야별 템플릿 파일(templates_*.py)이 함께 쓴다."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Section:
    key: str
    title: str
    guidance: str


@dataclass(frozen=True)
class DraftTemplate:
    slug: str
    title: str
    instructions: str
    sections: tuple[Section, ...]
    allowed_citations: tuple[str, ...] = field(default_factory=tuple)
    placeholder: bool = True
