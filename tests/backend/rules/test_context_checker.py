"""Context Checker 단위 테스트 (DB 없음).

문장 예시는 더미 데이터의 표현 방식을 본떠 새로 쓴 것입니다 (특정 문서를 그대로 복사하지 않음).
"""

import uuid

import pytest

from app.db.enums import RuleErrorCode, Severity
from app.governance.context_checker import check_document_text
from app.governance.rule_engine import DocRef
from scripts.evaluate_context import evaluate

REF = DocRef(uuid.uuid4(), "v1.0", "a" * 64)


def rule_ids(text: str) -> set[str]:
    return {f.rule_id for f in check_document_text(REF, text)}


@pytest.mark.parametrize(
    ("text", "rule_id"),
    [
        ("시험 원자료 함량 분석기 출력 누락 2건 원자료 추적성 미완료", "CTX-01"),
        ("현재 판정은 누락 1건으로 보완 필요다.", "CTX-01"),
        ("첨부 목록은 승인됐으나 증거 묶음의 완전성은 실패다.", "CTX-02"),
        ("통지 파일이 빠져 첨부 완전성 검토는 부적합 상태다.", "CTX-02"),
        ("주요 원자료 일부가 누락되어 결론을 낼 수 없다.", "CTX-03"),
        ("필수 첨부 일부가 누락된 상태다.", "CTX-03"),
        ("공급업체 회신 파일이 누락되어 재검토가 필요하다.", "CTX-03"),
    ],
)
def test_statements_of_missing_state_are_detected(text, rule_id):
    findings = check_document_text(REF, text)
    assert rule_id in {f.rule_id for f in findings}
    for f in findings:
        assert (f.error_code, f.severity, f.document) == (RuleErrorCode.DOC_MISSING, Severity.BLOCKING, REF)


@pytest.mark.parametrize(
    "text",
    [
        "범위가 다르거나 필수 정보가 누락된 경우에는 임의 해석을 하지 않는다.",  # 조건문
        "원자료·첨부·시스템 기록의 누락이 확인됐는가 □ 완료 □ 미완료",  # 점검표 질문
        "적격 시험 기록 10건에서 대조 누락 0건, 불일치 0건이다.",  # 0건 = 누락 없음
        "QA 검토자가 기록 완전성을 대조한다.",  # 절차 설명
        "판정 기준은 기록 완전성, 재발 여부이며 추적성 실패 시 재조사한다.",
        "누락 영향평가는 첨부 목록과 원본 데이터 비교로 수행한다.",
    ],
)
def test_procedure_or_condition_sentences_are_not_findings(text):
    assert rule_ids(text) == set()


# 2026-11-11 개정 (context-draft2). 아래 문장은 규칙을 고치기 **전에** 따로 써 둔 3회차 검증 문장입니다.
@pytest.mark.parametrize(
    "text",
    [
        "첨부 누락 : 3 건",
        "누락：1건",
        "원자료 누락 한 건이 확인되었다.",
        "누락 세 건 (첨부 A, B, C)",
        "이전 점검에서 누락 2건이 있었으나 1건만 보완되었다.",  # 보완했지만 남은 누락이 있음
        "누락 1건이 있었으며 아직 보완되지 않았다.",
    ],
)
def test_count_formats_and_remaining_gaps_block(text):
    findings = check_document_text(REF, "정상 본문. " + text)
    assert any(f.error_code == RuleErrorCode.DOC_MISSING and f.severity == Severity.BLOCKING for f in findings)


@pytest.mark.parametrize(
    "text",
    [
        "지난 개정본에서 누락 2건이 있었고 모두 보완되었다.",
        "과거 첨부 일부가 누락되어 있었으나 2026-10-01 보완 완료.",
    ],
)
def test_resolved_history_is_warning_not_block(text):
    findings = check_document_text(REF, "정상 본문. " + text)
    assert [(f.error_code, f.severity, f.rule_id) for f in findings] == [
        (RuleErrorCode.POTENTIAL_GAP, Severity.WARNING, "CTX-04")
    ]


def test_resolved_history_does_not_hide_a_current_gap_in_another_sentence():
    text = "이전 개정본에서는 누락 1건이 있었으나 보완되었다. 이번 개정 기준 누락 2건이다."
    assert {(f.rule_id, f.severity) for f in check_document_text(REF, text)} == {("CTX-01", Severity.BLOCKING)}


def test_zero_with_colon_is_not_a_finding():
    assert rule_ids("누락: 0건") == set()


def test_count_condition_is_still_blocked_known_limit():
    # 3회차 검증에서 새로 찾은 오탐: 조건문 "누락 1건 이상이면 …". 이번 개정 범위 밖 — 알려진 한계로 고정 (고치면 갱신)
    assert rule_ids("누락 1건 이상이면 재검토를 요청한다.") == {"CTX-01"}


def test_line_breaks_from_extractor_do_not_hide_finding_or_leak_into_evidence():
    [finding] = check_document_text(REF, "현재 판정은 누락\n  1\n건으로 보완 필요")
    assert finding.rule_id == "CTX-01"
    assert "\n" not in finding.message and "누락 1 건" in finding.message  # 근거 문장은 한 줄로 정리


def test_message_keeps_the_matched_sentence_as_evidence():
    [finding] = check_document_text(REF, "앞 문장. 증거 묶음의 완전성은 실패다. 뒤 문장")
    assert "완전성은 실패다" in finding.message


def test_empty_text_is_not_passed_silently():
    [finding] = check_document_text(REF, "  \n ")
    assert (finding.error_code, finding.severity, finding.rule_id) == (
        RuleErrorCode.POTENTIAL_GAP, Severity.WARNING, "CTX-00",
    )  # fmt: skip


def test_evaluation_counts_and_missing_text(tmp_path):
    (tmp_path / "DOC-A.txt").write_text("원자료 일부가 누락되어 있다", encoding="utf-8")
    (tmp_path / "DOC-B.txt").write_text("누락된 경우에는 보완 요청한다", encoding="utf-8")
    (tmp_path / "DOC-C.txt").write_text("완전성은 부적합 상태", encoding="utf-8")  # 라벨은 정상 → 오탐
    labels = {"DOC-A": "원자료 일부 누락", "DOC-B": "필수 첨부 누락", "DOC-C": "없음", "DOC-D": "없음"}
    report = evaluate(labels, tmp_path)
    assert (report.tp, report.fn, report.fp, report.missing_text) == (["DOC-A"], ["DOC-B"], ["DOC-C"], ["DOC-D"])


# ---------- 파서 연결 (ParsedPage) ----------

from dataclasses import dataclass as _dc  # noqa: E402

from app.governance.context_checker import check_pages, run_context_checks  # noqa: E402


@_dc(frozen=True)
class Page:  # 파서의 ParsedPage와 같은 모양 (테스트용)
    document: DocRef
    page: int
    text: str
    parser_version: str = "parser-test-1"


def test_page_number_is_kept_as_evidence():
    pages = [Page(REF, 1, "개요"), Page(REF, 2, "증거 묶음의 완전성은 실패다.")]
    [finding] = check_pages(REF, pages)
    assert finding.rule_id == "CTX-02" and "p.2" in finding.message


def test_sentence_split_across_pages_is_found():
    pages = [Page(REF, 2, "현재 판정은 누락"), Page(REF, 1, "개요"), Page(REF, 3, "1건으로 보완 필요")]
    [finding] = check_pages(REF, pages)  # 순서가 섞여 와도 페이지 순으로 이어 붙임
    assert finding.rule_id == "CTX-01" and "페이지 경계" in finding.message


def test_pages_of_other_version_or_empty_are_not_trusted():
    other = DocRef(REF.document_id, "v0.9", "b" * 64)
    assert [f.rule_id for f in check_pages(REF, [Page(other, 1, "정상 본문")])] == ["CTX-00"]
    assert [f.rule_id for f in check_pages(REF, [])] == ["CTX-00"]
    assert [f.rule_id for f in check_pages(REF, [Page(REF, 1, "  ")])] == ["CTX-00"]


def test_not_connected_parser_is_reported_not_hidden():
    run = run_context_checks([REF], None)
    [gap] = run.findings  # 조용히 넘어가지 않고 사람 확인 경고 1건 (2026-11-05 유수환 요청)
    assert (run.status, gap.rule_id, gap.error_code, gap.severity, gap.document) == (
        "NOT_CONNECTED", "CTX-NA", RuleErrorCode.POTENTIAL_GAP, Severity.WARNING, None,
    )  # fmt: skip
    assert run_context_checks([], None).findings == ()  # 제출 문서가 없으면 본문 검사 대상도 없음


def test_parser_error_withholds_judgement_and_versions_are_recorded():
    ok = DocRef(uuid.uuid4(), "v1.0", "c" * 64)

    def source(ref):
        if ref == REF:
            raise LookupError("해시 불일치")
        return [Page(ok, 1, "정상 본문", "parser-2")]

    run = run_context_checks([REF, ok], source)
    assert run.status == "RUN"
    assert run.unavailable == (str(REF.document_id),)
    [finding] = run.findings
    assert (finding.rule_id, finding.severity, finding.document) == ("CTX-00", Severity.WARNING, REF)
    assert "LookupError" in finding.message
    assert run.parser_versions == {str(ok.document_id): ["parser-2"]}
