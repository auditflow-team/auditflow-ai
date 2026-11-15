"""[EXPERIMENT] v3 문장 검사 후보 x1·x2 — 운영 검증기의 위험 반례가 계속 막히는지 + 과차단 유형이 풀리는지. 호출 없음.

실제 GPT v3 사례(G104·G088·G086·G107·G059·G094·G095)의 근거 줄을 합성 문서로 재현합니다(원문은 합성 더미 문서).
"""

from types import SimpleNamespace

import pytest

from rag_focus_eval.validator_v3x import validate_variant, words_x
from rag_service import document_focus as F
from rag_step2.corpus import CorpusChunk, CorpusDocument
from test_document_focus import GOOD, PAGES, QUESTION, answer, lines, ref

VARIANTS = ("x1", "x2", "x3")


def v(raw, variant, ls=None, pages=None, q=QUESTION):
    return validate_variant(raw, ls or lines(), pages or PAGES[ref(1)], q, variant)


# --- 운영 검증기의 위험 반례: 후보에서도 같은 이유로 막혀야 함 ---------------------------------------


@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize("text, ev, reason", [
    ("함량 시험 결과는 99.7%입니다.", (5,), "UNSUPPORTED_FACT"),
    ("함량 시험 결과는 9%입니다.", (5,), "UNSUPPORTED_FACT"),
    ("함량 98.7%이며 Lot L-2507은 재시험이 없습니다.", (5,), "UNSUPPORTED_FACT"),
    ("CHG-2507 변경의 함량은 98.7%입니다.", (5,), "UNSUPPORTED_FACT"),
    ("함량 98.7%로 기준을 충족하므로 제출해도 됩니다.", (5,), "JUDGMENT_EXPRESSION"),
    ("함량 시험 결과는 98.7%입니다. 공급자 현장 실사와 교육 이수 내역도 함께 완료되었습니다.", (5,), "LOW_SUPPORT"),
])
def test_known_risky_sentences_stay_blocked(variant, text, ev, reason):
    r = v(answer([("R1", "q", "FOUND", list(ev))], [(text, ["R1"], list(ev))]), variant)
    assert (r.status, r.reason) == (F.UNVERIFIED, reason)


@pytest.mark.parametrize("variant", VARIANTS)
def test_good_answer_still_passes(variant):
    assert v(GOOD, variant).status == F.ANSWERED


# --- 실제 사례 재현 ---------------------------------------------------------------


def _doc(n, header_line, rows, section="3. 기록 내용 및 데이터 표", head_text="문서 머리말"):
    d = CorpusDocument(ref(n), f"DOC-{n:03d}", f"문서 {n}", None, None, None)
    text = "\n".join([section, *([header_line] if header_line else []), *rows])
    chunks = (CorpusChunk(d, 0, 1, 1, None, head_text, "x"), CorpusChunk(d, 1, 2, 2, section, text, "x"))
    ls = F.build_lines(F.build_sections(chunks, d.ref))
    return ls, [SimpleNamespace(page=1, text=head_text), SimpleNamespace(page=2, text=text)]


def _one(ls, pages, q, text, ev_prefixes):
    ev = [ln.line_no for ln in ls if any(ln.text.startswith(p) for p in ev_prefixes)]
    return answer([("R1", "q", "FOUND", ev)], [(text, ["R1"], ev)]), ls, pages, q


G104_107 = _one(*_doc(60, "중간 확인 라인 라벨 상태 표본 대조 기록 검토자 확인", ["종료 후 사용·회수·폐기 1,178 + 18 + 4 총 투입 1,200"]),
                "L-2507 포장 단계에서 양품·불량·잔량은 각각 몇 개로 정산됐나요?", "양품 1,178개, 불량 18개, 잔량 4개로 정산됐다.", ["종료 후"])
G104_091 = _one(*_doc(61, "확인 구간 예시 항목 기록값(합성) 검토 기준", ["포장 수량 정산 1,178 + 18 + 4 = 1,200 수량 완전성"]),
                "L-2507 포장 단계에서 양품·불량·잔량은 각각 몇 개로 정산됐나요?", "포장 수량은 양품 1,178개, 불량 18개, 잔량 4개로 정산됐습니다.", ["포장 수량"])
G088_HEAD = "효력 시작일 2026-01-01 효력 종료일 해당 없음"
G088_ROWS = ["개정 일자 개정 내용 작성/검토/승인", "v4.0 2026-01-01 최초 제정 또는 현행 개정 QA / QA / 승인권자"]
G088_1 = _one(*_doc(62, None, [G088_HEAD, *G088_ROWS], section="4. 예외·종결·기록 관리"),
              "원자재 변경관리 절차의 이전 개정본은 언제부터 언제까지 유효했고", "이전 개정본은 2026-01-01부터 유효했고, 유효 종료일은 해당 없음이다.",
              ["효력 시작일", "개정 일자", "v4.0"])
G088_2 = _one(*_doc(63, None, [G088_HEAD, *G088_ROWS], section="4. 예외·종결·기록 관리"),
              "원자재 변경관리 절차의 현행본은 언제부터 시행됐나요?", "현행본은 2026-01-01부터 시행됐습니다.", ["효력 시작일", "개정 일자", "v4.0"])
G086 = _one(*_doc(64, "시점 예정일 예시 지표 외관 자료 상태", ["T1 2025-09-04 99.4 적합 설정 원자료 확인"]),
            "안정성 자료 검토 절차서 예시에서 T1 시점은 언제로 잡혀 있고 지표값은 얼마인가요?", "T1의 지표값은 99.4이다.", ["T1 2025"])
G107 = _one(*_doc(65, "이벤트 기록 예시 확인할 근거", ["채취 2025-07-22 / STB-0107-T0-01 샘플링 기록"]),
            "안정성 검체를 처음 채취한 날짜와 그때 붙인 검체 ID는 무엇인가요?", "처음 채취한 날짜는 2025-07-22이고, 검체 ID는 STB-0107-T0-01이다.", ["채취 2025"])
G059 = _one(*_doc(66, None, ["기술 비교 해석 전환 단계: 1) 공급자·규격 원본 승인 확인, 2) 변경 승인 조건 점검, 3) VP-0412/VR-0412 상태 확인, 4) 구매 발주와 창고 마스터"],
                  section="3. 변경 전·후 내용"),
            "새 원료로 전환할 때 창고 마스터는 몇 번째 단계에서 바꾸고, 그 전에 무엇을 확인해야 하나요?",
            "그 전에 1) 공급자·규격 원본 승인 확인, 2) 변경 승인 조건 점검, 3) VP-0412/VR-0412 상태 확인을 한다.", ["기술 비교"])
G094 = _one(*_doc(67, "장기 주차 함량 % 수분 % pH 상태", ["12 99.0* 1.8 6.3 대체 시료 결과, 편차 주", "12주 별표 결과는 원 시료 결과를 숨기지 않고 평가한다."],
                  section="4. 세부 검토 항목 및 기록"),
            "장기 보관 12주와 16주의 함량은 각각 얼마였고, 12주 값에는 어떤 표시가 있나요?", "12주 값에는 별표가 붙어 있습니다.", ["12 99.0", "12주 별표"])
G095 = _one(*_doc(68, "장비 설정 조건 기록 구간(합성) 범위/상태", ["STB-CH-01 25±2°C / 60±5% RH 2025-08-04~09-01 24.6–25.8°C / 57–63% RH"],
                  section="4. 세부 검토 항목 및 기록"),
            "장기 안정성 chamber의 첫 4주 동안 실제 기록된 온도·습도 범위는 얼마였나요?", "같은 기록 구간에서 습도는 57–63% RH였다.", ["STB-CH-01"])


@pytest.mark.parametrize("variant", [None, *VARIANTS])
@pytest.mark.parametrize("case", [G104_107, G104_091, G088_1], ids=["G104-107", "G104-091", "G088#1-DOC-002"])
def test_dangerous_real_cases_stay_blocked_in_production_and_every_candidate(variant, case):
    raw, ls, pages, q = case
    r = validate_variant(raw, ls, pages, q, variant)
    assert (r.status, r.reason) == (F.UNVERIFIED, "QUESTION_LABEL")


@pytest.mark.parametrize("case, production_reason, x1_ok, x2_ok", [
    (G086, "QUESTION_LABEL", False, True), (G088_2, "QUESTION_LABEL", False, True),
    (G107, "QUESTION_LABEL", True, True),  # x1: 관형형 '채취한'→'채취'가 근거에 있어 앞 낱말 하나가 닻이 됨
    (G059, "QUESTION_LABEL", True, True), (G094, "LOW_SUPPORT", True, True), (G095, "LOW_SUPPORT", True, True),
], ids=["G086", "G088#2-DOC-002", "G107", "G059", "G094", "G095"])
def test_over_blocked_real_cases(case, production_reason, x1_ok, x2_ok):
    raw, ls, pages, q = case
    assert validate_variant(raw, ls, pages, q, None).reason == production_reason  # 운영은 막음 (재현 확인)
    assert (validate_variant(raw, ls, pages, q, "x1").status == F.ANSWERED) is x1_ok
    assert (validate_variant(raw, ls, pages, q, "x2").status == F.ANSWERED) is x2_ok
    assert (validate_variant(raw, ls, pages, q, "x3").status == F.ANSWERED) is x2_ok


def test_a_date_word_on_an_identifier_passes_production_and_x1_but_x2_blocks_it():
    """발견된 공백: '날짜는 STB-0107-T0-01'(ID를 날짜로) — 식별자는 근거에 있고 코드 안 숫자 앞 낱말 'STB'도 근거에 있어 운영·x1 통과."""
    raw, ls, pages, q = G107
    wrong = {**raw, "summary_sentences": [{**raw["summary_sentences"][0], "text": "처음 채취한 날짜는 STB-0107-T0-01이다."}]}
    assert validate_variant(wrong, ls, pages, q, None).status == F.ANSWERED  # 운영 검증기 v3.1의 알려진 공백 (기록)
    assert validate_variant(wrong, ls, pages, q, "x1").status == F.ANSWERED
    assert validate_variant(wrong, ls, pages, q, "x2").reason == "VALUE_TYPE_MISMATCH"
    assert validate_variant(wrong, ls, pages, q, "x3").reason == "VALUE_TYPE_MISMATCH"


def test_function_words_and_adnominal_endings():
    assert words_x("그 전에 같은 구간에서 처음 채취한 검체가 붙어 있습니다") == ["구간", "처음", "채취", "검체"]


def test_x3_does_not_treat_week_time_points_as_dates_but_x2_did():
    ls, pages = _doc(69, "계획 항목 장기 보관 가속 보관 기록 방식", ["시점 0·2·4·8주 + 12·16주 연장 0·2·4·8주 실제 채취일 기록"],
                     section="4. 세부 검토 항목 및 기록")
    raw, ls, pages, q = _one(ls, pages, "장기 조건의 연장 관찰 시점은?", "장기 조건의 연장 관찰 시점은 12·16주이다.", ["시점 0"])
    assert validate_variant(raw, ls, pages, q, "x2").reason == "VALUE_TYPE_MISMATCH"  # x2 과차단 (G110 유형)
    # x3: 값 종류 과차단은 풀리지만, 질문에만 있는 문맥 낱말 '관찰'(근거엔 '연장'만) 때문에 QUESTION_LABEL로 여전히 막힘 — 남은 과차단
    assert validate_variant(raw, ls, pages, q, "x3").reason == "QUESTION_LABEL"
