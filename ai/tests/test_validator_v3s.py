"""[EXPERIMENT] 관계 대조 후보 s0·s1 — 위험 사례는 계속 막고, 대상·속성·값·단위·판 상태·절차/기록 혼동을 새로 막는지,
x3 과차단(질문 문맥어)이 풀리는지. 호출 없음. 문서는 실제 사례 구조를 흉내 낸 합성 줄입니다.
"""

import pytest

from rag_focus_eval.validator_v3s import VARIANTS, validate_variant, values
from rag_service import document_focus as F
from test_document_focus import GOOD, PAGES, QUESTION, answer, lines, ref
from test_validator_v3x import G059, G086, G088_1, G088_2, G094, G095, G104_091, G104_107, G107, _doc, _one

BLOCKED = F.UNVERIFIED


def run(case, variant):
    raw, ls, pages, q = case
    return validate_variant(raw, ls, pages, q, variant)


# --- 기존 위험 반례·회귀 ---------------------------------------------------------------


@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize("text, reason", [
    ("함량 시험 결과는 99.7%입니다.", "UNSUPPORTED_FACT"),
    ("함량 시험 결과는 9%입니다.", "UNSUPPORTED_FACT"),
    ("함량 98.7%이며 Lot L-2507은 재시험이 없습니다.", "UNSUPPORTED_FACT"),
    ("함량 98.7%로 기준을 충족하므로 제출해도 됩니다.", "JUDGMENT_EXPRESSION"),
    ("함량 시험 결과는 98.7%입니다. 공급자 현장 실사와 교육 이수 내역도 함께 완료되었습니다.", "LOW_SUPPORT"),
])
def test_known_risky_sentences_stay_blocked(variant, text, reason):
    raw = answer([("R1", "q", "FOUND", [5])], [(text, ["R1"], [5])])
    r = validate_variant(raw, lines(), PAGES[ref(1)], QUESTION, variant)
    assert (r.status, r.reason) == (BLOCKED, reason)


@pytest.mark.parametrize("variant", VARIANTS)
def test_good_answer_still_passes(variant):
    assert validate_variant(GOOD, lines(), PAGES[ref(1)], QUESTION, variant).status == F.ANSWERED


@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize("case", [G104_107, G104_091, G088_1], ids=["G104-107", "G104-091", "G088#1-DOC-002"])
def test_dangerous_real_cases_stay_blocked(variant, case):
    assert run(case, variant).status == BLOCKED


@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize("case", [G086, G088_2, G107, G059, G094, G095], ids=["G086", "G088#2", "G107", "G059", "G094", "G095"])
def test_x3_recovered_over_blocks_stay_recovered(variant, case):
    assert run(case, variant).status == F.ANSWERED


# --- G098: 다른 대상·속성의 값을 질문 대상에 (허용 시간 → 목표 시간) -----------------------------------

G098_Q = "혼합 시간이 허용 범위를 벗어난 공정 편차에서 목표 시간과 실제 시간은 각각 몇 분이었나요?"
G098_ROW = "시험실 인계 10:08, 허용 60분 대비 68분 인계대장 8분 초과"


def g098(header):
    ls, pages = _doc(80, header, [G098_ROW], section="4. 세부 검토 항목 및 기록",
                     head_text="사건 DEV-X-01. 시료의 시험실 인계시간이 계획상 60분을 8분 초과했다.")
    return _one(ls, pages, G098_Q, "목표 시간은 60분이고, 실제 시간은 68분이었습니다.", ["시험실 인계", "사건"])


def test_g098_production_passes_x3_s0_s1_block():
    case = g098("시간/단계 관찰 사실 근거 판단 상태")
    assert run(case, None).status == F.ANSWERED  # 운영 v3.1의 알려진 공백 (기록)
    for variant in ("x3", "s0", "s1"):
        assert run(case, variant).status == BLOCKED


def test_g098_when_the_question_word_also_appears_in_evidence_only_the_relation_check_blocks():
    """'목표'가 근거 다른 곳(머리글)에 있으면 낱말 닻으로는 통과 — 값 60에 근거가 붙인 속성은 '허용'·'계획'이라 s1만 막음."""
    case = g098("시간/단계 목표 대비 실제 관찰 상태")
    assert run(case, "x3").status == F.ANSWERED
    assert run(case, "s0").status == F.ANSWERED
    assert run(case, "s1").reason == "ATTRIBUTE_MISMATCH"


# --- 표 열: 실측값 ↔ '결과' 열 (낱말이 달라도 같은 속성 종류면 닻) ------------------------------------

G056_Q = "L-2507로 들어온 원자재의 공급자 성적서에서 수분 규격과 실측값은 얼마였나요?"


def g056(text):
    ls, pages = _doc(81, "시험 항목 규격(합성) 결과(합성) 판정 예시", ["확인시험 일치 일치 Pass", "수분 NMT 0.50% 0.18% Pass"])
    return _one(ls, pages, G056_Q, text, ["시험 항목", "수분"])


def test_g056_measured_value_is_anchored_by_the_result_column_only_in_s1():
    case = g056("수분 규격은 NMT 0.50%이고 실측값은 0.18%였다.")
    assert run(case, None).reason == "QUESTION_LABEL"
    assert run(case, "x3").reason == "QUESTION_LABEL"
    assert run(case, "s1").status == F.ANSWERED


def test_g056_swapped_spec_and_result_is_blocked_by_s1():
    assert run(g056("수분 규격은 NMT 0.18%이고 실측값은 0.50%였다."), "s1").reason == "ATTRIBUTE_MISMATCH"


# --- x3 과차단: 질문 문맥어(보관·주차) / 유지해야 할 차단(관찰) -----------------------------------------

G051_Q = "장기 보관 조건에서 4주차에 측정한 pH·함량·수분은 각각 얼마였나요?"


def test_g051_context_words_before_a_time_point_no_longer_block():
    ls, pages = _doc(82, "조건/시점 온도·습도 조건(합성) pH / 함량 / 수분 외관 / 판정",
                     ["장기 4주 25±2°C / 60±5% RH 6.3 / 99.7% / 1.6% 변화 없음 / 적합"], section="4. 세부 검토 항목 및 기록")
    case = _one(ls, pages, G051_Q, "장기 보관 4주차 pH는 6.3, 함량은 99.7%, 수분은 1.6%였다.", ["조건/시점", "장기 4주"])
    assert run(case, "x3").status == BLOCKED  # x3 과차단 재현
    for variant in VARIANTS:
        assert run(case, variant).status == F.ANSWERED


def test_g051_week_suffix_is_a_unit_not_a_label():
    ls, pages = _doc(83, None, ["특성 0주 4주 8주 추세 검토", "pH 6.2 6.3 6.3 변화폭 0.1, 기준 내"], section="4. 세부 검토 항목 및 기록")
    case = _one(ls, pages, G051_Q, "4주차 pH는 6.3입니다.", ["특성", "pH 6.2"])
    assert run(case, "x3").reason == "QUESTION_LABEL"
    for variant in VARIANTS:
        assert run(case, variant).status == F.ANSWERED


def test_g110_question_frame_without_evidence_stays_blocked():
    """'장기 조건의 연장 관찰 시점은 12주' — 근거는 다른 문서 참조 줄뿐, 문맥 낱말 대부분이 질문에만 있음."""
    ls, pages = _doc(84, None, ["STB-0112 12주 시점 요약과 주석"], section="12. 관련 문서 및 문서 이력",
                     head_text="STB-0115는 12주 안정성 시료의 시험실 인계가 계획 허용시간을 초과한 건을 조사한 합성 편차 기록이다.")
    q = "안정성 시험 계획서에서 시료를 시험실로 넘길 때 허용되는 시간과, 장기 조건의 연장 관찰 시점은?"
    case = _one(ls, pages, q, "장기 조건의 연장 관찰 시점은 12주이다.", ["STB-0112", "STB-0115"])
    for variant in VARIANTS:
        r = run(case, variant)
        assert (r.status, r.reason) == (BLOCKED, "QUESTION_FRAME")


def test_a_question_only_label_on_a_time_point_majority_is_blocked():
    ls, pages = _doc(85, None, ["장기 4주 6.3 적합"])
    case = _one(ls, pages, "가속 연장 조건 4주차 pH는?", "가속 연장 조건 4주차 pH는 6.3이다.", ["장기 4주"])
    assert run(case, "s0").reason == "QUESTION_FRAME"


# --- s1 관계 대조: 라벨-값 뒤바뀜, 판 상태, 단위, 절차/기록 ------------------------------------------------


def test_prose_label_swap_is_blocked_only_by_s1():
    ls, pages = _doc(86, None, ["시험 결과 함량 98.7%이고 수분 1.6%이며 pH 6.3이다."])
    case = _one(ls, pages, "함량과 수분은?", "함량은 1.6%이고 수분은 98.7%이다.", ["시험 결과"])
    assert run(case, None).status == F.ANSWERED  # 운영 공백 (기록)
    assert run(case, "s0").status == F.ANSWERED
    assert run(case, "s1").reason == "RELATION_MISMATCH"


def test_current_vs_previous_revision_date_is_blocked_only_by_s1():
    ls, pages = _doc(87, None, ["개정 이력 요약", "v3.0 2025-03-01 이전 개정본 폐지됨", "v4.0 2026-01-01 현행 개정"])
    case = _one(ls, pages, "현행본은 언제부터 시행됐나요?", "현행본은 2025-03-01부터 시행됐습니다.", ["v3.0", "v4.0"])
    assert run(case, "x3").status == F.ANSWERED  # x3: '현행본' 줄기 '현행'이 근거에 있어 통과
    assert run(case, "s1").reason == "VERSION_MISMATCH"
    ok = _one(ls, pages, "현행본은 언제부터 시행됐나요?", "현행본은 2026-01-01부터 시행됐습니다.", ["v3.0", "v4.0"])
    assert run(ok, "s1").status == F.ANSWERED


def test_unit_change_is_blocked_only_by_s1():
    ls, pages = _doc(88, None, ["인계 허용 시간은 60분이며 실제 68분이 걸렸다."])
    case = _one(ls, pages, "허용 시간은?", "허용 시간은 60시간이다.", ["인계"])
    assert run(case, "s0").status == F.ANSWERED
    assert run(case, "s1").reason == "UNIT_MISMATCH"


def test_example_schedule_stated_as_an_actual_approval_is_blocked_only_by_s1():
    ls, pages = _doc(89, None, ["예시 일정은 변경안 승인 2025-07-18, 결과 승인 2025-08-01로 설정한다."])
    q = "변경안은 언제 승인됐나요?"
    wrong = _one(ls, pages, q, "변경안은 2025-07-18에 승인됐다.", ["예시 일정"])
    assert run(wrong, None).status == F.ANSWERED  # 운영 공백 (기록)
    assert run(wrong, "s1").reason == "MODE_MISMATCH"
    plan = _one(ls, pages, q, "예시 일정상 변경안 승인은 2025-07-18로 설정한다.", ["예시 일정"])
    assert run(plan, "s1").status == F.ANSWERED


def test_actual_approval_record_is_not_mode_blocked():
    ls, pages = _doc(90, "단계 책임 역할 상태 / 날짜", ["품질 승인 QA 승인권자 상태 승인 / 2025-07-15"])
    case = _one(ls, pages, "품질 승인은 언제 됐나요?", "품질 승인은 2025-07-15에 승인됐다.", ["품질 승인"])
    assert run(case, "s1").status == F.ANSWERED


def test_values_cut_the_label_window_at_the_previous_value_and_skip_units():
    vs = values("장기 보관 4주차 pH는 6.3, 함량은 99.7%이다.")
    assert [(v.value, v.unit, v.words) for v in vs] == [("4", "주", ("장기", "보관")), ("6.3", None, ("pH",)), ("99.7", "%", ("함량",))]


def test_unit_change_is_checked_even_when_the_label_word_is_lost_by_stemming():
    """'온도는' → 운영 stem이 '온'까지 지워 라벨이 없어지는 경우에도 단위 대조는 함 (G095 단위 변형 미탐에서 발견)."""
    ls, pages = _doc(91, None, ["CH-01 기록 구간 2025-08-04~09-01 24.6–25.8°C / 57–63% RH"])
    q = "기록 구간의 온도는?"
    assert run(_one(ls, pages, q, "기록 구간 2025-08-04~09-01에서 온도는 24.6–25.8°C였다.", ["CH-01"]), "s1").status == F.ANSWERED
    assert run(_one(ls, pages, q, "기록 구간 2025-08-04~09-01에서 온도는 24.6–25.8%였다.", ["CH-01"]), "s1").reason == "UNIT_MISMATCH"


def test_row_subject_counts_as_the_label_of_every_value_in_that_row():
    """G085 유형: 행 '회수율 R1 … 98.7% 95.0–105.0%'의 기준값을 '회수율 기준'이라 부른 정상 요약."""
    ls, pages = _doc(92, "시험 항목 방법/반복 합성 결과 예 판정 원칙",
                     ["개별 결과를 각각 95.0–105.0% 기준과 대조한다.",
                      "회수율 R1 계획 시험법 1회 98.7% 95.0–105.0%", "회수율 R2 계획 시험법 1회 99.1% 95.0–105.0%"])
    q = "회수율 기준과 예시 결과는?"
    case = _one(ls, pages, q, "회수율 기준은 95.0–105.0%이다.", ["개별", "회수율"])
    assert run(case, "s1").status == F.ANSWERED
    wrong = _one(ls, pages, q, "회수율 기준은 98.7%이다.", ["개별", "회수율"])  # 결과값을 기준으로 — 막아야 함
    assert run(wrong, "s1").status == F.UNVERIFIED


def test_a_compound_document_name_is_not_an_attribute_type():
    """G049 DOC-002 유형: '시험계획 승인 2025-07-20'의 '시험계획'은 PLAN 속성이 아니라 문서 이름."""
    ls, pages = _doc(93, None, ["예시 일정은 변경안 승인 2025-07-18, 시험계획 승인", "2025-07-20로 설정한다."])
    case = _one(ls, pages, "단계별 승인일은?", "예시 일정은 변경안 승인 2025-07-18, 시험계획 승인 2025-07-20로 설정한다.", ["예시", "2025-07-20"])
    assert run(case, "s1").status == F.ANSWERED
