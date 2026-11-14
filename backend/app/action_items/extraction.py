"""감사 요청문 → Action Item 초안(DRAFT) 추출.

담당: 유수환 · ADR-007 3단계 · contracts §0-3, §3.1, §6.1 · v3 통합: 최윤지 (ADR-017, 검토 필요)

- LLM(Structured Outputs, 기본 GPT-5.4-mini — ADR-016)은 요청문을 **Action Item 후보로 나누는 일만** 합니다.
  규제 적합성·증빙 적격성·승인 판단은 하지 않습니다 (contracts §0-3).
- 프롬프트 v3 (``PROMPT_VERSION``, ADR-017): v2.1.1 대비 증빙 유형 설명 확장(문서목록의 기록 종류), 유형 선택 규칙(답이 담긴 자료
  자체의 유형만, 주제 단어로 더하지 않음), 조사 기록+후속 CAPA·같은 시험 결과 묶음은 한 건, 서로 다른 이름의 자료는 나눔,
  QI·절차 질문도 대상, 나눈 항목의 description은 그 부분. 출력 스키마(``LlmExtraction``)는 그대로입니다.
  정답 문서 ID는 프롬프트·규칙에 넣지 않습니다.
- LLM 결과는 아래 Python 규칙으로 다시 검사한 뒤 돌려줍니다.
  · 범위 칸(제품·Lot·변경번호)은 **요청문에 그대로 적힌 값만** 남깁니다. 없는 값을 만들어 내면 버립니다.
  · 범위 칸 형식 보정 (v2.1, 형식 규칙 = app.action_items.identifiers, 검증 게이트와 같은 기준):
    문서·자재 번호(RM-·DEV-·VR- 등)는 범위 칸에서 빼고, 다른 칸 형식의 값(예: product_code의 CHG-2507)은 맞는 칸으로 옮기고,
    업무 문장에 그 칸 형식의 식별자가 **하나뿐**이면 빈 칸을 그 값으로 채웁니다. 여러 개면 채우지 않습니다(게이트가 막음).
  · 같은 문장(description)·같은 증빙 유형·같은 범위인 LLM 항목은 검색 입력이 같은 한 업무라 한 건으로 합칩니다 (v2.1.1).
  · Q1 문서번호 유형 우선 (v3): 항목 문장에 **요청 대상인** 문서·기록 번호가 있고 그 유형이 코드에 있으면, 다른 부서로 가는 추가 코드를
    뺍니다(덧붙은 유형 때문에 생기는 부서 분리 방지). 번호 바로 뒤에 '후속·관련·건의·에 대한'처럼 상위 사건을 가리키는 말이 오면
    그 번호는 요청 대상이 아니라 상위 사건 식별자로 보고 Q1에 쓰지 않습니다. Q1은 코드를 빼기만 하고 더하지 않습니다.
  · Q1b 상위 사건 번호 (v3): DEVIATION과 CAPA가 함께 있는데 업무 문장에 일탈·조사 자료를 가리키는 말(조사·일탈·편차·원인·이상·보고서·평가,
    '효과성 평가·확인'은 제외)이 없으면 DEVIATION을 뺍니다 (예: "DEV-… 후속 CAPA와 효과성 확인 기록" → CAPA만).
    DEV 번호가 적혀 있다는 이유만으로 DEVIATION 유형이 붙는 것을 막기 위함입니다.
  · Q2 조사+CAPA 쌍 병합 (v3): 같은 문장·같은 범위의 DEVIATION 항목과 CAPA 항목은 한 건으로 합칩니다(조사 기록과 후속 CAPA).
    단 CAPA 쪽이 효과성 평가·확인을 따로 요청했으면(독립된 완료 조건) 합치지 않습니다.
  · 증빙 유형은 마스터 데이터 목록(app.master_data.EVIDENCE_TYPES)에 있는 코드만 남깁니다.
  · Action Item 1개 = 부서 1개. 증빙 유형이 서로 다른 부서로 가면 DRAFT 단계에서 나눕니다
    (app.master_data.departments_for 기준, docs/proposal-assignment-front-room.md P2 — PROPOSED). 부서 매핑은 바꾸지 않았습니다.
- 결과는 모두 DRAFT 후보입니다. 사용자가 확인해야 다음 단계로 갑니다 (contracts §0-4).
- 이 모듈은 DB·Audit Trail에 쓰지 않습니다. 저장과 `ACTION_ITEMS_EXTRACTED` 기록은 API 계층에서 합니다
  (기록 payload에 넣을 model·prompt_version을 결과에 담아 돌려줍니다).
- 진단 근거(합성 데이터 110문항 in-sample, 독립 검증 아님): ADR-017 배경. 진단 코드는 이 저장소에 병합하지 않았습니다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal, Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from app.action_items.identifiers import family, field_tokens, id_tokens, token_in
from app.master_data import EVIDENCE_TYPES, departments_for

PROMPT_VERSION = "action-item-extraction/v3"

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
# 추출 프롬프트 v3의 유형 설명 (문서목록의 기록 종류를 넣어 확장). CODE_HINTS(v2 설명)는 request_text 분리 프롬프트
# (app.action_items.request_text_v3)와 실험 코드가 그대로 쓰므로 바꾸지 않습니다.
EXTRACTION_HINTS: dict[str, str] = {
    "SOP": "표준작업절차서(절차서). 절차서에 실린 예시값·기준·확인 항목·절차 순서를 묻는 질문도 SOP",
    "CHANGE_CONTROL": "변경관리 기록 — 변경 요청서·승인 기록, 변경관리 문서 안의 영향평가(변경 건의 Validation·Stability·Deviation 영향 검토), "
                      "규격 개정 비교, 공급업체 평가·적격성 기록, 실행·전환 계획, 교육 이행 확인, 첨부자료 목록, 종료 확인서",
    "VALIDATION": "밸리데이션 계획서(Protocol)·보고서(Report)와 부속 기록 — 원자료 첨부, 재현성·공정 적격성·시험법 영향·분석법 검증, "
                  "변경 전후 비교 요약, 샘플링 계획, 장비 적합성 확인, 결과 검토, Validation 편차 평가, 변경 효과 확인, 대체 원료 시험, 승인 요약",
    "STABILITY": "안정성 시험 계획·결과·원자료와 시료 관리 — 시료 인수인계·보관, 시험 장비(chamber) 로그, 시점별 결과, 시험법 적합성, "
                 "안정성 편차·온도 이탈 평가, 결과 승인, 추세 검토",
    "DEVIATION": "일탈 보고서와 조사 기록 — 조사·원인분석, 이상·오류·편차 조사, 유사 사건 영향 평가, 종결 검토",
    "CAPA": "시정·예방조치(재발 방지 조치)와 그 효과성 기준·효과성 확인 기록",
    "MBR": "제조기록서(배치 기록) — 칭량·불출, 혼합 등 공정 기록, 포장·라벨 정산",
    "QI": "품질 개선(QI) 과제·계획 — 개선 단계·파일럿, 측정 항목",
    "COA": "원자재 공급자 시험성적서(CoA)",
    "TRAINING": "교육훈련 기록 (교육 실시일·대상 역할)",
    "CALIBRATION": "장비 교정 성적서·교정 일자·교정 유효기간",
}
MAX_ITEMS = 10
SCOPE_FIELDS = ("product_code", "lot_code", "change_number")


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
    # 내부용 (DB·API 응답에 없음): 같은 LLM 항목에서 부서 분리로 나온 형제 Action Item이면 같은 번호.
    # request_text v3가 형제를 GPT 분리 대상에서 빼는 데 씁니다. 직접 만든 항목은 None.
    source_item: int | None = None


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
    """추출 프롬프트 v3 (진단 후보 2와 같은 문구 — sha256 fe26d819…, 테스트로 고정)."""
    codes = "\n".join(f"- {code}: {EVIDENCE_TYPES[code]} — {hint}" for code, hint in EXTRACTION_HINTS.items())
    return f"""너는 의료기기 감사 현장에서 Scribe가 기록한 감사관 요청문을 Action Item으로 나누는 도우미다.
Action Item 하나는 직원이 증빙 자료를 찾아 감사관에게 답해야 하는 업무 하나다.

규칙:
1. 감사관이 보여 달라고 요청한 문서·자료마다 Action Item을 하나 만든다. 요청문에 나온 순서를 지킨다.
2. 문서 이름이 없어도, 문서에 적힌 내용을 묻는 질문(날짜·승인 시점, 시험값·수치·규격, 일탈·이상이 있었는지, 조치 내용, 기준, 절차 등)은
   증빙 자료를 확인해야 답할 수 있으므로 Action Item을 하나 만든다. 품질 개선 과제·개선 계획·파일럿처럼 업무 개선 활동을 묻는 질문은
   그 계획 자료(QI)로, 문서 관리·확인 방법처럼 회사 절차를 묻는 질문은 절차서(SOP)로 답하므로 Action Item을 만든다.
3. 같은 자료를 가리키는 표현은 하나로 합친다. 한 대상에 대한 같은 성격의 기록 묶음도 하나로 합치고 증빙 유형을 모두 넣는다:
   - 한 대상(같은 번호·같은 사건)의 조사 기록과 그 후속 CAPA(재발 방지 조치)를 함께 요청하면 Action Item 하나로 만들고 DEVIATION과 CAPA를 모두 넣는다.
   - 같은 시험의 여러 결과(예: 장기·가속 결과), 같은 시료·자재의 관련 기록(예: 인수인계·보관 기록)은 하나로 만든다.
   서로 다른 이름의 자료 두 개(예: 서로 다른 보고서 두 개, 서로 다른 절차서 두 개, 서로 다른 개선 과제 두 개)를 나란히 요청하거나,
   대상·식별자가 다르거나, 자료 요청과 별개로 다른 사안을 물으면 나눈다.
4. 증빙을 확인할 필요가 없는 문장(일정, 인사, 질문에 대한 답변 등)만 있으면 items를 빈 목록으로 둔다.
5. 증빙 유형은 아래 코드 중에서만 고르고, Action Item마다 하나 이상 고른다.
   - 답이 담긴 자료 자체의 유형을 고른다. 요청·질문에 나온 주제나 대상 단어(교육, 안정성, Validation, 변경, 공급업체 등)만 보고 유형을 더하지 않는다.
     예: '○○ 관련 조사 기록'은 조사 기록(DEVIATION), '○○ 재발 방지 조치의 효과성'은 CAPA, 변경 건에 딸린 '○○ 영향평가'는 변경관리(CHANGE_CONTROL),
     '○○ 보고서'·'○○ 요약'처럼 밸리데이션 보고서인 자료는 VALIDATION.
   - 요청문에 문서·기록 번호(DEV-, CAPA-, VR-, VP-, STB-, SOP-, MBR-, QI-, TRN-, EQ-)가 있으면 그 번호의 유형을 고른다.
   - 자료 하나를 요청하면 유형은 하나만 고른다. 규칙 3의 기록 묶음처럼 서로 다른 유형의 자료가 실제로 함께 필요할 때만 여러 유형을 넣는다.
{codes}
6. product_code, lot_code, change_number는 요청문에 **그대로 적힌 값만** 쓴다. 적혀 있지 않으면 null이다. 추측하지 않는다.
   - product_code는 제품 코드(P-01 형식), lot_code는 Lot 번호(L-2507 형식 또는 'Lot' 바로 뒤에 적힌 번호), change_number는 변경번호(CHG-2507 형식)만 쓴다.
   - 원자재 코드(RM-…)와 문서·기록·장비·공급업체 번호(DEV-, CAPA-, VR-, EQ-, SUP- 등)는 범위 칸에 넣지 않는다.
   - 앞 문장의 대상을 "이 변경", "같은 Lot"처럼 가리키면 그 대상의 값을 쓴다.
7. description에는 요청문에서 이 Action Item에 해당하는 부분을 고치지 않고 그대로 옮긴다.
   - 한 문장에서 서로 다른 자료를 나눠 Action Item을 여러 개 만들면, 각 description에는 그 자료를 가리키는 원문 부분만 옮긴다(앞의 공통 대상 포함 가능).
   - 하나로 합친 Action Item, 또는 문장 하나가 그대로 한 업무이면 그 문장 전체를 옮긴다.
8. 문서가 적합한지, 승인됐는지, 규정에 맞는지는 판단하지 않는다.
"""


# ---------------------------------------------------------------------------
# 후처리 v3 (Q1 · Q1b · Q2) — 정답 문서 ID를 쓰지 않는 일반 규칙
# ---------------------------------------------------------------------------

# 문서목록 번호 체계 → 증빙 코드 (Q1). 범위 식별자(P-·L-·CHG-숫자)와 RM-·SUP-(대상의 속성)는 해당 없음.
DOC_PREFIX_CODE = (("DEV-", "DEVIATION"), ("CAPA-", "CAPA"), ("VR-", "VALIDATION"), ("VP-", "VALIDATION"), ("STB-", "STABILITY"),
                   ("SAMPLE-", "STABILITY"), ("SOP-", "SOP"), ("MBR-", "MBR"), ("QI-", "QI"), ("TRN-", "TRAINING"),
                   ("EQ-", "CALIBRATION"))  # fmt: skip
_CHG_DOC = re.compile(r"^CHG-\d+-[A-Z]+")
# 번호 바로 뒤(괄호·조사 허용)에 오면 그 번호를 상위 사건 식별자로 보는 말 — "DEV-2507-03 후속 CAPA", "DEV-2510 관련 교육 기록"
_PARENT_AFTER = re.compile(r"^\s*\)?\s*(?:의|에서|와|과)?\s*(?:후속|관련|건의|건에|에\s*대한|대한|에\s*따른|에서\s*나온|이후)")
# Q1b: 일탈·조사 자료 자체를 가리키는 말 (효과성 평가·확인 표현은 먼저 지움)
_DEVIATION_TARGET = re.compile(r"조사|일탈|deviation|편차|원인|이상|보고서|평가", re.IGNORECASE)
_EFFECTIVENESS_PHRASE = re.compile(r"효과\s*성?\s*(?:을|를|의)?\s*(?:어떻게\s*)?(?:평가|확인)?")
# Q2 예외: CAPA 쪽이 효과성 평가·확인을 따로 요청 (진단 V3.1 Q2 보완과 같은 식)
_EFFECTIVENESS = re.compile(r"효과(성| 확인| 평가)")


def doc_code(token: str) -> str | None:
    """문서·기록 번호 → 증빙 코드. 범위 식별자나 모르는 형식이면 None."""
    t = token.upper()
    if "-COA-" in t:
        return "COA"
    if _CHG_DOC.match(t):
        return "CHANGE_CONTROL"
    for prefix, code in DOC_PREFIX_CODE:
        if t.startswith(prefix):
            return code
    return None


def _is_parent_reference(token: str, text: str) -> bool:
    """번호가 문장에서 상위 사건(대상 문서가 아님)을 가리키면 True — 바로 뒤에 '후속·관련·건의…'가 오는 경우."""
    pat = re.compile(r"(?<![A-Za-z0-9-])" + re.escape(token) + r"(?![A-Za-z0-9-])", re.IGNORECASE)
    hits = list(pat.finditer(text))
    return bool(hits) and all(_PARENT_AFTER.match(text[m.end():]) for m in hits)


def target_doc_codes(unit_text: str) -> list[str]:
    """요청 대상인 문서·기록 번호의 유형 (상위 사건 번호는 뺌)."""
    out = []
    for t in id_tokens(unit_text):
        code = doc_code(t)
        if code and not _is_parent_reference(t, unit_text):
            out.append(code)
    return out


def _doc_type_priority(codes: list[str], unit_text: str, tag: str, corrections: list[str]) -> list[str]:
    """Q1: 요청 대상 번호의 유형이 코드에 있으면, 그 유형과 다른 부서로 가는 코드를 제거 (코드를 더하지는 않음)."""
    if len({d for d, _ in departments_for(codes)}) < 2:
        return codes
    doc_codes = [c for c in target_doc_codes(unit_text) if c in codes]
    if not doc_codes:
        return codes
    keep_depts = {departments_for([c])[0][0] for c in doc_codes}
    kept = [c for c in codes if departments_for([c])[0][0] in keep_depts]
    if kept != codes:
        corrections.append(f"{tag}: 문서번호 유형 {sorted(set(doc_codes))} 우선 — 다른 부서 코드 {sorted(set(codes) - set(kept))} 제거")
    return kept


def _parent_incident_only(codes: list[str], unit_text: str, tag: str, corrections: list[str]) -> list[str]:
    """Q1b: DEVIATION+CAPA인데 일탈·조사 자료를 가리키는 말이 없으면 DEVIATION 제거 (DEV 번호 = 상위 사건 식별자)."""
    if not {"DEVIATION", "CAPA"} <= set(codes):
        return codes
    rest = _EFFECTIVENESS_PHRASE.sub(" ", unit_text)
    for t in id_tokens(rest):  # 번호 자체(DEV-…)는 대상어가 아님
        rest = rest.replace(t, " ").replace(t.lower(), " ")
    if _DEVIATION_TARGET.search(rest):
        return codes
    corrections.append(f"{tag}: 일탈·조사 자료 요청이 없어 DEVIATION 제거 — 문서번호는 상위 사건 식별자로 봄 (Q1b)")
    return [c for c in codes if c != "DEVIATION"]


def _effectiveness_request(a: dict, b: dict) -> bool:
    """Q2 예외: CAPA 쪽 항목이 효과성 평가·확인을 따로 요청했으면 True (조사 결과와 독립된 완료 조건)."""
    capa = a if "CAPA" in a["codes"] and "DEVIATION" not in a["codes"] else b
    return bool(_EFFECTIVENESS.search(f"{capa['title']} {capa['description']}"))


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
    # 업무가 하나(모든 항목의 description이 같음)면 업무 문장 = 요청문 전체, 여럿이면 그 항목의 description
    single_unit = len({_norm(x.description) for x in raw.items[:MAX_ITEMS]}) <= 1
    units: list[dict] = []  # 부서 분리 전 업무
    seen: dict[tuple, int] = {}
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
        unit_text = text if single_unit else it.description
        scope = _repair_scope(scope, unit_text, text, f"item{idx}", corrections)
        codes = _doc_type_priority(codes, f"{it.title} {it.description}", f"item{idx}", corrections)
        title = it.title.strip() or " · ".join(EVIDENCE_TYPES[c] for c in codes) or "제목 없음"
        # 같은 문장·같은 증빙 유형·같은 범위인 항목은 같은 업무 (검색 입력이 완전히 같음) → 앞 항목에 합침 (v2.1.1)
        key = (_norm(it.description), tuple(sorted(codes)), tuple(scope[f] for f in SCOPE_FIELDS))
        if key in seen:
            u = units[seen[key]]
            u["title"] = f"{u['title']} · {title}"
            corrections.append(f"item{idx}: item{u['idx']}과 같은 문장·증빙 유형·범위라 한 건으로 합침")
            continue
        seen[key] = len(units)
        units.append({"idx": idx, "title": title, "description": it.description.strip() or text, "codes": codes, "scope": scope,
                      "unit_text": unit_text})  # fmt: skip

    # Q2: 같은 문장·같은 범위의 DEVIATION 항목 + CAPA 항목 → 한 건 (조사 기록과 후속 CAPA). 효과성 평가를 따로 요청했으면 나눠 둠
    merged: list[dict] = []
    for u in units:
        partner = next((m for m in merged if _norm(m["description"]) == _norm(u["description"]) and m["scope"] == u["scope"]
                        and set(m["codes"]) | set(u["codes"]) == {"DEVIATION", "CAPA"} and set(m["codes"]) != set(u["codes"])
                        and not _effectiveness_request(m, u)), None)  # fmt: skip
        if partner is None:
            merged.append(dict(u))
            continue
        partner["codes"] = [c for c in ("DEVIATION", "CAPA") if c in set(partner["codes"]) | set(u["codes"])]
        partner["title"] = f"{partner['title']} · {u['title']}"
        corrections.append(f"item{u['idx']}: item{partner['idx']}과 같은 문장의 조사 기록·후속 CAPA라 한 건으로 합침 (Q2)")

    items: list[ExtractedActionItem] = []
    for u in merged:
        u["codes"] = _parent_incident_only(u["codes"], u["unit_text"], f"item{u['idx']}", corrections)  # Q1b
        groups = _split_by_department(u["codes"])
        if len(groups) > 1:
            corrections.append(f"item{u['idx']}: 부서가 달라 {len(groups)}건으로 분리 ({' / '.join(','.join(g) for g in groups)})")
        for group in groups:
            items.append(
                ExtractedActionItem(
                    title=u["title"] if len(groups) == 1 else f"{u['title']} — {' · '.join(EVIDENCE_TYPES[c] for c in group)}",
                    description=u["description"],
                    evidence_type_codes=group,
                    **u["scope"],
                    source_item=u["idx"],
                )
            )
    if len(raw.items) > MAX_ITEMS:
        corrections.append(f"항목이 {len(raw.items)}개라 앞의 {MAX_ITEMS}개만 남김")

    return ExtractionResult(items=items, model=llm.model, prompt_version=PROMPT_VERSION, corrections=corrections)
