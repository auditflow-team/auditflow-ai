"""Action Item 검증 게이트 단위 테스트 (DB 없음). 저장된 칸만 보고 판단하는지, 정상 건을 막지 않는지."""

from types import SimpleNamespace

import pytest

from app.action_items.gate import BLOCKING, INFO, WARNING, check_confirmable, check_searchable


def item(codes=("VALIDATION",), product=None, lot=None, change=None, request_text=None):
    return SimpleNamespace(evidence_type_codes=list(codes), product_code=product, lot_code=lot, change_number=change,
                           request_text=request_text)


def codes(result, severity=BLOCKING):
    return sorted(f.code for f in result.findings if f.severity == severity)


# --- 호환성: 기존 정상 건·수동 건은 막지 않음 ------------------------------------------


@pytest.mark.parametrize("it", [
    item(),  # 범위 없음(확정 시 '제한 없음'), request_text 없음 = 기존 v2·수동 건
    item(("CHANGE_CONTROL",), change="CHG-2507"),
    item(("STABILITY",), product="P-01", lot="L-2507"),
    item(("DEVIATION", "CAPA"), lot="L-2507", request_text="L-2507 시험 결과 이상 조사(DEV-2510) 기록과 후속 CAPA 가져와"),
])
def test_normal_items_are_confirmable(it):
    assert check_confirmable(it).ok


def test_unknown_format_is_info_not_blocking():
    r = check_confirmable(item(("MBR",), product="P-001", lot="B-2402", request_text="P-001 Lot B-2402 제조기록서를 제출해 주세요."))
    assert r.ok and codes(r, INFO) == ["SCOPE_FORMAT_UNKNOWN"]


# --- 확정 차단 -----------------------------------------------------------------


def test_empty_evidence_type_is_blocked():
    assert codes(check_confirmable(item(codes=()))) == ["EVIDENCE_TYPE_REQUIRED"]


def test_unknown_code_is_blocked():
    assert codes(check_confirmable(item(codes=("NOPE",)))) == ["UNKNOWN_EVIDENCE_CODE"]


@pytest.mark.parametrize("field, value", [
    ("product", "CHG-2507"),  # STEP 1 실측: 변경번호가 제품 칸에
    ("change", "DEV-2507-03"),  # STEP 1 실측: 일탈 번호가 변경번호 칸에
    ("change", "RM-17"),
    ("lot", "P-01"),
    ("change", "CHG-2507-APP"),  # 변경번호 + 문서 접미어 = 문서번호
])
def test_wrong_field_format_is_blocked(field, value):
    assert codes(check_confirmable(item(**{field: value}))) == ["SCOPE_FIELD_FORMAT"]


def test_multiple_values_in_one_field_are_blocked():
    assert codes(check_confirmable(item(("MBR",), lot="B-2401, B-2402"))) == ["SCOPE_MULTI_VALUE"]


def test_request_text_scope_mismatch_is_blocked():
    """수정한 범위와 request_text가 어긋남 (예: 변경번호를 CHG-2601로 고쳤는데 문장은 CHG-2507)."""
    r = check_confirmable(item(("VALIDATION",), change="CHG-2601", request_text="CHG-2507 Validation 보고서를 제출해 주세요."))
    assert codes(r) == ["REQUEST_TEXT_SCOPE_MISMATCH"]


def test_multi_lot_and_unlinked_are_warnings_at_confirm_but_block_search():
    multi = item(("MBR",), product="P-001", request_text="P-001의 Lot B-2401과 B-2402 제조기록서를 제출해 주세요.")
    assert check_confirmable(multi).ok and codes(check_confirmable(multi), WARNING) == ["REQUEST_TEXT_MULTI_VALUE"]
    assert codes(check_searchable(multi)) == ["REQUEST_TEXT_MULTI_VALUE"]
    unlinked = item(("DEVIATION",), request_text="L-2507 시험 결과 이상 조사 기록을 가져와 주세요.")
    assert check_confirmable(unlinked).ok and codes(check_confirmable(unlinked), WARNING) == ["REQUEST_TEXT_SCOPE_UNLINKED"]
    assert codes(check_searchable(unlinked)) == ["REQUEST_TEXT_SCOPE_UNLINKED"]


def test_lot_set_to_one_of_two_lots_is_a_mismatch():
    r = check_confirmable(item(("MBR",), lot="B-2401", request_text="Lot B-2401과 B-2402 제조기록서를 제출해 주세요."))
    assert codes(r) == ["REQUEST_TEXT_SCOPE_MISMATCH"]


# --- 자동 검색 차단 -------------------------------------------------------------


@pytest.mark.parametrize("text", [None, "", "   "])
def test_search_requires_request_text(text):
    assert codes(check_searchable(item(request_text=text))) == ["REQUEST_TEXT_MISSING"]


def test_searchable_happy_path_keeps_info_only():
    r = check_searchable(item(("CHANGE_CONTROL",), change="CHG-2507", request_text="CHG-2507 변경 승인 기록 보여줘"))
    assert r.ok and r.findings == ()


def test_document_numbers_in_request_text_are_not_scope():
    r = check_searchable(item(("CALIBRATION",), change="CHG-2507",
                              request_text="CHG-2507 Validation에 쓴 시험 장비 EQ-VAL-041 교정 성적서 가져와"))
    assert r.ok
