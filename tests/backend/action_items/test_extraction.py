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
    """케이스 기대값을 그대로 돌려주는 'LLM이 정답을 낸 경우'.

    한 문장을 독립 요구사항 여러 건으로 나누는 케이스(X3)는 v3 프롬프트 규칙 7대로 각 항목의 원문 부분을 description에 둡니다
    (``llm_descriptions``). 없으면 모두 "d" — 같은 문장으로 봅니다.
    """
    descs = case.get("llm_descriptions") or ["d"] * len(case["expected"])
    return LlmExtraction(
        items=[LlmActionItem(title="t", description=d, **e) for d, e in zip(descs, case["expected"])]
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


# --- v3 (ADR-017): 프롬프트 고정 · Q1 문서번호 유형 우선 · Q1b 상위 사건 번호 · Q2 조사+CAPA ----------------------

import hashlib  # noqa: E402
import re  # noqa: E402

from app.action_items.extraction import EXTRACTION_HINTS, doc_code, target_doc_codes  # noqa: E402

PROMPT_V3_SHA256 = "fe26d81936b4ebe63551c3eaa92e229646cfbc95cb2046ad458f5e0d1e04236f"  # 진단 V3 후보 2와 같은 문구


def test_prompt_is_the_evaluated_v3_candidate_2():
    """운영 프롬프트 = 110문항 진단에서 고른 V3 후보 2 (문구가 바뀌면 진단 결과를 그대로 쓸 수 없음)."""
    assert PROMPT_VERSION == "action-item-extraction/v3"
    assert hashlib.sha256(build_system_prompt().encode("utf-8")).hexdigest() == PROMPT_V3_SHA256
    assert set(EXTRACTION_HINTS) == set(CODE_HINTS)


def test_prompt_has_no_gold_document_ids():
    assert not re.search(r"DOC-\d", build_system_prompt())


def test_doc_code_maps_document_numbers_only():
    assert [doc_code(t) for t in ("DEV-2507-03", "CAPA-01", "VR-2507", "EQ-VAL-041", "CHG-2507-APP", "RM-17-COA-01")] == [
        "DEVIATION", "CAPA", "VALIDATION", "CALIBRATION", "CHANGE_CONTROL", "COA"]
    assert [doc_code(t) for t in ("CHG-2507", "L-2507", "P-01", "RM-17", "SUP-02")] == [None] * 5


def test_parent_incident_number_is_not_a_requested_document():
    """번호 바로 뒤가 '후속·관련·건의…'이면 상위 사건 식별자 — 요청 대상 문서 유형으로 쓰지 않음."""
    assert target_doc_codes("DEV-2507-03 후속 CAPA와 효과성 확인 기록 가져와") == []
    assert target_doc_codes("DEV-2510 관련 교육 기록 가져와") == []
    assert target_doc_codes("L-2507 시험 결과 이상 조사(DEV-2510) 기록과 후속 CAPA 가져와") == ["DEVIATION"]
    assert target_doc_codes("CHG-2507 Validation에 쓴 시험 장비 EQ-VAL-041 교정 성적서 가져와") == ["CALIBRATION"]


def test_q1_removes_other_department_codes_when_a_requested_document_number_is_present():
    """G014 유형: 교정 성적서(EQ-…, Validation 부서)를 요청했는데 변경관리(QA)가 덧붙으면 부서 분리 대신 교정만 남김.
    같은 부서 코드(예: CALIBRATION+VALIDATION)는 Q1이 건드리지 않음 (부서 분리가 생기지 않으므로)."""
    text = "CHG-2507 Validation에 쓴 시험 장비 EQ-VAL-041 교정 성적서 가져와"
    res = _one(text, codes=("CALIBRATION", "CHANGE_CONTROL"), desc=text)  # Q1은 항목의 제목·description을 봄
    assert [i.evidence_type_codes for i in res.items] == [["CALIBRATION"]]
    assert any("문서번호 유형" in c for c in res.corrections)
    same_dept = _one(text, codes=("CALIBRATION", "VALIDATION"), desc=text)
    assert [i.evidence_type_codes for i in same_dept.items] == [["CALIBRATION", "VALIDATION"]]


def test_q1_never_adds_a_type_and_ignores_parent_numbers():
    """상위 사건 번호(DEV-… 관련)는 Q1에 쓰지 않음 → 요청한 교육 기록 유형을 지우지 않고 기존 부서 분리 그대로."""
    text = "DEV-2510 관련 교육 기록 가져와"
    res = _one(text, codes=("TRAINING",), desc=text)
    assert [i.evidence_type_codes for i in res.items] == [["TRAINING"]]  # DEVIATION을 더하지 않음
    res = _one(text, codes=("TRAINING", "DEVIATION"), desc=text)
    assert sorted(c for i in res.items for c in i.evidence_type_codes) == ["DEVIATION", "TRAINING"]
    assert not any("문서번호 유형" in c for c in res.corrections)


def test_q1b_parent_incident_number_does_not_add_deviation():
    """G023: 'DEV-… 후속 CAPA와 효과성 확인 기록' — 일탈·조사 자료 요청이 없으면 DEVIATION을 빼고 CAPA만 (사용자 결정 2026-11-14)."""
    res = _one("DEV-2507-03 후속 CAPA와 효과성 확인 기록 가져와", codes=("DEVIATION", "CAPA"))
    assert [i.evidence_type_codes for i in res.items] == [["CAPA"]]
    assert any("Q1b" in c for c in res.corrections)


@pytest.mark.parametrize("text", [
    "L-2507 시험 결과 이상 조사(DEV-2510) 기록과 후속 CAPA 가져와",  # G025
    "Stability 시점 누락 평가(DEV-2515)와 재발 방지 CAPA 가져와",  # G041
    "공정 중 편차 조사(DEV-2514)와 후속 CAPA 가져와",  # G042
    "[요청] DEV-2507-03 조사 기록과 CAPA 효과성 확인 근거를 주세요.",  # X3·S4 (1건으로 나와도 유형은 그대로)
])
def test_q1b_keeps_deviation_when_the_investigation_itself_is_requested(text):
    res = _one(text, codes=("DEVIATION", "CAPA"))
    assert [i.evidence_type_codes for i in res.items] == [["DEVIATION", "CAPA"]]
    assert not any("Q1b" in c for c in res.corrections)


def test_q2_merges_investigation_and_follow_up_capa_from_the_same_sentence():
    text = "공정 중 편차 조사(DEV-2514)와 후속 CAPA 가져와"
    out = LlmExtraction(items=[_item("편차 조사", text, ["DEVIATION"]), _item("후속 CAPA", text, ["CAPA"])])
    res = extract_action_items(text, FakeLLM(out))
    assert [i.evidence_type_codes for i in res.items] == [["DEVIATION", "CAPA"]]
    assert any("(Q2)" in c for c in res.corrections)


def test_q2_keeps_a_separate_capa_effectiveness_request_apart():
    """X3: 조사 기록과 CAPA 효과성 확인 근거는 독립 요구사항 — 같은 문장이어도 합치지 않음."""
    text = "[요청] DEV-2507-03 조사 기록과 CAPA 효과성 확인 근거를 주세요."
    out = LlmExtraction(items=[_item("DEV-2507-03 조사 기록", text, ["DEVIATION"]), _item("CAPA 효과성 확인 근거", text, ["CAPA"])])
    res = extract_action_items(text, FakeLLM(out))
    assert [i.evidence_type_codes for i in res.items] == [["DEVIATION"], ["CAPA"]]
    assert not any("(Q2)" in c for c in res.corrections)


@pytest.mark.parametrize("case_id, llm_items, expected", [
    # 같은 유형 문서 묶음 = 1건 (X4·S2: 한 변경 건의 승인 기록과 규격)
    ("X4", [("승인 기록", ["CHANGE_CONTROL"]), ("변경 전후 규격", ["CHANGE_CONTROL"])], [["CHANGE_CONTROL"]]),
    # 단일 요구사항 (X2)
    ("X2", [("Stability 원자료·결과표", ["STABILITY"])], [["STABILITY"]]),
])
def test_same_sentence_same_type_bundle_stays_one_item(case_id, llm_items, expected):
    case = next(c for c in CASES if c["id"] == case_id)
    scope = {k: case["expected"][0][k] for k in ("product_code", "lot_code", "change_number")}
    out = LlmExtraction(items=[_item(t, case["text"], codes, **scope) for t, codes in llm_items])
    res = extract_action_items(case["text"], FakeLLM(out))
    assert [i.evidence_type_codes for i in res.items] == expected


def test_different_named_documents_in_one_sentence_stay_separate():
    """G082 유형: 서로 다른 절차서 두 개(같은 유형) — LLM이 서로 다른 원문 부분으로 나누면 2건 그대로."""
    text = "세척 SOP와 라인 클리어런스 SOP 가져와"
    out = LlmExtraction(items=[_item("세척 SOP", "세척 SOP", ["SOP"]), _item("라인 클리어런스 SOP", "라인 클리어런스 SOP 가져와", ["SOP"])])
    res = extract_action_items(text, FakeLLM(out))
    assert [i.evidence_type_codes for i in res.items] == [["SOP"], ["SOP"]]


def test_scope_values_from_the_request_are_preserved():
    """G029·G030: 원문의 Lot·변경번호는 범위 칸에 그대로 남음 (유형은 SOP)."""
    text29 = "2025년 8월에 생산한 P-01 L-2507 제조 설비의 세척·라인 클리어런스 SOP 가져와"
    assert _scope(_one(text29, codes=("SOP",))) == ("P-01", "L-2507", None)
    text30 = "2025년 7월 CHG-2507 진행 당시 유효했던 원자재 변경관리 SOP 가져와"
    assert _scope(_one(text30, codes=("SOP",))) == (None, None, "CHG-2507")


def test_department_split_siblings_share_source_item():
    desc = "CHG-2507 변경 승인 기록과 Validation Report를 함께 보여주세요."
    out = LlmExtraction(items=[_item("승인·VR", desc, ["CHANGE_CONTROL", "VALIDATION"], change_number="CHG-2507"),
                               _item("Deviation", "관련 Deviation도 있었나요?", ["DEVIATION"])])
    res = extract_action_items(desc + " 관련 Deviation도 있었나요?", FakeLLM(out))
    assert [(i.evidence_type_codes, i.source_item) for i in res.items] == [
        (["CHANGE_CONTROL"], 1), (["VALIDATION"], 1), (["DEVIATION"], 2)]


# --- Q1b 경계 사례 (PR 전 점검 2026-11-14) — G023·G025·G041·G042·S4 동작은 위 테스트가 그대로 고정 -------------------


@pytest.mark.parametrize("text", [
    "DEV-2507-03 후속 CAPA 가져와",  # 상위 사건 번호 + 후속 조치만
    "(DEV-2510) 후속 CAPA 가져와",  # 괄호 안 번호 뒤 '후속'
    "DEV-2507-03 관련 CAPA 효과성 평가 기록 가져와",  # '효과성 평가'의 '평가'는 조사 요청이 아님
    "DEV-2507-03 CAPA 효과성을 확인한 기록 가져와",  # 조사 붙은 효과성 확인
    "DEV-2507-03 CAPA 효과 평가 결과",
    "DEV-2507-03 CAPA 이행 결과 가져와",
])
def test_q1b_removes_deviation_when_only_follow_up_capa_is_requested(text):
    res = _one(text, codes=("DEVIATION", "CAPA"), desc=text)
    assert [i.evidence_type_codes for i in res.items] == [["CAPA"]]


@pytest.mark.parametrize("text", [
    "DEV-2507-03 일탈 보고서와 후속 CAPA 가져와",
    "DEV-2507-03 원인 분석과 CAPA 가져와",
    "DEV-2507-03 deviation report and CAPA",
    "DEV-2507-03 조사 결과와 재발 방지 조치 가져와",
])
def test_q1b_keeps_deviation_for_explicit_investigation_requests(text):
    res = _one(text, codes=("DEVIATION", "CAPA"), desc=text)
    assert [i.evidence_type_codes for i in res.items] == [["DEVIATION", "CAPA"]]


@pytest.mark.parametrize("text", [
    "DEV-2507-03 후속 CAPA 보고서 가져와",  # '보고서'가 CAPA 보고서를 가리켜도 조사 대상어로 봄
    "3개월 이상 지난 CAPA 효과성 확인 기록 가져와",  # 수량 '이상'
    "공정 편차(DEV-2514) 후속 CAPA 가져와",  # 사건 설명어 '편차'
])
def test_q1b_is_conservative_when_an_investigation_word_appears(text):
    """알려진 한계 (보수적 유지): 대상어가 사건 설명·수량으로 쓰여도 DEVIATION을 남김 = V3와 같은 결과(회귀 아님).
    Q1b는 지우기만 하므로 틀려도 '덜 지우는' 쪽입니다. 규칙을 고치면 이 테스트를 의도적으로 바꿔야 합니다."""
    res = _one(text, codes=("DEVIATION", "CAPA"), desc=text)
    assert [i.evidence_type_codes for i in res.items] == [["DEVIATION", "CAPA"]]


@pytest.mark.parametrize("codes", [("DEVIATION",), ("CAPA",), ("DEVIATION", "VALIDATION")])
def test_q1b_never_adds_or_touches_items_without_both_codes(codes):
    text = "DEV-2507-03 후속 CAPA 가져와"
    res = _one(text, codes=codes, desc=text)
    assert sorted(c for i in res.items for c in i.evidence_type_codes) == sorted(codes)
    assert not any("Q1b" in c for c in res.corrections)


def test_q1b_uses_each_items_own_sentence_when_the_request_has_several():
    """업무가 여럿이면 그 항목의 원문 부분만 봄 — 다른 항목 문장의 '조사'가 이 항목의 DEVIATION을 지켜 주지 않음."""
    text = "DEV-2510 조사 기록 보여줘. DEV-2507-03 후속 CAPA도 가져와."
    out = LlmExtraction(items=[_item("조사 기록", "DEV-2510 조사 기록 보여줘.", ["DEVIATION"]),
                               _item("후속 CAPA", "DEV-2507-03 후속 CAPA도 가져와.", ["DEVIATION", "CAPA"])])
    res = extract_action_items(text, FakeLLM(out))
    assert [i.evidence_type_codes for i in res.items] == [["DEVIATION"], ["CAPA"]]
