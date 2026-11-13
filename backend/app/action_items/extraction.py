"""감사 요청문 → Action Item 초안(DRAFT) 추출.

담당: 유수환 · ADR-007 3단계 · contracts §0-3, §3.1, §6.1

- LLM(Structured Outputs, 기본 GPT-5.4-mini — ADR-016)은 요청문을 **Action Item 후보로 나누는 일만** 합니다.
  규제 적합성·증빙 적격성·승인 판단은 하지 않습니다 (contracts §0-3).
- LLM 결과는 아래 Python 규칙으로 다시 검사한 뒤 돌려줍니다.
  · 범위 칸(제품·Lot·변경번호)은 **요청문에 그대로 적힌 값만** 남깁니다. 없는 값을 만들어 내면 버립니다.
  · 범위 칸 형식 보정 (v2.1, 형식 규칙 = app.action_items.identifiers, 검증 게이트와 같은 기준):
    문서·자재 번호(RM-·DEV-·VR- 등)는 범위 칸에서 빼고, 다른 칸 형식의 값(예: product_code의 CHG-2507)은 맞는 칸으로 옮기고,
    업무 문장에 그 칸 형식의 식별자가 **하나뿐**이면 빈 칸을 그 값으로 채웁니다. 여러 개면 채우지 않습니다(게이트가 막음).
  · 같은 문장(description)·같은 증빙 유형·같은 범위인 LLM 항목은 검색 입력이 같은 한 업무라 한 건으로 합칩니다 (v2.1.1).
    유형이 다르면 합치지 않습니다(부서 분리 규칙은 그대로).
  · v2.2: 프롬프트 규칙 3에 "같은 자료를 다시 요청하거나 그 자료로 확인할 사항을 덧붙인 문장은 같은 Action Item",
    규칙 5에 "요청한 자료 자체의 유형만, CHANGE_CONTROL은 변경관리 기록 자체·COA는 원자재 Lot 시험성적서 자체"를 더했습니다.
    후처리: 규칙 3의 "조사 기록과 그 후속 CAPA"(DEVIATION·CAPA)가 같은 문장·범위·부서의 두 항목으로 오면 한 건으로 합칩니다.
  · 증빙 유형은 마스터 데이터 목록(app.master_data.EVIDENCE_TYPES)에 있는 코드만 남깁니다.
  · Action Item 1개 = 부서 1개. 증빙 유형이 서로 다른 부서로 가면 DRAFT 단계에서 나눕니다
    (app.master_data.departments_for 기준, docs/proposal-assignment-front-room.md P2 — PROPOSED).
- 결과는 모두 DRAFT 후보입니다. 사용자가 확인해야 다음 단계로 갑니다 (contracts §0-4).
- 이 모듈은 DB·Audit Trail에 쓰지 않습니다. 저장과 `ACTION_ITEMS_EXTRACTED` 기록은 API 계층에서 합니다
  (기록 payload에 넣을 model·prompt_version을 결과에 담아 돌려줍니다).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Literal, Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from app.action_items.identifiers import family, field_tokens, token_in
from app.master_data import EVIDENCE_TYPES, departments_for

PROMPT_VERSION = "action-item-extraction/v2.2.5"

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
# 규칙 3의 "조사 기록과 그 후속 CAPA": 한 사안의 연속 기록이라 같은 문장·범위·부서면 한 Action Item (v2.2 후처리)
LINKED_RECORD_CODES = frozenset({"DEVIATION", "CAPA"})


# ---------------------------------------------------------------------------
# LLM 출력 스키마 (Structured Outputs) — 모든 필드 필수, null 허용은 명시
# ---------------------------------------------------------------------------


class LlmActionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(description="짧은 제목. 요청된 문서·자료 이름 또는 질문 요지")
    description: str = Field(description="요청 원문 중 이 항목에 해당하는 문장. 고치지 않고 그대로 옮김")
    evidence_type_codes: list[EvidenceTypeCode] = Field(description="필요한 증빙 유형 코드. 하나 이상")
    product_code: str | None = Field(description="요청문에 적힌 제품 코드. 없으면 null")
    lot_code: str | None = Field(description="요청문에 적힌 Lot 번호. 없으면 null")
    change_number: str | None = Field(description="요청문에 적힌 변경번호. 없으면 null")


class LlmExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[LlmActionItem] = Field(description="증빙 확인이 필요한 요청·질문마다 하나. 없으면 빈 목록")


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
Action Item 하나는 직원이 증빙 자료를 찾아 감사관에게 답해야 하는 업무 하나다.

규칙:
1. 감사관이 보여 달라고 요청한 문서·자료마다 Action Item을 하나 만든다. 요청문에 나온 순서를 지킨다.
2. 문서 이름이 없어도, 문서에 적힌 내용을 묻는 질문(날짜·승인 시점, 시험값·수치·규격, 일탈·이상이 있었는지, 조치 내용, 기준, 절차 등)은
   증빙 자료를 확인해야 답할 수 있으므로 Action Item을 하나 만든다. 답이 담겨 있을 자료의 증빙 유형을 고른다.
   날짜·수치·기준·절차의 단계나 선행 확인을 묻는 사실 질문은 문서명이 없어도 생략하거나 빈 목록으로 돌려주지 않는다.
3. 같은 자료를 가리키는 표현은 하나로 합친다. 한 대상에 대한 같은 성격의 기록 묶음도 하나로 합치고 증빙 유형을 모두 넣는다
   (같은 시험의 여러 결과, 같은 시료·자재의 관련 기록, 조사 기록과 그 후속 CAPA 등).
   성격이 다른 자료를 나란히 요청하거나, 대상·식별자가 다르거나, 자료 요청과 별개로 다른 사안을 물으면 나눈다.
   같은 자료를 다른 말로 다시 요청하거나, 앞에서 요청한 그 자료로 확인할 사항(누가·언제 승인했는지 등)을 덧붙인 문장은
   새 Action Item으로 만들지 않고 그 자료의 Action Item에 넣는다. description에는 그 문장들을 이어서 그대로 옮긴다.
   서로 다른 절차서 자체를 나란히 요청하면 증빙 유형이 모두 SOP여도 각각 독립된 제출물이므로 나눈다.
   서로 다른 문장이 독립된 자료를 요청하거나 직접 질문하면 대상·유형이 같아도 각각 남긴다. 앞 자료의 요건을 덧붙이는 평서문이나 동일 자료 재요청만 합친다.
4. 증빙을 확인할 필요가 없는 문장(일정, 인사, 질문에 대한 답변 등)만 있으면 items를 빈 목록으로 둔다.
5. 증빙 유형은 아래 코드 중에서만 고르고, Action Item마다 하나 이상 고른다.
   요청한 자료(또는 질문의 답이 적힌 자료) 자체의 유형만 고른다. 어떤 변경·공급업체·원자재에 관한 자료라는 이유로 다른 유형을 더하지 않는다.
   CHANGE_CONTROL은 변경관리 기록(변경 요청·영향평가·승인·규격 개정 비교·공급업체 변경 평가·종료 확인 등) 자체를 요청할 때만 고르고,
   변경번호는 change_number에 넣는다. COA는 원자재 Lot의 시험성적서 자체를 요청할 때만 고른다.
{codes}
6. product_code, lot_code, change_number는 요청문에 **그대로 적힌 값만** 쓴다. 적혀 있지 않으면 null이다. 추측하지 않는다.
   - product_code는 제품 코드(P-01 형식), lot_code는 Lot 번호(L-2507 형식 또는 'Lot' 바로 뒤에 적힌 번호), change_number는 변경번호(CHG-2507 형식)만 쓴다.
   - 원자재 코드(RM-…)와 문서·기록·장비·공급업체 번호(DEV-, CAPA-, VR-, EQ-, SUP- 등)는 범위 칸에 넣지 않는다.
   - 앞 문장의 대상을 "이 변경", "같은 Lot"처럼 가리키면 그 대상의 값을 쓴다.
   - 같은 문장에서 공통 대상으로 명시한 제품·Lot·변경번호는 나열된 각 업무에 적용한다. 서로 다른 대상이거나 공통인지 모호하면 상속하지 않는다.
7. description에는 요청문에서 이 Action Item에 해당하는 문장을 고치지 않고 그대로 옮긴다.
   한 문장 안에서 같은 대상의 같은 성격 기록 묶음을 요청하면 한 항목에 그 한 문장을 옮긴다. 구절을 옮길 때 원문에서 떨어진 공통 주어를 붙여 새 구절을 만들지 않는다.
8. 문서가 적합한지, 승인됐는지, 규정에 맞는지는 판단하지 않는다.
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


def _repair_scope(scope: dict[str, str | None], unit_text: str, text: str, tag: str, corrections: list[str]) -> dict[str, str | None]:
    """범위 칸 형식 보정 (identifiers 형식 규칙). 요청문에 없는 값은 만들지 않습니다.

    1) 문서·자재 번호 형식 → 범위 칸에서 제거  2) 다른 칸 형식 → 맞는 칸이 비었거나 같은 값이면 이동, 아니면 제거
    3) 빈 칸 → 업무 문장(unit_text)에 그 칸 형식의 식별자가 하나뿐이고 요청문에도 있으면 채움. 모르는 형식(family None)은 그대로 둠.
    """
    out: dict[str, str | None] = dict.fromkeys(SCOPE_FIELDS)
    moved: list[tuple[str, str, str]] = []
    for f in SCOPE_FIELDS:
        value = scope[f]
        if value is None:
            continue
        fam = family(value)
        if fam == "DOCUMENT":
            corrections.append(f"{tag}: {f} 값 {value}는 문서·자재 번호 형식이라 범위 칸에서 제거")
        elif fam is not None and fam != f:
            moved.append((fam, value, f))
        else:
            out[f] = value
    for target, value, src in moved:
        if out[target] in (None, value):
            out[target] = value
            corrections.append(f"{tag}: {src} 값 {value}를 {target}로 이동")
        else:
            corrections.append(f"{tag}: {src} 값 {value} 제거 ({target}에 이미 {out[target]})")
    for f in SCOPE_FIELDS:
        if out[f] is None:
            found = [t for t in field_tokens(f, unit_text) if token_in(t, text)]
            if len(found) == 1:
                out[f] = found[0]
                corrections.append(f"{tag}: 요청문의 {found[0]}를 {f}에 채움")
    return out


def _request_sentences(text: str) -> list[str]:
    from app.action_items.request_text import _sentences
    return [text[a:b] for a, b in _sentences(text)]


def _coverage_unresolved(text: str, raw: LlmExtraction) -> bool:
    # Narrow high-confidence signal: multiple document requests PLUS a direct
    # question in separate sentences. Declarative conditions/repeated copies
    # alone do not trigger another model call.
    sentences = _request_sentences(text)
    question = re.compile(r"[?？]|나요[.!]?$|습니까[.!]?$|까요[.!]?$")
    document = re.compile(r"보여|가져와|찾아|제출|보내")
    docs = [s for s in sentences if document.search(s) and not question.search(s)]
    facts = [s for s in sentences if question.search(s)]
    if len(docs) < 2 or not facts:
        return False
    requests = [s for s in sentences if s in docs or s in facts]
    for sentence in requests:
        candidates = [it for it in raw.items
                      if len(_norm(it.description)) >= 4
                      and _norm(it.description) in _norm(sentence)
                      and sum(_norm(it.description) in _norm(other) for other in requests) == 1]
        if not candidates:
            return True
    return False


def _inherit_explicit_scope(scope, unit_text, text, tag, corrections):
    from app.action_items.request_text import _exact, _sentences
    position = _exact(unit_text, text)
    if position is None:
        return scope
    references = {
        "product_code": r"(?:이|그|해당|같은)\s*제품",
        "lot_code": r"(?:이|그|해당|같은)\s*(?:Lot|로트|배치)",
        "change_number": r"(?:이|그|해당|같은)\s*(?:원자재\s*)?변경",
    }
    for field, pattern in references.items():
        if scope[field] is not None:
            continue
        if re.search(pattern, unit_text, re.I):
            candidates = set(field_tokens(field, text[:position[0]].rsplit("\n\n", 1)[-1]))
            if len(candidates) == 1:
                scope[field] = candidates.pop()
                corrections.append(f"{tag}: 명시적 지시어와 유일한 앞선 식별자로 {field} 복원")
            continue
        # A unique leading modifier plus an explicit collective request binds
        # coordinated objects in ONE sentence. Never borrow across sentences.
        spans = [(a,b) for a,b in _sentences(text) if a <= position[0] and position[1] <= b]
        if len(spans) != 1:
            continue
        start,end = spans[0];sentence = text[start:end]
        candidates = set(field_tokens(field, sentence))
        if len(candidates) != 1 or not re.search(r"함께|모두|각각", sentence):
            continue
        value = next(iter(candidates))
        head = re.sub(r"^\s*\[[^]\n]{1,20}\]\s*", "", sentence)
        if not re.match(r"(?:제품\s*|Lot\s*|로트\s*|변경(?:번호)?\s*)?" + re.escape(value) + r"(?=\s|$)", head, re.I):
            continue
        gap = text[start:position[0]]
        if not re.search(r"과|와|및|그리고|[,，]", gap) or re.search(r"무관|별개|별도|다른", sentence):
            continue
        scope[field] = value
        corrections.append(f"{tag}: 같은 문장의 유일한 선행 식별자와 명시적 공동 요청으로 {field} 복원")
    return scope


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
        coverage_retried = _coverage_unresolved(text, raw)
        if coverage_retried:
            retry_prompt = build_system_prompt() + "\n원문 문장별 독립 자료 요청과 직접 질문의 누락/과병합을 다시 확인한다. 각 업무의 description은 해당 원문 문장만 그대로 옮긴다. 동일 자료의 반복과 평서형 보완 조건은 기존 규칙대로 합친다."
            raw = llm.parse(retry_prompt, text, LlmExtraction)
            if _coverage_unresolved(text, raw):
                raise ExtractionError("독립 요청 문장 대응을 검증하지 못함: 수동 확인 필요")
    except ExtractionError:
        raise
    except Exception as e:  # SDK 오류, 스키마 불일치 등
        raise ExtractionError(f"Action Item 추출 실패: {e}") from e

    corrections: list[str] = ["독립 요청 문장 대응 검증 실패로 1회 재추출"] if coverage_retried else []
    items: list[ExtractedActionItem] = []
    # 업무가 하나(모든 항목의 description이 같음)면 업무 문장 = 요청문 전체, 여럿이면 그 항목의 description
    single_unit = len({_norm(x.description) for x in raw.items[:MAX_ITEMS]}) <= 1
    seen: dict[tuple, tuple[int, list[int]]] = {}
    same_unit: dict[tuple, tuple[int, set[str], int]] = {}  # (문장, 범위) → (LLM 항목 번호, 부서, items 위치) — 한 부서 항목만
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
        scope_text = text if single_unit else it.description
        if single_unit and len(_norm(it.description)) >= 4:
            from app.action_items.request_text import _exact, _sentences
            position = _exact(it.description, text)
            if position and any(b <= position[0] or a >= position[1] for a,b in _sentences(text)):
                scope_text = it.description
        scope = _repair_scope(scope, scope_text, text, f"item{idx}", corrections)
        scope = _inherit_explicit_scope(scope, it.description, text, f"item{idx}", corrections)
        title = it.title.strip() or " · ".join(EVIDENCE_TYPES[c] for c in codes) or "제목 없음"
        # 같은 문장·같은 증빙 유형·같은 범위인 항목은 같은 업무 (검색 입력이 완전히 같음) → 앞 항목에 합침 (v2.1.1)
        key = (_norm(it.description), tuple(sorted(codes)), tuple(scope[f] for f in SCOPE_FIELDS))
        if key in seen:
            first, emitted = seen[key]
            for i in emitted:
                items[i] = replace(items[i], title=f"{items[i].title} · {title}")
            corrections.append(f"item{idx}: item{first}과 같은 문장·증빙 유형·범위라 한 건으로 합침")
            continue
        # 규칙 3의 "조사 기록과 그 후속 CAPA"(LINKED_RECORD_CODES) — 같은 문장·같은 범위·같은 한 부서인 두 항목으로 나뉘어 오면
        # 한 건으로 합치고 증빙 유형을 모두 넣음 (v2.2). 그 밖의 유형 조합(성격이 다른 자료를 나란히 요청)은 합치지 않음.
        # 부서가 다르면 합치지 않음(부서 분리 규칙 그대로).
        depts = {d for d, _ in departments_for(codes)} if codes else set()
        unit_key = (_norm(it.description), tuple(scope[f] for f in SCOPE_FIELDS))
        prev = same_unit.get(unit_key)
        if (len(depts) == 1 and prev is not None and prev[1] == depts
                and set(codes) | set(items[prev[2]].evidence_type_codes) <= LINKED_RECORD_CODES):
            first, i = prev[0], prev[2]
            added = [c for c in codes if c not in items[i].evidence_type_codes]
            items[i] = replace(items[i], evidence_type_codes=[*items[i].evidence_type_codes, *added],
                               title=f"{items[i].title} · {title}")
            corrections.append(f"item{idx}: item{first}과 같은 문장·범위·부서라 한 건으로 합침"
                               + (f" (증빙 유형 {','.join(added)} 추가)" if added else ""))
            continue
        groups = _split_by_department(codes)
        seen[key] = (idx, list(range(len(items), len(items) + len(groups))))
        if len(depts) == 1 and unit_key not in same_unit:
            same_unit[unit_key] = (idx, depts, len(items))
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
