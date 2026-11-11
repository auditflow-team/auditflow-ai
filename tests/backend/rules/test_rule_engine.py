"""Rule Engine 단위 테스트 (DB 없이 실행)."""

import inspect
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from app.db.enums import RuleErrorCode, Severity
from app.governance import rule_engine as re_
from app.governance.rule_engine import DocRef, DocumentFacts, ValidationScope, validate

SCOPE = ValidationScope(
    reference_date=date(2026, 11, 5),
    product_code="P-01",
    lot_code="L-2507",
    change_number="CHG-2507",
    required_evidence_codes=("VALIDATION",),
)
ITEM = uuid.uuid4()
FIXED_NOW = datetime(2026, 11, 5, 9, 0, tzinfo=UTC)


def make_doc(**overrides) -> DocumentFacts:
    base = dict(
        document_id=uuid.uuid4(),
        document_number="VR-0412",
        version="v1.0",
        sha256="a" * 64,
        document_type="Validation",
        evidence_type_code="VALIDATION",
        approval_status="APPROVED",
        disclosure_class="AUDIT_DISCLOSABLE",
        effective_from=date(2025, 8, 1),
        effective_to=None,
        product_code="P-01",
        lot_code="L-2507",
        change_number="CHG-2507",
    )
    base.update(overrides)
    return DocumentFacts(**base)


def ref_of(doc: DocumentFacts, **overrides) -> DocRef:
    return replace(DocRef(doc.document_id, doc.version, doc.sha256), **overrides)


def run(doc, *others, ref=None, scope=SCOPE):
    registry = {d.document_id: d for d in (doc, *others)}
    return validate(ITEM, [ref or ref_of(doc)], scope, registry, now=FIXED_NOW)


def codes(result):
    return {(f.error_code, f.rule_id) for f in result.findings}


def test_valid_document_passes_with_no_findings():
    result = run(make_doc())
    assert result.passed
    assert result.findings == ()
    assert result.rule_set_version == re_.RULE_SET_VERSION


def test_unapproved_document():
    result = run(make_doc(approval_status="IN_REVIEW"))
    assert not result.passed
    assert (RuleErrorCode.UNAPPROVED, "APR-01") in codes(result)


def test_restricted_document():
    result = run(make_doc(disclosure_class="INTERNAL_ONLY"))
    assert (RuleErrorCode.RESTRICTED, "RST-01") in codes(result)


def test_scope_mismatch_for_each_field():
    result = run(make_doc(product_code="P-02", lot_code="L-2508", change_number="CHG-2508"))
    assert {r for c, r in codes(result) if c == RuleErrorCode.SCOPE_MISMATCH} == {"SCP-01", "SCP-02", "SCP-03"}


def test_common_document_is_not_scope_checked():
    result = run(make_doc(product_code=None, lot_code=None, change_number=None))
    assert result.passed


def test_expired_version():
    result = run(make_doc(effective_from=date(2025, 7, 1), effective_to=date(2025, 7, 19)))
    assert (RuleErrorCode.WRONG_VERSION, "VER-01") in codes(result)


def test_not_yet_effective_version():
    result = run(make_doc(effective_from=date(2027, 1, 1)))
    assert (RuleErrorCode.WRONG_VERSION, "VER-01") in codes(result)


def test_missing_effective_date_fails_closed():
    result = run(make_doc(effective_from=None))
    assert (RuleErrorCode.WRONG_VERSION, "VER-01") in codes(result)


def test_older_version_when_newer_one_is_in_effect():
    old = make_doc(document_number="SOP-QA-021", version="v3.1", effective_from=date(2023, 4, 1))
    new = make_doc(document_number="SOP-QA-021", version="v4.0", effective_from=date(2026, 1, 1))
    result = run(old, new)
    assert (RuleErrorCode.WRONG_VERSION, "VER-04") in codes(result)
    assert run(new, old).passed


def test_hash_mismatch_and_missing_hash():
    doc = make_doc()
    tampered = run(doc, ref=ref_of(doc, sha256="b" * 64))
    assert (RuleErrorCode.WRONG_VERSION, "VER-03") in codes(tampered)
    no_file = make_doc(sha256=None)
    assert (RuleErrorCode.WRONG_VERSION, "VER-03") in codes(run(no_file))


def test_submitted_version_differs_from_registry():
    doc = make_doc()
    result = run(doc, ref=ref_of(doc, version="v2.0"))
    assert (RuleErrorCode.WRONG_VERSION, "VER-02") in codes(result)


def test_unknown_document_is_rejected():
    stranger = DocRef(uuid.uuid4(), "v1.0", "c" * 64)
    result = validate(ITEM, [stranger], SCOPE, {}, now=FIXED_NOW)
    assert (RuleErrorCode.WRONG_VERSION, "VER-00") in codes(result)
    assert not result.passed


def test_no_selection_is_doc_missing():
    result = validate(ITEM, [], SCOPE, {}, now=FIXED_NOW)
    assert codes(result) == {(RuleErrorCode.DOC_MISSING, "REQ-00")}


def test_required_code_not_submitted():
    scope = replace(SCOPE, required_evidence_codes=("STABILITY", "VALIDATION"))
    result = run(make_doc(), scope=scope)
    [missing] = [f for f in result.findings if f.rule_id == "REQ-01"]
    assert missing.error_code == RuleErrorCode.DOC_MISSING and "STABILITY" in missing.message
    assert not result.passed


def test_required_code_submitted_passes():
    result = run(make_doc(), scope=replace(SCOPE, required_evidence_codes=("VALIDATION",)))
    assert result.passed and result.findings == ()


def test_empty_required_means_nothing_required():
    # Matrix가 정말 필수가 없다고 한 경우 () → 통과 (None과 다름)
    result = run(make_doc(evidence_type_code="OTHER"), scope=replace(SCOPE, required_evidence_codes=()))
    assert result.passed and result.findings == ()


@pytest.mark.parametrize("code", [None, "OTHER"])
def test_null_or_other_code_does_not_satisfy_requirement(code):
    # 문서 유형이 'Validation'이어도 증빙 코드가 NULL·OTHER면 필수를 채운 것으로 보지 않음 (fail-closed)
    result = run(make_doc(evidence_type_code=code), scope=replace(SCOPE, required_evidence_codes=("VALIDATION",)))
    assert (RuleErrorCode.DOC_MISSING, "REQ-01") in codes(result)
    assert not result.passed


def test_required_compares_evidence_code_not_document_type():
    # 원문 문서유형이 아니라 저장된 증빙 코드로 비교함
    doc = make_doc(document_type="기타", evidence_type_code="COA")
    assert run(doc, scope=replace(SCOPE, required_evidence_codes=("COA",))).passed


def test_missing_matrix_is_warning_for_human_review():
    scope = replace(SCOPE, required_evidence_codes=None)
    result = run(make_doc(), scope=scope)
    [finding] = result.findings
    assert finding.error_code == RuleErrorCode.POTENTIAL_GAP
    assert finding.severity == Severity.WARNING
    assert result.passed  # WARNING은 차단하지 않지만, 결과에 남아 사람이 확인함


def test_same_input_gives_same_result():
    doc = make_doc(approval_status="DRAFT", disclosure_class="RESTRICTED", lot_code="L-2508")
    assert run(doc).findings == run(doc).findings


def test_engine_does_not_take_search_scores():
    # contracts §5-B: 검색 점수는 입력으로 받지 않음
    params = inspect.signature(validate).parameters
    assert not any("score" in name or "relevance" in name for name in params)


def test_metadata_rules_against_dummy_labels():
    """더미 데이터 정답 라벨과 비교한 회귀 테스트. 수치가 바뀌면 이유를 확인하세요."""
    from scripts.evaluate_rules import evaluate

    xlsx = next((Path(__file__).resolve().parents[3] / "backend" / "dummy_data").glob("*.xlsx"))
    report = evaluate(xlsx)
    assert report.fp == 0, "PASS여야 할 문서를 FAIL로 판정함"
    assert report.code_matches() == len(report.in_scope()), "메타데이터로 판정 가능한 오류를 놓침"
    # 본문을 봐야 알 수 있는 오류만 남아야 함 (Context Checker 범위)
    assert {o.intended_error for o in report.outcomes if o.expected_fail and not o.predicted_fail} <= {
        "필수 첨부 누락",
        "원자료 일부 누락",
    }
    assert report.metadata_recall == 1.0
    assert report.sheet_codes_checked, "엑셀 기대 오류 코드 열 이름이 바뀌었으면 EXPECTED_CODE_COLUMN도 고치세요"
    # 범위 밖 문서도 숨기지 않고 전체 지표에 FN으로 들어가야 함
    assert report.fn == len(report.out_of_scope())
    assert all(o.expected_code == RuleErrorCode.DOC_MISSING for o in report.out_of_scope())


def test_undetermined_code_does_not_skip_other_required_codes():
    # 2026-11-11 안건 5 (유수환 발견): 요청 [CAPA, OTHER]에서 CAPA가 없으면 막혀야 함. OTHER 부분만 사람 확인
    scope = replace(SCOPE, required_evidence_codes=("CAPA",), undetermined_evidence_codes=("OTHER",))
    result = run(make_doc(evidence_type_code="VALIDATION"), scope=scope)
    assert not result.passed
    assert (RuleErrorCode.DOC_MISSING, "REQ-01") in codes(result)
    assert (RuleErrorCode.POTENTIAL_GAP, "REQ-02") in codes(result)
    warning = next(f for f in result.findings if f.rule_id == "REQ-02")
    assert warning.severity == Severity.WARNING and "OTHER" in warning.message


def test_undetermined_code_alone_or_with_satisfied_codes_is_warning_only():
    for required in ((), ("CAPA",)):
        scope = replace(SCOPE, required_evidence_codes=required, undetermined_evidence_codes=("OTHER",))
        result = run(make_doc(evidence_type_code="CAPA"), scope=scope)
        assert result.passed, required  # WARNING은 막지 않음
        assert [(f.error_code, f.rule_id) for f in result.findings] == [(RuleErrorCode.POTENTIAL_GAP, "REQ-02")]


def test_other_never_satisfies_even_if_required():
    # Matrix v1은 OTHER를 필수로 두지 않지만(→ undetermined), 표가 바뀌어도 OTHER 문서로 필수를 채울 수 없음 (master-data.md §4)
    result = run(make_doc(evidence_type_code="OTHER"), scope=replace(SCOPE, required_evidence_codes=("OTHER",)))
    assert (RuleErrorCode.DOC_MISSING, "REQ-01") in codes(result)
