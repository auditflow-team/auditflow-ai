"""A/B/C 화면 출력 후보(abc-candidate-1) — 가짜 문서만, 호출 없음. v4.0 테스트 픽스처를 재사용합니다."""

from rag_focus_eval.v4 import abc_candidate as X
from rag_focus_eval.v4 import focus_v4 as F
from test_focus_v4 import CC, DA, DB, DC, DD, MIX_OK, PA, PB, PC, PD, Q_MIX, lines_of, raw

from rag_step2.corpus import CorpusChunk


def test_c_when_no_sentences_has_fixed_message_and_no_sources():
    v = X.validate_abc(raw(F.INSUFFICIENT_EVIDENCE, scope="NOT_FOUND"), lines_of(DD), PD, "혼합 시간 편차 CAPA 기준은?")
    assert (v["display"], v["message"], v["sentences"]) == ("C", "이 문서에서 요청과 관련된 내용을 찾을 수 없습니다.", [])
    assert "sources" not in v or not v.get("sources")


def test_a_for_target_record():
    v = X.validate_abc(MIX_OK, lines_of(DA), PA, Q_MIX)
    assert v["display"] == "A" and v["sentences"][0]["sources"] == [["3. 혼합 공정", 2]] and v["scope"] == "FULL"


def test_other_lot_keeps_summary_as_reference_with_target_note():
    r = raw(F.TARGET_RECORD, [("R1", "혼합 시간", "FOUND", [4])], [("혼합 시간 목표는 45분, 실제는 47분입니다.", F.DIRECT, ["R1"], [4])])
    v = X.validate_abc(r, lines_of(DB), PB, Q_MIX)
    assert v["display"] == "B" and "L-2508" in v["target_note"] and "L-2507" in v["target_note"]
    assert v["sentences"][0]["shown_as"] == "REFERENCE" and v["message"].startswith(v["target_note"])


def test_sentence_outside_requirement_lines_is_checked_not_blocked():
    r = raw(F.TARGET_RECORD, [("R1", "혼합", "FOUND", [4])], [("포장 수량은 1200개입니다.", F.DIRECT, ["R1"], [6])])
    v = X.validate_abc(r, lines_of(DA), PA, "L-2507 혼합 시간과 포장 수량은?")
    assert v["display"] == "A" and v["sentences"][0]["sources"] == [["4. 포장", 3]]


def test_failing_sentence_dropped_others_kept_partial():
    r = raw(F.TARGET_RECORD, [("R1", "혼합", "FOUND", [4])],
            [("혼합 시간 목표는 45분, 실제는 51분입니다.", F.DIRECT, ["R1"], [4]), ("혼합 시간 목표는 40분입니다.", F.DIRECT, ["R1"], [4])])
    v = X.validate_abc(r, lines_of(DA), PA, Q_MIX)
    assert v["display"] == "A" and len(v["sentences"]) == 1 and v["scope"] == "PARTIAL"
    assert v["dropped"][0]["reason"] == "UNSUPPORTED_FACT"


def test_reference_document_direct_sentence_shown_as_reference():
    r = raw(F.SUPPORTING_REFERENCE, [("R1", "효과성 기준", "FOUND", [3])],
            [("효과성 기준은 연속 3개 Lot 불일치 0건이다.", F.DIRECT, ["R1"], [3])])
    v = X.validate_abc(r, lines_of(DD), PD, "라벨 불일치 CAPA 효과성 기준은?")
    assert v["display"] == "B" and v["sentences"][0]["shown_as"] == "REFERENCE"


def test_superseded_fix_ignores_not_applicable_field():
    d = F.build_lines(F.build_sections((CorpusChunk(DA.__class__(DA.ref, "DOC-X", "t", None, None, None), 0, 1, 1, None,
                                                    "SOP-PR-018 | v1.0 | 승인\n현재 상태 승인 이전 유효기간 종료 해당 없음", "x"),), DA.ref))
    assert F.superseded_marker(d) is not None  # v4.0 오탐 재현
    assert X.superseded_marker_fixed(d) is None
    assert X.superseded_marker_fixed(lines_of(DC))[0] == "구버전"
