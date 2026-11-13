"""STEP 9 (PROPOSED): v2 추출 결과 → request_text (Python 규칙, LLM 호출 없음). DB 불필요."""

from dataclasses import dataclass

import pytest

from app.action_items.request_text import MAX_LENGTH, build_request_texts


@dataclass(frozen=True)
class Item:  # v2 ExtractedActionItem과 같은 칸
    title: str
    description: str
    evidence_type_codes: tuple = ()
    product_code: str | None = None
    lot_code: str | None = None
    change_number: str | None = None


def texts(raw, *items):
    return [r.text for r in build_request_texts(raw, list(items))]


def test_single_item_uses_the_original_verbatim():
    raw = "  CHG-2507 변경 승인 기록 보여줘.  "
    assert texts(raw, Item("승인", "변경 승인 기록을 제출해 주세요", change_number="CHG-2507")) == ["CHG-2507 변경 승인 기록 보여줘."]


def test_one_task_with_several_documents_stays_one_text():
    raw = "장기 안정성 시험 4주차 pH·함량·수분 값 알려줘"
    assert texts(raw, Item("결과", raw)) == [raw]


def test_department_split_parts_share_the_original():
    raw = "CHG-2507 변경 승인 기록과 Validation Report를 함께 보여주세요."
    out = build_request_texts(raw, [Item("a — 변경관리", raw, change_number="CHG-2507"), Item("a — Validation", raw, change_number="CHG-2507")])
    assert [r.text for r in out] == [raw, raw] and {r.reason for r in out} == {"ORIGINAL_SINGLE"}


def test_two_tasks_get_their_sentence_and_only_their_own_v2_scope():
    raw = "CHG-2507 변경 승인 기록 보여줘. 그리고 관련 Deviation도 있었어?"
    out = texts(raw, Item("승인", "CHG-2507 변경 승인 기록", change_number="CHG-2507"),
                Item("Deviation", "관련 Deviation도 있었어?", change_number="CHG-2507"))
    assert out == ["CHG-2507 변경 승인 기록 보여줘.", "CHG-2507 관련 Deviation도 있었어?"]


def test_identifier_not_in_v2_scope_is_not_added():
    raw = "CHG-2507 변경 승인 기록 보여줘. 관련 Deviation도 있었어?"
    out = texts(raw, Item("승인", "CHG-2507 변경 승인 기록", change_number="CHG-2507"), Item("Deviation", "관련 Deviation도 있었어?"))
    assert out[1] == "관련 Deviation도 있었어?"  # 범위 칸이 비어 있으면 식별자를 만들지 않음


def test_decimal_point_is_not_a_sentence_end():
    raw = "RM-17 규격 v1.4와 v2.0을 비교한 자료 가져와. 새 공급업체 SUP-02 평가 기록도 가져와."
    out = texts(raw, Item("비교", "RM-17 규격 v1.4와 v2.0을 비교한 자료"), Item("공급업체", "새 공급업체 SUP-02 평가 기록"))
    assert out == ["RM-17 규격 v1.4와 v2.0을 비교한 자료 가져와.", "새 공급업체 SUP-02 평가 기록도 가져와."]


def test_paraphrased_description_uses_the_closest_sentence_only_when_clear():
    raw = "P-01 Lot L-2507 제조기록서 가져와. EQ-VAL-041 교정 성적서도 필요합니다."
    out = texts(raw, Item("MBR", "P-01 Lot L-2507 제조기록서를 가져와", product_code="P-01", lot_code="L-2507"),
                Item("교정", "EQ-VAL-041 장비 교정 성적서"))
    assert out[0] == "P-01 Lot L-2507 제조기록서 가져와."


def test_identifier_referred_to_by_a_demonstrative_is_kept_from_the_original():
    """'그 건의 …'처럼 지시어로 가리킨 대상: description의 식별자가 원문에 있으면 앞에 붙임 (범위 칸이 아닌 문서번호도)."""
    raw = "DEV-2507-03 Deviation 보고서 가져와. 그 건의 조사·원인분석 기록도 가져와."
    out = texts(raw, Item("보고서", "DEV-2507-03 Deviation 보고서 가져와."), Item("조사", "DEV-2507-03 건의 조사·원인분석 기록"))
    assert out == ["DEV-2507-03 Deviation 보고서 가져와.", "DEV-2507-03 그 건의 조사·원인분석 기록도 가져와."]
    # 원문에 없는 식별자는 description에 있어도 붙이지 않음
    out = texts(raw, Item("보고서", "DEV-2507-03 Deviation 보고서 가져와."), Item("조사", "DEV-9999 그 건의 조사·원인분석 기록도 가져와."))
    assert out[1] == "그 건의 조사·원인분석 기록도 가져와."


def test_consecutive_requests_with_a_shared_prefix_are_not_mixed():
    """각 업무가 자기 문장을 찾았으면, description끼리 식별자·단어가 겹쳐도 '섞인 문장'으로 보지 않음."""
    raw = "L-2507 RM-17 Stability 시험 계획서 가져와. L-2507 RM-17 Stability 원자료와 시점별 결과표도 가져와."
    out = texts(raw, Item("계획서", "L-2507 RM-17 Stability 시험 계획서 가져와.", lot_code="L-2507"),
                Item("원자료", "L-2507 RM-17 Stability 원자료와 시점별 결과표도 가져와.", lot_code="L-2507"))
    assert out == ["L-2507 RM-17 Stability 시험 계획서 가져와.", "L-2507 RM-17 Stability 원자료와 시점별 결과표도 가져와."]


@pytest.mark.parametrize("descs", [("Validation Report", "Stability 자료"), ("전혀 다른 문장 A", "전혀 다른 문장 B")])
def test_ambiguous_mapping_returns_none_not_a_guess(descs):
    raw = "CHG-2507 Validation Report와 Stability 자료를 보여주세요."
    out = build_request_texts(raw, [Item("a", descs[0]), Item("b", descs[1])])
    assert [r.text for r in out] == [None, None] and {r.reason for r in out} <= {"SHARED_SENTENCE", "UNRESOLVED"}


def test_inputs_are_not_changed_and_lengths_match():
    items = [Item("a", "A 가져와", ("SOP",), "P-01"), Item("b", "B 가져와", ("MBR",))]
    before = list(items)
    out = build_request_texts("A 가져와. B 가져와.", items)
    assert items == before and len(out) == len(items)


def test_too_long_is_none_and_limit_matches_the_api():
    from app.api.action_items import REQUEST_TEXT_MAX_LENGTH

    assert MAX_LENGTH == REQUEST_TEXT_MAX_LENGTH
    assert texts("가" * (MAX_LENGTH + 1), Item("a", "가")) == [None]
    assert build_request_texts("", [Item("a", "x")])[0].reason == "EMPTY" and build_request_texts("x", []) == []
