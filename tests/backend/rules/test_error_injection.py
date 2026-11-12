"""오류 주입 평가 회귀 테스트 (DB 없음). 수치가 바뀌면 이유를 확인하세요."""

from pathlib import Path

import pytest

from scripts.inject_errors import run

DUMMY_DIR = Path(__file__).resolve().parents[3] / "backend" / "dummy_data"
METADATA_XLSX = next(DUMMY_DIR.glob("*.xlsx"), None)


@pytest.fixture(scope="module")
def report():
    assert METADATA_XLSX is not None, "backend/dummy_data에 메타데이터 엑셀이 없습니다"
    # 본문은 시스템 도구 없이 돌도록 합성 텍스트("정상 본문")를 기준으로 씀. 실제 본문 측정은 docs/rule-engine.md
    texts = {f"DOC-{i:03d}": "정상 본문" for i in range(1, 200)}
    return run(METADATA_XLSX, DUMMY_DIR, texts)


def _by_name(report):
    return {r.name: r for r in report.results}


def test_all_pass_documents_are_clean_targets(report):
    assert report.targets == 86 and report.excluded == []


def test_metadata_and_hash_injections_are_all_detected(report):
    results = _by_name(report)
    for name in (
        "LOT_ONLY", "PRODUCT", "CHANGE", "DRAFT", "IN_REVIEW", "RESTRICTED", "INTERNAL_ONLY",
        "EXPIRED", "NOT_YET", "SUPERSEDED", "HASH_TAMPERED", "VERSION_LABEL", "WRONG_EVIDENCE_TYPE",
    ):  # fmt: skip
        r = results[name]
        assert r.detected == r.total and r.total > 0, f"{name}: 놓침 {r.missed}"
    # Lot만 다른 문서: 더미 데이터에는 없던 경우 (이전 평가의 공백) → 주입으로 직접 확인
    assert results["LOT_ONLY"].total == 86
    # 효력 시작이 기준일 당일인 문서에는 '더 최신 버전'을 만들 수 없음 → 분모에서 뺌
    assert sorted(results["SUPERSEDED"].not_applicable) == ["DOC-105", "DOC-108", "DOC-109"]


def test_controls_are_not_blocked(report):
    for r in report.results:
        if r.expected is None and not r.observe and r.name not in KNOWN_FALSE_POSITIVE_CONTROLS:
            assert r.detected == 0, f"대조군 {r.name}이 막힘"


# 2회차(2026-11-10)에 대조군을 늘리며 드러난 오탐: '과거에 누락이 있었고 보완됨'도 CTX-01("누락 N건")이 막음.
# 알려진 오탐 대조군 (없으면 빈 집합). 2026-11-11 CTX 개정으로 CTRL_TEXT_HISTORY는 막히지 않게 됨 → 위 테스트가 0을 확인
KNOWN_FALSE_POSITIVE_CONTROLS: set[str] = set()


def test_resolved_history_control_is_no_longer_blocked(report):
    # 2회차 오탐("이전 개정본에서는 누락 1건이 있었으나 … 보완되었다") → 막지 않고 CTX-04 WARNING으로 사람 확인 (context_checker)
    r = _by_name(report)["CTRL_TEXT_HISTORY"]
    assert r.detected == 0 and r.total == 86


def test_text_injections_show_rule_coverage_honestly(report):
    results = _by_name(report)
    for name in ("TEXT_COUNT", "TEXT_COMPLETENESS", "TEXT_STATE"):
        assert results[name].detected == results[name].total == 86
    # 같은 뜻을 다르게 쓴 문장은 현재 규칙(CTX-01~03)이 잡지 못함 — 알려진 한계로 고정 (규칙을 고치면 이 값을 갱신)
    assert results["TEXT_PARAPHRASE_1"].detected == 0
    assert results["TEXT_PARAPHRASE_2"].detected == 0


def test_round2_metadata_injections_are_all_detected(report):
    # 2회차(EXP-R1-YR-03): 판단 불가 값·목록 밖 값·증빙 코드 NULL/OTHER·두 오류 동시
    results = _by_name(report)
    for name in (
        "NO_START", "APPROVAL_UNKNOWN", "DISCLOSURE_UNKNOWN", "EVIDENCE_CODE_NULL", "EVIDENCE_CODE_OTHER",
        "MULTI_DRAFT_EXPIRED", "MULTI_CHANGE_RESTRICTED", "MULTI_HASH_LOT",
    ):  # fmt: skip
        r = results[name]
        assert r.detected == r.total and r.total > 0, f"{name}: 놓침 {r.missed}"
    # 원래 증빙 코드가 OTHER인 문서는 '요청 코드 그대로'가 유효한 요청이 아님(REQ-02 사람 확인) → 분모에서 뺌
    assert sorted(results["EVIDENCE_CODE_NULL"].not_applicable) == ["DOC-098", "DOC-100"]


def test_round2_boundary_and_common_controls_pass(report):
    results = _by_name(report)
    for name in ("CTRL_PRODUCT_COMMON", "CTRL_CHANGE_COMMON", "CTRL_START_ON_REF", "CTRL_END_ON_REF",
                 "CTRL_FUTURE_NEWER", "CTRL_TEXT_NEGATION", "CTRL_TEXT_NA"):  # fmt: skip
        assert results[name].detected == 0 and results[name].total > 0, f"대조군 {name}이 막힘"


def test_round2_count_formats_are_detected(report):
    # 2026-11-11 CTX-01 개정: 쌍점("누락: 2건")·한글 수사("누락 두 건")
    results = _by_name(report)
    for name in ("TEXT_COUNT_COLON", "TEXT_COUNT_HANGUL"):
        assert results[name].detected == results[name].total == 86


def test_round2_text_paraphrases_are_not_detected_yet(report):
    # 다른 표현·영어 문장은 현재 CTX 규칙이 못 잡음 — 알려진 한계로 고정 (규칙을 고치면 이 값을 갱신)
    results = _by_name(report)
    for name in ("TEXT_PARAPHRASE_3", "TEXT_PARAPHRASE_4", "TEXT_PARAPHRASE_5"):
        assert results[name].detected == 0 and results[name].total == 86


def test_round3_mixed_other_request_still_checks_known_codes(report):
    # 2026-11-11 안건 5 (유수환 발견): 요청 [다른 코드, OTHER]에서 다른 코드 증빙이 없으면 막혀야 함.
    # 예전 판정(OTHER가 섞이면 필수 판단 전체를 건너뜀)으로는 0/84였음 (docs/rule-engine.md §4-4)
    results = _by_name(report)
    r = results["REQ_MIXED_OTHER"]
    assert r.detected == r.total == 84, f"놓침 {r.missed}"
    c = results["CTRL_REQ_MIXED_OTHER"]
    assert c.detected == 0 and c.total == 84  # 필수를 채우면 OTHER 부분 경고만 (막지 않음)
    # 문서 자신의 코드가 OTHER면 요청을 만들 수 없음 → 분모에서 뺌
    assert sorted(r.not_applicable) == sorted(c.not_applicable) == ["DOC-098", "DOC-100"]


def test_observations_record_strict_matching(report):
    # 정규화 정책이 정해지지 않은 표기 차이(대소문자·공백)는 점수에서 빼고, 지금은 모두 막힌다는 사실만 고정
    results = _by_name(report)
    for name in ("OBS_VERSION_CASE", "OBS_HASH_UPPER", "OBS_LOT_CASE", "OBS_LOT_SPACE"):
        r = results[name]
        assert r.observe and r.detected == r.total and r.total > 0
