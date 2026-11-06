"""감사 요청문 → Action Item 초안(DRAFT) 추출.

담당: 유수환 · ADR-007 3단계 · contracts §0-3, §3.1, §6.1

- LLM(GPT-4o-mini Structured Outputs)은 요청문을 **Action Item 후보로 나누는 일만** 합니다.
  규제 적합성·증빙 적격성·승인 판단은 하지 않습니다 (contracts §0-3).
- LLM 결과는 아래 Python 규칙으로 다시 검사한 뒤 돌려줍니다.
  · 범위 칸(제품·Lot·변경번호)은 **요청문에 그대로 적힌 값만** 남깁니다. 없는 값을 만들어 내면 버립니다.
  · 증빙 유형은 마스터 데이터 목록(app.master_data.EVIDENCE_TYPES)에 있는 코드만 남깁니다.
  · Action Item 1개 = 부서 1개. 증빙 유형이 서로 다른 부서로 가면 DRAFT 단계에서 나눕니다
    (app.master_data.departments_for 기준, docs/proposal-assignment-front-room.md P2 — PROPOSED).
- 결과는 모두 DRAFT 후보입니다. 사용자가 확인해야 다음 단계로 갑니다 (contracts §0-4).
- 이 모듈은 DB·Audit Trail에 쓰지 않습니다. 저장과 `ACTION_ITEMS_EXTRACTED` 기록은 API 계층에서 합니다
  (기록 payload에 넣을 model·prompt_version을 결과에 담아 돌려줍니다).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal, Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from app.master_data import EVIDENCE_TYPES, departments_for

PROMPT_VERSION = "action-item-extraction/v2"

# LLM이 고를 수 있는 코드 — 마스터 데이터 12개 중 OTHER를 뺀 11개.
# OTHER는 필수 증빙을 채울 수 없어(master-data §4) 요청 유형으로 고르게 하지 않습니다.
# EVIDENCE_TYPES와 어긋나면 테스트가 실패합니다.
EvidenceTypeCode = Literal[
    "SOP", "CHANGE_CONTROL", "VALIDATION", "STABILITY", "DEVIATION", "CAPA",
    "MBR", "QI", "COA", "TRAINING", "CALIBRATION",
]

# 프롬프트에만 쓰는 설명 (화면 이름은 EVIDENCE_TYPES)
CODE_HINTS: dict[str, str] = {
    "SOP": "표준작업절차서",
    "CHANGE_CONTROL": "변경 요청서, 변경 승인 기록, 변경 영향평가",
    "VALIDATION": "밸리데이션 계획서(Protocol)·보고서(Report)·원자료",
    "STABILITY": "안정성 시험 계획·결과·원자료",
    "DEVIATION": "일탈 보고서, 조사·원인분석 기록",
    "CAPA": "시정·예방조치 기록과 효과성 확인",
    "MBR": "제조기록서(배치 기록), 칭량·불출·포장 정산 기록",
    "QI": "품질 개선(QI) 계획",
    "COA": "원자재 시험성적서(CoA)",
    "TRAINING": "교육훈련 기록",
    "CALIBRATION": "장비 교정·적합성 기록",
}
MAX_ITEMS = 10
SCOPE_FIELDS = ("product_code", "lot_code", "change_number")


# ---------------------------------------------------------------------------
# LLM 출력 스키마 (Structured Outputs) — 모든 필드 필수, null 허용은 명시
# ---------------------------------------------------------------------------


class LlmActionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(description="짧은 제목. 요청된 문서·자료 이름")
    description: str = Field(description="요청 원문 중 이 항목에 해당하는 부분")
    evidence_type_codes: list[EvidenceTypeCode] = Field(description="필요한 증빙 유형 코드")
    product_code: str | None = Field(description="요청문에 적힌 제품 코드. 없으면 null")
    lot_code: str | None = Field(description="요청문에 적힌 Lot 번호. 없으면 null")
    change_number: str | None = Field(description="요청문에 적힌 변경번호. 없으면 null")


class LlmExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[LlmActionItem] = Field(description="문서·자료 요청마다 하나. 문서 요청이 없으면 빈 목록")


# ---------------------------------------------------------------------------
# LLM 호출 인터페이스 — 실제 구현은 openai_client.py, 테스트는 가짜 구현
# ---------------------------------------------------------------------------

T = TypeVar("T", bound=BaseModel)


class StructuredLLM(Protocol):
    model: str

    def parse(self, system: str, user: str, schema: type[T]) -> T: ...


class ExtractionError(Exception):
    """LLM이 응답을 거부했거나 스키마에 맞지 않는 응답을 준 경우."""


# ---------------------------------------------------------------------------
# 결과
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ExtractedActionItem:
    title: str
    description: str
    evidence_type_codes: list[str]
    product_code: str | None
    lot_code: str | None
    change_number: str | None


@dataclass(frozen=True)
class ExtractionResult:
    items: list[ExtractedActionItem]
    model: str
    prompt_version: str
    # 규칙 검사에서 고친 내용 (예: 요청문에 없는 범위 값 제거). ACTION_ITEMS_EXTRACTED payload에 함께 남길 수 있음
    corrections: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 프롬프트
# ---------------------------------------------------------------------------


def build_system_prompt() -> str:
    codes = "\n".join(f"- {code}: {EVIDENCE_TYPES[code]} — {hint}" for code, hint in CODE_HINTS.items())
    return f"""너는 의료기기 감사 현장에서 Scribe가 기록한 감사관 요청문을 Action Item으로 나누는 도우미다.

규칙:
1. 감사관이 보여 달라고 요청한 문서·자료마다 Action Item을 하나 만든다. 요청문에 나온 순서를 지킨다.
2. 같은 자료를 가리키는 표현은 하나로 합친다. 조사 기록과 CAPA처럼 한 자료 묶음이면 증빙 유형을 여러 개 넣어도 된다.
3. 문서·자료 요청이 없는 문장(일정, 인사, 질문에 대한 답변 등)이면 items를 빈 목록으로 둔다.
4. 증빙 유형은 아래 코드 중에서만 고른다.
{codes}
5. product_code, lot_code, change_number는 요청문에 **그대로 적힌 값만** 쓴다. 적혀 있지 않으면 null이다. 추측하거나 다른 문장에서 가져오지 않는다.
6. 문서가 적합한지, 승인됐는지, 규정에 맞는지는 판단하지 않는다.
"""


# ---------------------------------------------------------------------------
# 추출
# ---------------------------------------------------------------------------


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s).upper()


def _scope_in_text(value: str | None, text: str) -> str | None:
    """요청문에 그대로 있는 값만 대문자로 정리해 돌려줍니다."""
    if value is None or not value.strip():
        return None
    return value.strip().upper() if _norm(value) in _norm(text) else None


def _split_by_department(codes: list[str]) -> list[list[str]]:
    """증빙 코드를 부서별로 묶습니다 (부서가 처음 나온 순서 유지). 빈 목록은 그대로 한 건."""
    if not codes:
        return [[]]
    groups: dict[str, list[str]] = {}
    for c in codes:
        dept = departments_for([c])[0][0]
        groups.setdefault(dept, []).append(c)
    return list(groups.values())


def extract_action_items(request_text: str, llm: StructuredLLM) -> ExtractionResult:
    text = request_text.strip()
    if not text:
        return ExtractionResult(items=[], model=llm.model, prompt_version=PROMPT_VERSION)

    try:
        raw = llm.parse(build_system_prompt(), text, LlmExtraction)
    except ExtractionError:
        raise
    except Exception as e:  # SDK 오류, 스키마 불일치 등
        raise ExtractionError(f"Action Item 추출 실패: {e}") from e

    corrections: list[str] = []
    items: list[ExtractedActionItem] = []
    for idx, it in enumerate(raw.items[:MAX_ITEMS], start=1):
        codes = list(dict.fromkeys(c for c in it.evidence_type_codes if c in CODE_HINTS))
        if len(codes) != len(it.evidence_type_codes):
            corrections.append(f"item{idx}: 목록에 없거나 중복된 증빙 유형 제거")
        scope = {}
        for f in SCOPE_FIELDS:
            given = getattr(it, f)
            kept = _scope_in_text(given, text)
            if given is not None and kept is None:
                corrections.append(f"item{idx}: 요청문에 없는 {f} 값 제거 ({given!r})")
            scope[f] = kept
        title = it.title.strip() or " · ".join(EVIDENCE_TYPES[c] for c in codes) or "제목 없음"
        groups = _split_by_department(codes)
        if len(groups) > 1:
            corrections.append(f"item{idx}: 부서가 달라 {len(groups)}건으로 분리 ({' / '.join(','.join(g) for g in groups)})")
        for group in groups:
            items.append(
                ExtractedActionItem(
                    title=title if len(groups) == 1 else f"{title} — {' · '.join(EVIDENCE_TYPES[c] for c in group)}",
                    description=it.description.strip() or text,
                    evidence_type_codes=group,
                    **scope,
                )
            )
    if len(raw.items) > MAX_ITEMS:
        corrections.append(f"항목이 {len(raw.items)}개라 앞의 {MAX_ITEMS}개만 남김")

    return ExtractionResult(items=items, model=llm.model, prompt_version=PROMPT_VERSION, corrections=corrections)
