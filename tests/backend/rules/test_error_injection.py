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
        if r.expected is None:
            assert r.detected == 0, f"대조군 {r.name}이 막힘"


def test_text_injections_show_rule_coverage_honestly(report):
    results = _by_name(report)
    for name in ("TEXT_COUNT", "TEXT_COMPLETENESS", "TEXT_STATE"):
        assert results[name].detected == results[name].total == 86
    # 같은 뜻을 다르게 쓴 문장은 현재 규칙(CTX-01~03)이 잡지 못함 — 알려진 한계로 고정 (규칙을 고치면 이 값을 갱신)
    assert results["TEXT_PARAPHRASE_1"].detected == 0
    assert results["TEXT_PARAPHRASE_2"].detected == 0
