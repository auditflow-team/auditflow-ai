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
    # 서로 다른 업무 13개 (description이 다름 — 같은 업무 중복 합치기와 섞이지 않게, STEP 11 승인 2026-11-13)
    many = [LlmActionItem(title=f"t{i}", description=f"SOP {i}번 가져와", evidence_type_codes=["SOP"],
                          product_code=None, lot_code=None, change_number=None) for i in range(MAX_ITEMS + 3)]
    res = extract_action_items("[요청] SOP 전부", FakeLLM(LlmExtraction(items=many)))
    assert len(res.items) == MAX_ITEMS
    assert [i.description for i in res.items] == [f"SOP {i}번 가져와" for i in range(MAX_ITEMS)]  # 앞의 10개, 순서 그대로
    assert any("앞의" in c for c in res.corrections)
    assert not any("합침" in c for c in res.corrections)


def test_blank_text_does_not_call_llm():
    llm = FakeLLM(LlmExtraction(items=[]))
    assert extract_action_items("   ", llm).items == []
    assert llm.calls == []


def test_llm_failure_becomes_extraction_error():
    with pytest.raises(ExtractionError):
        extract_action_items("[요청] Validation", FakeLLM(error=RuntimeError("timeout")))


# --- 범위 칸 형식 보정 (v2.1) ---------------------------------------------------


def _one(text, codes=("VALIDATION",), desc="d", **scope):
    item = LlmActionItem(title="t", description=desc, evidence_type_codes=list(codes),
                         **{"product_code": None, "lot_code": None, "change_number": None, **scope})
    return extract_action_items(text, FakeLLM(LlmExtraction(items=[item])))


def _scope(res, i=0):
    it = res.items[i]
    return (it.product_code, it.lot_code, it.change_number)


def test_document_and_material_numbers_are_removed_from_scope():
    """RM-17(원자재)·DEV-…(문서번호)는 범위 칸에 넣지 않음. 요청문의 P-01·L-2507은 그대로."""
    res = _one("P-01 L-2507 RM-17 변경 Validation Protocol 가져와", product_code="P-01", lot_code="L-2507", change_number="RM-17")
    assert _scope(res) == ("P-01", "L-2507", None)
    assert any("RM-17" in c and "제거" in c for c in res.corrections)
    res = _one("DEV-2507-03 후속 CAPA와 효과성 확인 기록 가져와", codes=("CAPA",), change_number="DEV-2507-03")
    assert _scope(res) == (None, None, None)


def test_value_in_wrong_field_moves_to_its_own_field():
    res = _one("CHG-2507 원자재 변경이 제품·공정·시험에 주는 영향을 평가한 문서 찾아줘", codes=("CHANGE_CONTROL",), product_code="CHG-2507")
    assert _scope(res) == (None, None, "CHG-2507")
    res = _one("L-2507 RM-17 Stability 시험 계획서 가져와", codes=("STABILITY",), product_code="L-2507", lot_code="RM-17")
    assert _scope(res) == (None, "L-2507", None)
    assert any("이동" in c for c in res.corrections)


def test_moved_value_does_not_overwrite_a_different_value():
    res = _one("CHG-2507 CHG-2508 비교 가져와", codes=("CHANGE_CONTROL",), product_code="CHG-2508", change_number="CHG-2507")
    assert _scope(res) == (None, None, "CHG-2507")
    assert any("CHG-2508" in c and "제거" in c for c in res.corrections)


def test_single_identifier_in_the_request_fills_an_empty_field():
    res = _one("CHG-2507 적용 전에 받은 작업자 교육 기록 가져와", codes=("TRAINING",))
    assert _scope(res) == (None, None, "CHG-2507")
    assert any("채움" in c for c in res.corrections)
    assert _scope(_one("L-2507 안정성 chamber 온·습도 로그 가져와", codes=("STABILITY",))) == (None, "L-2507", None)


def test_fill_needs_exactly_one_identifier_and_never_invents():
    assert _scope(_one("L-2507과 L-2508 안정성 결과 가져와", codes=("STABILITY",))) == (None, None, None)  # 여러 개 → 게이트가 막음
    assert _scope(_one("RM-17 새 공급업체 SUP-02 평가 기록 가져와", codes=("SOP",))) == (None, None, None)  # 범위 형식 없음
    assert _scope(_one("CHG-2507-APP 문서 가져와", codes=("CHANGE_CONTROL",))) == (None, None, None)  # 문서번호는 변경번호 아님


def test_unknown_lot_format_after_lot_word_is_kept_or_filled():
    assert _scope(_one("Lot B-2401 제조기록서 가져와", codes=("MBR",), lot_code="B-2401")) == (None, "B-2401", None)
    assert _scope(_one("Lot B-2401 제조기록서 가져와", codes=("MBR",))) == (None, "B-2401", None)


def test_multi_unit_fill_uses_only_that_items_sentence():
    """업무가 여럿이면 그 항목의 description(원문 문장)에서만 채움 — 다른 문장의 식별자를 가져오지 않음."""
    text = "CHG-2507 변경 승인 기록 보여줘. P-01 Lot L-2507 제조기록서도 가져와."
    out = LlmExtraction(items=[
        LlmActionItem(title="a", description="CHG-2507 변경 승인 기록 보여줘.", evidence_type_codes=["CHANGE_CONTROL"],
                      product_code=None, lot_code=None, change_number=None),
        LlmActionItem(title="b", description="P-01 Lot L-2507 제조기록서도 가져와.", evidence_type_codes=["MBR"],
                      product_code=None, lot_code=None, change_number=None),
    ])
    res = extract_action_items(text, FakeLLM(out))
    assert [_scope(res, 0), _scope(res, 1)] == [(None, None, "CHG-2507"), ("P-01", "L-2507", None)]


def test_prompt_asks_for_fact_questions_and_at_least_one_code():
    prompt = build_system_prompt()
    assert "질문" in prompt and "하나 이상" in prompt and "RM-" in prompt


# --- 같은 업무 중복 항목 합치기 (v2.1.1) ------------------------------------------


def _item(title, desc, codes, **scope):
    return LlmActionItem(title=title, description=desc, evidence_type_codes=list(codes),
                         **{"product_code": None, "lot_code": None, "change_number": None, **scope})


def test_same_sentence_same_type_same_scope_items_merge_into_one():
    """X4 유형: 한 문장을 같은 유형·같은 범위의 두 항목으로 나눠도 검색 입력이 같은 한 업무 → 1건."""
    case = next(c for c in CASES if c["id"] == "X4")
    desc = "CHG-2507 변경 승인 기록과 변경 전후 규격을 보여주세요."
    out = LlmExtraction(items=[_item("CHG-2507 변경 승인 기록", desc, ["CHANGE_CONTROL"], change_number="CHG-2507"),
                               _item("변경 전후 규격", desc, ["CHANGE_CONTROL"], change_number="CHG-2507")])
    res = extract_action_items(case["text"], FakeLLM(out))
    assert [(i.evidence_type_codes, i.change_number) for i in res.items] == [(["CHANGE_CONTROL"], "CHG-2507")]
    assert res.items[0].title == "CHG-2507 변경 승인 기록 · 변경 전후 규격"
    assert any("합침" in c for c in res.corrections)


@pytest.mark.parametrize("second", [
    _item("b", "d", ["STABILITY"], change_number="CHG-2507"),  # 유형이 다름 (X1: Validation / Stability는 따로)
    _item("b", "다른 문장", ["VALIDATION"], change_number="CHG-2507"),  # 문장이 다름
    _item("b", "d", ["VALIDATION"], change_number="CHG-2508"),  # 범위가 다름
])
def test_items_that_differ_in_sentence_type_or_scope_are_not_merged(second):
    first = _item("a", "d", ["VALIDATION"], change_number="CHG-2507")
    text = "CHG-2507·CHG-2508 Validation Report와 Stability 자료 보여줘. 다른 문장"
    res = extract_action_items(text, FakeLLM(LlmExtraction(items=[first, second])))
    assert len(res.items) == 2 and not any("합침" in c for c in res.corrections)


def test_merge_keeps_department_split_of_the_first_item():
    """부서가 다른 유형 묶음이 중복돼도 기존 부서 분리 결과(2건)는 그대로, 중복분만 빠짐."""
    desc = "CHG-2507 변경 승인 기록과 Validation Report를 함께 보여주세요."
    dup = _item("t", desc, ["CHANGE_CONTROL", "VALIDATION"], change_number="CHG-2507")
    res = extract_action_items(desc, FakeLLM(LlmExtraction(items=[dup, dup])))
    assert [i.evidence_type_codes for i in res.items] == [["CHANGE_CONTROL"], ["VALIDATION"]]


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


# --- v2.2: 조사 기록과 그 후속 CAPA는 한 건 · 프롬프트 유형 선택·재요청 규칙 ----------------------------------


def test_deviation_and_follow_up_capa_split_by_the_llm_become_one_item():
    """규칙 3 '조사 기록과 그 후속 CAPA': 같은 문장·같은 범위·같은 부서(QA)의 두 항목 → 1건, 증빙 유형 둘 다."""
    q = "L-2507 시험 결과 이상 조사(DEV-2510) 기록과 후속 CAPA 가져와"
    res = extract_action_items(q, FakeLLM(LlmExtraction(items=[_item("조사 기록", q, ["DEVIATION"], lot_code="L-2507"),
                                                               _item("후속 CAPA", q, ["CAPA"], lot_code="L-2507")])))
    assert len(res.items) == 1 and res.items[0].evidence_type_codes == ["DEVIATION", "CAPA"]
    assert res.items[0].lot_code == "L-2507" and any("한 건으로 합침" in c for c in res.corrections)


def test_other_same_department_pairs_with_the_same_sentence_are_not_merged():
    """성격이 다른 자료를 나란히 요청(같은 VALIDATION 부서라도) → 합치지 않음. 병합은 DEVIATION·CAPA 조합만."""
    q = "Validation Report와 Stability Test Report를 보여 주세요."
    res = extract_action_items(q, FakeLLM(LlmExtraction(items=[_item("VR", q, ["VALIDATION"]), _item("STB", q, ["STABILITY"])])))
    assert {d for i in res.items for d, _ in departments_for(i.evidence_type_codes)} == {"VALIDATION"}
    assert [i.evidence_type_codes for i in res.items] == [["VALIDATION"], ["STABILITY"]]


def test_deviation_and_capa_with_different_scope_are_not_merged():
    q = "L-2507 조사 기록과 L-2508 후속 CAPA 가져와"
    res = extract_action_items(q, FakeLLM(LlmExtraction(items=[_item("a", q, ["DEVIATION"], lot_code="L-2507"),
                                                               _item("b", q, ["CAPA"], lot_code="L-2508")])))
    assert len(res.items) == 2


def test_department_split_is_unchanged_for_mixed_departments():
    """부서가 다르면(예: CHANGE_CONTROL=QA, VALIDATION=VALIDATION) 지금처럼 나눔 — v2.2 병합 대상 아님."""
    q = "CHG-2507 변경 전후 비교 Validation 요약 가져와"
    res = extract_action_items(q, FakeLLM(LlmExtraction(items=[_item("요약", q, ["CHANGE_CONTROL", "VALIDATION"], change_number="CHG-2507")])))
    assert [i.evidence_type_codes for i in res.items] == [["CHANGE_CONTROL"], ["VALIDATION"]]


def test_prompt_v2_2_rules_for_type_selection_and_restated_requests():
    prompt = build_system_prompt()
    assert PROMPT_VERSION == "action-item-extraction/v2.2.5"
    assert "요청한 자료(또는 질문의 답이 적힌 자료) 자체의 유형만 고른다" in prompt
    assert "CHANGE_CONTROL은 변경관리 기록" in prompt and "COA는 원자재 Lot의 시험성적서 자체" in prompt
    assert "앞에서 요청한 그 자료로 확인할 사항" in prompt and "새 Action Item으로 만들지 않고" in prompt
    assert "판단하지 않는다" in prompt  # 적합성·승인 판단 금지 규칙 유지


def test_fact_questions_independent_procedures_and_verbatim_record_bundles():
    prompt = build_system_prompt()
    assert "사실 질문은 문서명이 없어도 생략하거나 빈 목록으로 돌려주지 않는다" in prompt
    assert "모두 SOP여도 각각 독립된 제출물이므로 나눈다" in prompt
    assert "공통 주어를 붙여 새 구절을 만들지 않는다" in prompt
