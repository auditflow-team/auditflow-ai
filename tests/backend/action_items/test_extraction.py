"""Action Item 추출 — 규칙 검사·스키마 테스트 (실제 LLM 호출 없음, docs/ci-design.md).

LLM 품질(요청문을 제대로 나누는지)은 backend/scripts/evaluate_extraction.py로 따로 잽니다.
"""

import json
import typing
from pathlib import Path

import pytest

from app.action_items.extraction import (
    CODE_HINTS,
    MAX_ITEMS,
    PROMPT_VERSION,
    ExtractionError,
    LlmActionItem,
    EvidenceTypeCode,
    LlmExtraction,
    build_system_prompt,
    extract_action_items,
)
from app.master_data import EVIDENCE_TYPES, FALLBACK_EVIDENCE_CODE, departments_for

CASES = json.loads((Path(__file__).parent / "extraction_cases.json").read_text(encoding="utf-8"))["cases"]


class FakeLLM:
    """정해 둔 LlmExtraction을 돌려주는 가짜 LLM."""

    model = "fake-llm"

    def __init__(self, result=None, error: Exception | None = None):
        self.result, self.error, self.calls = result, error, []

    def parse(self, system, user, schema):
        self.calls.append((system, user, schema))
        if self.error:
            raise self.error
        return self.result


def ideal_output(case) -> LlmExtraction:
    """케이스 기대값을 그대로 돌려주는 'LLM이 정답을 낸 경우'."""
    return LlmExtraction(
        items=[LlmActionItem(title="t", description="d", **e) for e in case["expected"]]
    )


# --- 마스터 데이터·스키마 -------------------------------------------------------


def test_enum_matches_master_data():
    """LLM 선택지 = 마스터 데이터 12개 - OTHER."""
    allowed = set(EVIDENCE_TYPES) - {FALLBACK_EVIDENCE_CODE}
    assert set(typing.get_args(EvidenceTypeCode)) == allowed == set(CODE_HINTS)


def test_schema_is_strict_for_structured_outputs():
    """OpenAI strict 모드 조건: 모든 필드 필수, 추가 필드 금지."""
    schema = LlmExtraction.model_json_schema()
    item = schema["$defs"]["LlmActionItem"]
    assert set(item["required"]) == set(item["properties"])
    assert item["additionalProperties"] is False
    assert schema["additionalProperties"] is False


def test_prompt_lists_every_code_and_scope_rule():
    prompt = build_system_prompt()
    for code in CODE_HINTS:
        assert code in prompt
    assert "- OTHER:" not in prompt
    assert "그대로 적힌 값만" in prompt
    assert "판단하지 않는다" in prompt


# --- 시나리오 케이스: LLM이 정답을 냈을 때 그대로 통과하는지 ------------------------


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_case_passes_through_rules(case):
    res = extract_action_items(case["text"], FakeLLM(ideal_output(case)))
    got = [
        {"evidence_type_codes": i.evidence_type_codes, "product_code": i.product_code, "lot_code": i.lot_code, "change_number": i.change_number}
        for i in res.items
    ]
    assert got == case["expected"]
    assert res.corrections == []
    assert res.prompt_version == PROMPT_VERSION and res.model == "fake-llm"


# --- 규칙 검사 ---------------------------------------------------------------


def test_scope_not_in_text_is_removed():
    """X3에는 제품·Lot·변경번호가 없음 → LLM이 P-01/L-2507/CHG-2507을 지어내도 버림."""
    case = next(c for c in CASES if c["id"] == "X3")
    hallucinated = LlmExtraction(items=[LlmActionItem(
        title="DEV-2507-03 조사·CAPA", description="d", evidence_type_codes=["DEVIATION", "CAPA"],
        product_code="P-01", lot_code="L-2507", change_number="CHG-2507",
    )])
    res = extract_action_items(case["text"], FakeLLM(hallucinated))
    item = res.items[0]
    assert (item.product_code, item.lot_code, item.change_number) == (None, None, None)
    assert len(res.corrections) == 3


def test_scope_is_normalized_to_upper():
    out = LlmExtraction(items=[LlmActionItem(
        title="t", description="d", evidence_type_codes=["STABILITY"], product_code="p-01", lot_code="l-2507", change_number=None,
    )])
    res = extract_action_items("[요청] p-01 lot l-2507 stability 결과", FakeLLM(out))
    assert (res.items[0].product_code, res.items[0].lot_code) == ("P-01", "L-2507")


def test_unknown_and_duplicate_codes_are_dropped():
    # 스키마 검증을 건너뛴 응답(예: SDK가 느슨하게 돌려준 경우)도 규칙에서 다시 거름
    bad_item = LlmActionItem.model_construct(
        title="t", description="d", evidence_type_codes=["VALIDATION", "VALIDATION", "QA_APPROVAL"],
        product_code=None, lot_code=None, change_number=None,
    )
    res = extract_action_items("[요청] Validation 보고서", FakeLLM(LlmExtraction.model_construct(items=[bad_item])))
    assert res.items[0].evidence_type_codes == ["VALIDATION"]
    assert res.corrections


def test_empty_title_falls_back_to_evidence_labels():
    out = LlmExtraction(items=[LlmActionItem(
        title="  ", description="d", evidence_type_codes=["DEVIATION", "CAPA"], product_code=None, lot_code=None, change_number=None,
    )])
    assert extract_action_items("[요청] 일탈과 CAPA", FakeLLM(out)).items[0].title == "Deviation · CAPA"


def test_item_count_is_capped():
    one = LlmActionItem(title="t", description="d", evidence_type_codes=["SOP"], product_code=None, lot_code=None, change_number=None)
    res = extract_action_items("[요청] SOP 전부", FakeLLM(LlmExtraction(items=[one] * (MAX_ITEMS + 3))))
    assert len(res.items) == MAX_ITEMS
    assert any("앞의" in c for c in res.corrections)


def test_blank_text_does_not_call_llm():
    llm = FakeLLM(LlmExtraction(items=[]))
    assert extract_action_items("   ", llm).items == []
    assert llm.calls == []


def test_llm_failure_becomes_extraction_error():
    with pytest.raises(ExtractionError):
        extract_action_items("[요청] Validation", FakeLLM(error=RuntimeError("timeout")))


# --- Action Item 1개 = 부서 1개 (제안 P2) -----------------------------------------


def test_mixed_departments_are_split_in_order():
    """X6: 변경관리(QA) + Validation(Validation 부서)을 한 건으로 내도 2건으로 나눔."""
    case = next(c for c in CASES if c["id"] == "X6")
    combined = LlmExtraction(items=[LlmActionItem(
        title="변경 승인·Validation", description="d", evidence_type_codes=["CHANGE_CONTROL", "VALIDATION"],
        product_code=None, lot_code=None, change_number="CHG-2507",
    )])
    res = extract_action_items(case["text"], FakeLLM(combined))
    assert [i.evidence_type_codes for i in res.items] == [["CHANGE_CONTROL"], ["VALIDATION"]]
    assert all(i.change_number == "CHG-2507" for i in res.items)
    assert any("분리" in c for c in res.corrections)


def test_same_department_codes_stay_together():
    out = LlmExtraction(items=[LlmActionItem(
        title="t", description="d", evidence_type_codes=["DEVIATION", "CAPA"], product_code=None, lot_code=None, change_number=None,
    )])
    res = extract_action_items("[요청] 일탈과 CAPA", FakeLLM(out))
    assert len(res.items) == 1 and res.items[0].evidence_type_codes == ["DEVIATION", "CAPA"]


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_every_expected_item_has_one_department(case):
    for e in case["expected"]:
        assert len(departments_for(e["evidence_type_codes"])) == 1
