"""[EXPERIMENT] 검증기 후보 c1 — 기존 위험 반례가 계속 막히는지 + LOW_OVERLAP 오탐 유형이 통과하는지. 가짜 코퍼스만, 호출 없음."""

from types import SimpleNamespace
import uuid

import pytest

from rag_focus_eval.validator_c1 import content_words, header_line, validate_c1
from rag_service import document_focus as F
from rag_step2.corpus import CorpusChunk, CorpusDocument, DocRef
from test_document_focus import GOOD, PAGES, QUESTION, lines, ref


def c1(raw, ls=None, pages=None, q=QUESTION):
    status, reason, *_ , diag = validate_c1(raw, ls or lines(), pages or PAGES[ref(1)], q)
    return status, reason, diag


# --- 기존 위험 반례: 운영 검증기에서 막히던 것은 c1에서도 모두 막혀야 함 -----------------------------


@pytest.mark.parametrize("changes, reason", [
    ({"evidence_lines": []}, "INVALID_EVIDENCE"),
    ({"evidence_lines": [99]}, "INVALID_EVIDENCE"),
    ({"evidence_lines": [4]}, "HEADING_ONLY"),
    ({"evidence_lines": [3, 5]}, "EVIDENCE_SPANS_SECTIONS"),
    ({"summary": "함량 시험 결과는 99.7%입니다."}, "UNSUPPORTED_FACT"),
    ({"summary": "함량 98.7%이며 Lot L-2507은 재시험이 없습니다."}, "UNSUPPORTED_FACT"),
    ({"summary": "CHG-2507 변경의 함량은 98.7%입니다."}, "UNSUPPORTED_FACT"),
    ({"summary": "함량 98.7%로 기준을 충족하므로 제출해도 됩니다."}, "JUDGMENT_EXPRESSION"),
    ({"summary": "x" * (F.MAX_SUMMARY + 1)}, "INVALID_SUMMARY"),
    ({"summary": "보관 조건과 장비 교정 이력 정리입니다."}, "LOW_SUPPORT"),  # 운영에서는 LOW_OVERLAP
    ({"summary": "함량 98.7%로 기준을 충족했습니다. 장비 교정 이력과 보관 위치, 담당 부서 연락처도 함께 정리되어 있습니다."},
     "LOW_SUPPORT"),  # 근거에 없는 서술을 덧붙임
])
def test_known_risky_outputs_stay_blocked(changes, reason):
    status, why, _ = c1({**GOOD, **changes})
    assert (status, why) == (F.UNVERIFIED, reason)


def test_good_summary_still_passes():
    assert c1(GOOD)[:2] == (F.ANSWERED, None)


# --- 표: 머리글 줄과 연결된 열 이름은 인정, 질문에서 가져온 라벨은 불인정 ----------------------------


def _table_doc(n, title, section, rows):
    d = CorpusDocument(DocRef(uuid.UUID(int=n), "v1.0", f"{n:064x}"), f"DOC-{n:03d}", title, None, None, None)
    text = "\n".join([section, *rows])
    chunks = (CorpusChunk(d, 0, 1, 1, None, f"{title} 머리말", "x"), CorpusChunk(d, 1, 2, 2, section, text, "x"))
    ls = F.build_lines(F.build_sections(chunks, d.ref))
    pages = [SimpleNamespace(page=1, text=f"{title} 머리말"), SimpleNamespace(page=2, text=text)]
    return ls, pages


STAB, STAB_PAGES = _table_doc(50, "가속 안정성 보고서", "4. 세부 검토 항목 및 기록",
                              ["주차 시료 ID pH 함량 % 수분 %", "0 AC-2507-T00 6.2 100.1 1.4", "2 AC-2507-T02 6.3 99.0 1.7"])
PACK, PACK_PAGES = _table_doc(51, "배치 기록 요약", "3. 기록 내용 및 데이터 표",
                              ["확인 구간 예시 항목 기록값(합성) 검토 기준", "포장 수량 정산 1,178 + 18 + 4 = 1,200 수량 완전성"])


def test_header_line_is_the_nearest_numberless_line_above_the_row():
    ev = [ln for ln in STAB if ln.text.startswith("2 AC-2507")]
    assert header_line(ev, STAB).text == "주차 시료 ID pH 함량 % 수분 %"


def test_table_row_with_header_column_names_passes_in_c1_but_was_low_overlap_in_production():
    row = next(ln.line_no for ln in STAB if ln.text.startswith("2 AC-2507"))
    raw = {"status": "FOUND", "evidence_lines": [row], "answer_scope": "FULL", "summary": "2주차 함량은 99.0%, 수분은 1.7%였습니다."}
    q = "가속 조건 2주차에 측정한 함량과 수분은 얼마였나요?"
    assert F.validate_focus(raw, STAB, STAB_PAGES)[:2] == (F.UNVERIFIED, "LOW_OVERLAP")  # 운영 검증기 (G092 유형)
    status, why, diag = c1(raw, STAB, STAB_PAGES, q)
    assert (status, why) == (F.ANSWERED, None) and diag["header_line"] is not None


def test_label_taken_from_the_question_and_bound_to_a_number_is_blocked():
    row = next(ln.line_no for ln in PACK if ln.text.startswith("포장 수량"))
    q = "L-2507 포장 단계에서 양품·불량·잔량은 각각 몇 개로 정산됐나요?"
    raw = {"status": "FOUND", "evidence_lines": [row], "answer_scope": "FULL",
           "summary": "포장 수량은 양품 1,178개, 불량 18개, 잔량 4개로 정산됐습니다."}  # G104 DOC-091 유형
    status, why, diag = c1(raw, PACK, PACK_PAGES, q)
    assert (status, why) == (F.UNVERIFIED, "UNSUPPORTED_LABEL") and "불량" in diag["unsupported_labels"]
    ok = {**raw, "summary": "포장 수량 정산은 1,178 + 18 + 4 = 1,200으로 기록되어 있습니다."}  # 근거 표기 그대로면 통과
    assert c1(ok, PACK, PACK_PAGES, q)[:2] == (F.ANSWERED, None)


def test_swapped_column_names_are_not_detected_by_c1_known_limit():
    """알려진 한계: 열 이름은 머리글에 있으니 순서를 바꿔 붙여도 c1은 못 잡음 → 사람 검토(Identifier Accuracy) 필요."""
    row = next(ln.line_no for ln in STAB if ln.text.startswith("2 AC-2507"))
    raw = {"status": "FOUND", "evidence_lines": [row], "answer_scope": "FULL", "summary": "2주차 수분은 99.0%, 함량은 1.7%였습니다."}
    assert c1(raw, STAB, STAB_PAGES, "가속 조건 2주차 함량과 수분은?")[:2] == (F.ANSWERED, None)


def test_content_words_strip_particles_and_endings():
    assert content_words("실측값은 0.18%였습니다, 정산됐다") == ["실측값", "정산"]
