"""마스터 데이터 — 증빙 유형 코드, 문서 → 증빙 코드 대응, 부서 매핑표 (담당: 유수환).

- 내용·형식 확정 (2026-11-05, 유수환·신예림 합의). 문서별 코드는 DB documents.evidence_type_code에
  저장되며, 시드(scripts/seed_documents.py)가 evidence_code_for()로 채웁니다. 다른 모듈은 DB 칸을 읽습니다.
- 근거 데이터: backend/dummy_data/ xlsx 문서목록 109건의 문서유형·담당부서 분포.
- Required Evidence Matrix: required_codes_for() → RequiredEvidence + MATRIX_VERSION
  (형식 합의 2026-11-05, 반환 형식 변경 2026-11-11, 신예림).
- 부서 매핑은 LLM이 아니라 이 표로 결정합니다 (contracts §0-4, ADR-004).
"""

from __future__ import annotations

from dataclasses import dataclass

# 증빙 유형 코드 → 화면 표시 이름 (12개)
EVIDENCE_TYPES: dict[str, str] = {
    "SOP": "SOP",
    "CHANGE_CONTROL": "변경관리",
    "VALIDATION": "Validation",
    "STABILITY": "Stability",
    "DEVIATION": "Deviation",
    "CAPA": "CAPA",
    "MBR": "MBR",
    "QI": "QI",
    "COA": "CoA",
    "TRAINING": "교육 기록",
    "CALIBRATION": "교정 기록",
    "OTHER": "기타",
}

# 부서 코드 → 화면 표시 이름
DEPARTMENTS: dict[str, str] = {
    "QA": "QA",
    "VALIDATION": "Validation",
    "PRODUCTION": "생산",
}

# ── 문서 → 증빙 코드 ──────────────────────────────────────────────
# 1) xlsx 문서유형으로 결정
DOCUMENT_TYPE_TO_CODE: dict[str, str] = {
    "SOP": "SOP",
    "변경관리": "CHANGE_CONTROL",
    "Validation": "VALIDATION",
    "Stability": "STABILITY",
    "Deviation": "DEVIATION",
    "CAPA": "CAPA",
    "MBR": "MBR",
    "QI": "QI",
}

# 2) 문서유형이 "기타"일 때만 문서번호로 결정 (위에서부터 처음 맞는 규칙)
#    (판정 방식, 문서번호 조각, 코드)
OTHER_TYPE_NUMBER_RULES: tuple[tuple[str, str, str], ...] = (
    ("contains", "-COA-", "COA"),           # RM-17-COA-2507
    ("prefix", "TRN-", "TRAINING"),         # TRN-CHG-2507
    ("prefix", "EQ-", "CALIBRATION"),       # EQ-VAL-041
    ("prefix", "SAMPLE-", "STABILITY"),     # SAMPLE-2507 (Stability 시료 인수인계)
)
OTHER_DOCUMENT_TYPE = "기타"
FALLBACK_EVIDENCE_CODE = "OTHER"


def evidence_code_for(document_type: str | None, document_number: str | None) -> str:
    """문서 1건 → 증빙 코드 1개. 어느 규칙에도 맞지 않으면 OTHER."""
    doc_type = (document_type or "").strip()
    if doc_type in DOCUMENT_TYPE_TO_CODE:
        return DOCUMENT_TYPE_TO_CODE[doc_type]
    if doc_type == OTHER_DOCUMENT_TYPE:
        number = (document_number or "").strip().upper()
        for how, part, code in OTHER_TYPE_NUMBER_RULES:
            if (how == "prefix" and number.startswith(part)) or (how == "contains" and part in number):
                return code
    return FALLBACK_EVIDENCE_CODE


# ── 증빙 코드 → 담당 부서 ─────────────────────────────────────────
DEPARTMENT_RULES: dict[str, str] = {
    "SOP": "QA",
    "CHANGE_CONTROL": "QA",
    "VALIDATION": "VALIDATION",
    "STABILITY": "VALIDATION",
    "DEVIATION": "QA",
    "CAPA": "QA",
    "MBR": "PRODUCTION",
    "QI": "QA",
    "COA": "PRODUCTION",
    "TRAINING": "PRODUCTION",
    "CALIBRATION": "VALIDATION",
    "OTHER": "QA",
}
FALLBACK_DEPARTMENT = "QA"
FALLBACK_RULE_ID = "DEPT-FALLBACK-QA"


def department_rule_id(evidence_code: str) -> str:
    """department_assignments.rule_id에 남길 규칙 ID."""
    return f"DEPT-{evidence_code}" if evidence_code in DEPARTMENT_RULES else FALLBACK_RULE_ID


def departments_for(evidence_codes: list[str]) -> list[tuple[str, str]]:
    """증빙 코드 목록 → [(부서 코드, 규칙 ID)]. 부서는 중복 없이, 처음 나온 규칙 ID를 씁니다.

    매핑에 없는 코드나 빈 목록이면 QA로 보냅니다 (fallback).
    """
    result: dict[str, str] = {}
    for code in evidence_codes:
        dept = DEPARTMENT_RULES.get(code, FALLBACK_DEPARTMENT)
        result.setdefault(dept, department_rule_id(code))
    if not result:
        result[FALLBACK_DEPARTMENT] = FALLBACK_RULE_ID
    return list(result.items())


# ── Required Evidence Matrix ─────────────────────────────────────
# 요청 증빙 코드 → 함께 제출돼야 할 증빙 코드 (요청 코드 자신 포함). 형식은 신예림과 합의 (2026-11-05).
# v1: 각 코드는 자기 자신만 필수. 다른 코드를 함께 묶는 규칙(예: DEVIATION → CAPA)은 정상 제출을
#     BLOCKING하는 오탐이 생겨 넣지 않음 — 필요하면 MATRIX_VERSION을 올려 추가.
# OTHER는 표에 넣지 않음: OTHER 문서는 필수를 채운 것으로 보지 않으므로(REQ-01), 넣으면 항상 누락이 됨.
#     → OTHER 요청은 None(사람 확인)으로 감.
MATRIX_VERSION = "2026-11-05.v1"

REQUIRED_EVIDENCE: dict[str, tuple[str, ...]] = {
    code: (code,) for code in EVIDENCE_TYPES if code != FALLBACK_EVIDENCE_CODE
}


@dataclass(frozen=True)
class RequiredEvidence:
    """required_codes_for 결과 (2026-11-11 유수환·신예림 합의).

    codes:        정상 검사할 필수 증빙 코드 (정렬, 중복 없음) → 제출 문서에 없으면 REQ-01 BLOCKING
    undetermined: 필수를 판단할 수 없는 요청 코드 (OTHER, 혹시 들어온 목록 밖 코드. 정렬) → REQ-02 WARNING
    """

    codes: tuple[str, ...]
    undetermined: tuple[str, ...] = ()


def required_codes_for(evidence_type_codes: list[str] | tuple[str, ...]) -> RequiredEvidence | None:
    """Action Item의 요청 코드 → 필수 증빙 기준.

    - 요청 코드가 없으면 None → REQ-02 POTENTIAL_GAP (사람 확인)
    - 표에 있는 코드는 섞인 코드와 상관없이 codes로 정상 검사합니다. 예: [CAPA, OTHER] → codes=(CAPA,),
      undetermined=(OTHER,) → CAPA가 없으면 BLOCKING, OTHER 부분만 경고.
      (예전에는 OTHER가 섞이면 전체가 None이 되어 CAPA 누락 검사를 건너뛰었음)
    - 표에 없는 코드는 입력 단계에서 422로 막히지만, 들어오더라도 undetermined로 보내 통과로 보지 않습니다.
    - codes와 undetermined가 모두 비면 정말 필수가 없다는 뜻 → REQ-01 통과 (v1 표에는 이런 코드가 없음)
    """
    codes = list(evidence_type_codes)
    if not codes:
        return None
    known = [c for c in codes if c in REQUIRED_EVIDENCE]
    return RequiredEvidence(
        codes=tuple(sorted({r for c in known for r in REQUIRED_EVIDENCE[c]})),
        undetermined=tuple(sorted({str(c) for c in codes if c not in REQUIRED_EVIDENCE})),
    )
