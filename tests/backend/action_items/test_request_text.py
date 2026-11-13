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


# --- v2.2: 한 문장 복합 요청의 업무별 원문 구절 (CLAUSE_SPAN) --------------------------------


def test_clause_span_for_one_sentence_two_tasks_keeps_each_scope():
    """R09 유형: 'A와 B를 보여 주세요' — 업무별 원문 구절 + 같은 문장의 요청 표현. 다른 업무의 식별자는 섞이지 않음."""
    raw = "[요청] P-02 Lot L-2602 포장 규격 변경 기록과 P-01 Lot L-2508 Stability Test Report를 보여 주세요."
    out = build_request_texts(raw, [Item("a", "P-02 Lot L-2602 포장 규격 변경 기록", product_code="P-02", lot_code="L-2602"),
                                    Item("b", "P-01 Lot L-2508 Stability Test Report", product_code="P-01", lot_code="L-2508")])
    assert [r.text for r in out] == ["P-02 Lot L-2602 포장 규격 변경 기록 보여 주세요.", "P-01 Lot L-2508 Stability Test Report 보여 주세요."]
    assert {r.reason for r in out} == {"CLAUSE_SPAN"}
    for r in out:  # 기록한 원문 위치를 이으면 결과 문장과 같음 (원문에 없는 글자 없음)
        assert " ".join(raw[a:b] for a, b in r.spans) == r.text


def test_clause_span_adds_only_the_units_own_scope_from_the_original():
    """공통 앞부분의 변경번호는 각 업무 범위 값으로만 붙음 (원문에 있는 값)."""
    raw = "CHG-2507 건으로 Validation Report와 Stability 자료를 보여주세요."
    out = texts(raw, Item("a", "Validation Report", change_number="CHG-2507"), Item("b", "Stability 자료", change_number="CHG-2507"))
    assert out == ["CHG-2507 Validation Report 보여주세요.", "CHG-2507 Stability 자료 보여주세요."]


def test_clause_with_its_own_request_cue_is_used_verbatim():
    raw = "[요청] RM-17 Lot L-2507 CoA를 제출해 주시고, RM-17 공급업체 평가 기록도 보여 주세요."
    out = texts(raw, Item("a", "RM-17 Lot L-2507 CoA를 제출해 주시고", lot_code="L-2507"), Item("b", "RM-17 공급업체 평가 기록도 보여 주세요."))
    assert out == ["RM-17 Lot L-2507 CoA를 제출해 주시고", "RM-17 공급업체 평가 기록도 보여 주세요."]


@pytest.mark.parametrize("items", [
    # 구절 속 Lot이 그 업무의 범위 값과 다름 (다른 업무 식별자 혼입)
    (Item("a", "P-02 Lot L-2602 포장 규격 변경 기록", product_code="P-02", lot_code="L-2508"),
     Item("b", "P-01 Lot L-2508 Stability Test Report", product_code="P-01", lot_code="L-2508")),
    # 범위 값이 요청 원문에 없음
    (Item("a", "P-02 Lot L-2602 포장 규격 변경 기록", product_code="P-02", lot_code="L-2602", change_number="CHG-9999"),
     Item("b", "P-01 Lot L-2508 Stability Test Report", product_code="P-01", lot_code="L-2508")),
    # 두 업무의 구절이 겹침
    (Item("a", "P-02 Lot L-2602 포장 규격 변경 기록과 P-01", product_code="P-02", lot_code="L-2602"),
     Item("b", "P-01 Lot L-2508 Stability Test Report", product_code="P-01", lot_code="L-2508")),
    # 한 업무의 description이 원문에 그대로 없음
    (Item("a", "포장 규격 변경 관련 기록 전부", product_code="P-02", lot_code="L-2602"),
     Item("b", "P-01 Lot L-2508 Stability Test Report", product_code="P-01", lot_code="L-2508")),
])
def test_clause_span_stays_none_when_not_verifiable(items):
    raw = "[요청] P-02 Lot L-2602 포장 규격 변경 기록과 P-01 Lot L-2508 Stability Test Report를 보여 주세요."
    out = build_request_texts(raw, list(items))
    assert [r.text for r in out] == [None, None] and {r.reason for r in out} <= {"SHARED_SENTENCE", "UNRESOLVED"}


def test_clause_span_does_not_change_other_sentences_or_single_unit():
    raw = "CHG-2507 변경 승인 기록을 보여 주세요. 안정성 시험 시료 관리 절차서와 CAPA 절차서를 보내 주세요."
    out = build_request_texts(raw, [Item("a", "CHG-2507 변경 승인 기록을 보여 주세요.", change_number="CHG-2507"),
                                    Item("b", "안정성 시험 시료 관리 절차서"), Item("c", "CAPA 절차서")])
    assert [(r.text, r.reason) for r in out] == [("CHG-2507 변경 승인 기록을 보여 주세요.", "ORIGINAL_SPAN"),
                                                 ("안정성 시험 시료 관리 절차서 보내 주세요.", "CLAUSE_SPAN"),
                                                 ("CAPA 절차서 보내 주세요.", "CLAUSE_SPAN")]
    single = build_request_texts("Validation Report를 보여 주세요.", [Item("a", "Validation Report를 보여 주세요.")])
    assert (single[0].text, single[0].reason, single[0].spans) == ("Validation Report를 보여 주세요.", "ORIGINAL_SINGLE", ((0, 26),))


def test_method_version_is_v2_2():
    from app.action_items.request_text import METHOD_VERSION
    assert METHOD_VERSION == "request-text/v2.2.3-context-safe"



def test_shared_identifier_prefix_is_reused_only_with_verified_original_spans():
    raw = "RM-42 Stability 시료 인수인계 기록과 시료 보관 기록 가져와"
    out = build_request_texts(raw, [Item("transfer", "RM-42 Stability 시료 인수인계 기록"),
                                    Item("storage", "RM-42 Stability 시료 보관 기록")])
    assert [r.text for r in out] == ["RM-42 Stability 시료 인수인계 기록 가져와", "RM-42 Stability 시료 보관 기록 가져와"]
    for r in out:
        assert r.reason == "CLAUSE_SPAN"
        assert " ".join(raw[a:b] for a, b in r.spans) == r.text


@pytest.mark.parametrize("desc,scope", [
    ("RM-43 Stability 시료 보관 기록", None),
    ("RM-42 Stability 시료 존재하지 않는 기록", None),
    ("RM-42 Stability 시료 보관 기록", "L-9999"),
])
def test_shared_prefix_does_not_guess_subject_suffix_or_scope(desc, scope):
    raw = "RM-42 Stability 시료 인수인계 기록과 시료 보관 기록 가져와"
    out = build_request_texts(raw, [Item("transfer", "RM-42 Stability 시료 인수인계 기록"),
                                    Item("storage", desc, lot_code=scope)])
    assert all(r.text is None for r in out)



def test_shared_prefix_rejects_an_unverified_subject_between_original_clauses():
    raw = "RM-42 Stability 시료 인수인계 기록과 다른 시료 보관 기록 가져와"
    out = build_request_texts(raw, [Item("transfer", "RM-42 Stability 시료 인수인계 기록"),
                                    Item("storage", "RM-42 Stability 시료 보관 기록")])
    assert all(r.text is None for r in out)



def test_exact_parent_and_first_clause_use_unique_original_remainder_without_merging():
    raw = "RM-42 Stability 시료 인수인계 기록과 시료 보관 기록 가져와"
    out = build_request_texts(raw, [Item("RM-42 인수인계 기록", "RM-42 Stability 시료 인수인계 기록", ("STABILITY",)),
                                    Item("RM-42 보관 기록", raw, ("STABILITY",))])
    assert len(out) == 2
    assert [r.text for r in out] == ["RM-42 Stability 시료 인수인계 기록 가져와", "RM-42 시료 보관 기록 가져와"]
    assert all(r.reason == "CLAUSE_SPAN" for r in out)
    assert raw[out[1].spans[0][0]:out[1].spans[0][1]] == "시료 보관 기록 가져와"


@pytest.mark.parametrize("title,codes,scope", [
    ("RM-99 보관 기록", ("STABILITY",), None),
    ("RM-42 보관 기록", ("VALIDATION",), None),
    ("RM-42 보관 기록", ("STABILITY",), "L-9999"),
])
def test_parent_clause_complement_rejects_different_identifiers_codes_or_scope(title,codes,scope):
    raw = "RM-42 Stability 시료 인수인계 기록과 시료 보관 기록 가져와"
    out = build_request_texts(raw, [Item("RM-42 인수인계 기록", "RM-42 Stability 시료 인수인계 기록", ("STABILITY",)),
                                    Item(title, raw, codes, lot_code=scope)])
    assert all(r.text is None for r in out)
