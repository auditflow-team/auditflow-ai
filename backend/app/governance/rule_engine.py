"""Rule Engine — 제출된 증빙을 Python 규칙으로 검증합니다 (contracts §5-B, 담당: 신예림).

원칙
- 판정은 이 모듈의 명시적 규칙만 합니다. LLM이나 검색 점수는 입력으로 받지 않습니다 (contracts §0-3, §0-6).
- 문서 정보는 호출자가 보낸 값이 아니라 DB에 저장된 값으로 판단합니다. 호출자는 DocRef만 보냅니다.
- 판단할 정보가 없으면 통과시키지 않습니다 (fail-closed).
- 같은 입력과 같은 RULE_SET_VERSION이면 항상 같은 결과를 냅니다 (재현 가능).

이번 버전은 문서 '메타데이터'로 판정할 수 있는 규칙만 있습니다. 문서 본문을 봐야 하는
누락(예: 첨부·원자료 일부 누락)은 Context Checker(context_checker.py)가 DOC_MISSING으로 판정합니다.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime

from app.db.enums import DisclosureClass, DocumentApprovalStatus, RuleErrorCode, Severity

RULE_SET_VERSION = "2026.11.11-matrix-v1-req2"  # REQ-01을 Required Evidence Matrix(증빙 코드) 기준으로 전환

# 오류 코드별 심각도 (contracts §4.2, PROPOSED)
SEVERITY: dict[RuleErrorCode, Severity] = {
    RuleErrorCode.DOC_MISSING: Severity.BLOCKING,
    RuleErrorCode.WRONG_VERSION: Severity.BLOCKING,
    RuleErrorCode.SCOPE_MISMATCH: Severity.BLOCKING,
    RuleErrorCode.UNAPPROVED: Severity.BLOCKING,
    RuleErrorCode.RESTRICTED: Severity.BLOCKING,
    RuleErrorCode.POTENTIAL_GAP: Severity.WARNING,
}


# ---------------------------------------------------------------------------
# 입력·출력 데이터
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DocRef:
    """contracts §1 DocRef. 호출자가 '이 문서 버전을 제출한다'고 보내는 값."""

    document_id: uuid.UUID
    version: str
    sha256: str | None


@dataclass(frozen=True)
class DocumentFacts:
    """DB에 저장된 문서 정보 중 규칙 판정에 쓰는 것만 모은 값 (documents 테이블)."""

    document_id: uuid.UUID
    document_number: str
    version: str
    sha256: str | None
    document_type: str
    approval_status: str
    disclosure_class: str
    effective_from: date | None
    effective_to: date | None
    product_code: str | None
    lot_code: str | None
    change_number: str | None
    evidence_type_code: str | None = None  # documents.evidence_type_code (마스터 데이터 증빙 코드)

    @classmethod
    def from_model(cls, doc) -> DocumentFacts:
        """app.db.models.Document → DocumentFacts."""
        return cls(
            document_id=doc.id,
            document_number=doc.document_number,
            version=doc.version,
            sha256=doc.sha256,
            document_type=doc.document_type,
            approval_status=doc.approval_status,
            disclosure_class=doc.disclosure_class,
            effective_from=doc.effective_from,
            effective_to=doc.effective_to,
            product_code=doc.product_code,
            lot_code=doc.lot_code,
            change_number=doc.change_number,
            evidence_type_code=doc.evidence_type_code,
        )


@dataclass(frozen=True)
class ValidationScope:
    """Action Item이 요구하는 범위와 기준.

    product_code·lot_code·change_number: None이면 그 항목은 범위 검사를 하지 않습니다.
    reference_date: 이 날짜에 유효한 버전이어야 합니다 (보통 감사일).
    required_evidence_codes: 반드시 제출해야 할 증빙 유형 코드 (Required Evidence Matrix, master_data.required_codes_for 결과).
        None이면 판단할 기준이 없다는 뜻(요청 코드가 없거나 표에 없는 코드) → 통과로 보지 않고 POTENTIAL_GAP 경고.
        ()이면 정말 필수가 없음 → REQ-01 통과.
    """

    reference_date: date
    product_code: str | None = None
    lot_code: str | None = None
    change_number: str | None = None
    required_evidence_codes: tuple[str, ...] | None = None
    # 필수를 판단할 수 없는 요청 코드(OTHER 등). 있으면 그 부분만 REQ-02 WARNING, 나머지는 정상 검사 (2026-11-11 안건 5)
    undetermined_evidence_codes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Finding:
    """contracts §5-B finding."""

    error_code: RuleErrorCode
    severity: Severity
    rule_id: str
    document: DocRef | None
    message: str


@dataclass(frozen=True)
class ValidationResult:
    """contracts §5-B 출력."""

    action_item_id: uuid.UUID
    passed: bool
    findings: tuple[Finding, ...]
    rule_set_version: str
    validated_at: datetime


def _finding(code: RuleErrorCode, rule_id: str, ref: DocRef | None, message: str) -> Finding:
    return Finding(code, SEVERITY[code], rule_id, ref, message)


# ---------------------------------------------------------------------------
# 문서 1건 규칙 (선택된 문서마다 실행)
# ---------------------------------------------------------------------------

DocumentRule = Callable[[DocRef, DocumentFacts, ValidationScope, Mapping[uuid.UUID, DocumentFacts]], list[Finding]]


def rule_docref_matches_registry(ref, doc, scope, registry) -> list[Finding]:
    """VER-02/03: 제출한 버전·파일 해시가 등록값과 같아야 함."""
    out = []
    if ref.version != doc.version:
        out.append(_finding(
            RuleErrorCode.WRONG_VERSION, "VER-02", ref,
            f"제출 버전 {ref.version}이(가) 등록된 버전 {doc.version}과 다릅니다",
        ))  # fmt: skip
    if doc.sha256 is None:
        out.append(_finding(
            RuleErrorCode.WRONG_VERSION, "VER-03", ref,
            "등록된 파일 해시가 없어 제출 파일이 맞는지 확인할 수 없습니다",
        ))  # fmt: skip
    elif ref.sha256 != doc.sha256:
        out.append(_finding(
            RuleErrorCode.WRONG_VERSION, "VER-03", ref,
            "제출 파일 해시가 등록된 파일과 다릅니다",
        ))  # fmt: skip
    return out


def rule_effective_on_reference_date(ref, doc, scope, registry) -> list[Finding]:
    """VER-01: 기준일에 효력이 있는 버전이어야 함. 같은 문서번호의 더 최신 유효 버전이 있으면 구버전."""
    on = scope.reference_date
    if doc.effective_from is None:
        return [_finding(RuleErrorCode.WRONG_VERSION, "VER-01", ref, "효력 시작일이 없어 유효 버전인지 판단할 수 없습니다")]
    if on < doc.effective_from:
        return [_finding(RuleErrorCode.WRONG_VERSION, "VER-01", ref, f"기준일 {on}에는 아직 효력 전입니다 (시작 {doc.effective_from})")]
    if doc.effective_to is not None and on > doc.effective_to:
        return [_finding(RuleErrorCode.WRONG_VERSION, "VER-01", ref, f"기준일 {on}에는 효력이 끝난 버전입니다 (종료 {doc.effective_to})")]
    newer = [
        other for other in registry.values()
        if other.document_number == doc.document_number
        and other.document_id != doc.document_id
        and other.effective_from is not None
        and doc.effective_from < other.effective_from <= on
        and (other.effective_to is None or on <= other.effective_to)
    ]  # fmt: skip
    if newer:
        latest = max(newer, key=lambda o: o.effective_from)
        return [_finding(RuleErrorCode.WRONG_VERSION, "VER-04", ref, f"기준일에 유효한 더 최신 버전 {latest.version}이(가) 있습니다")]
    return []


def rule_approved(ref, doc, scope, registry) -> list[Finding]:
    """APR-01: 사내 문서관리 기준 승인(발효) 상태여야 함. 외부 공개 승인과는 다름."""
    if doc.approval_status != DocumentApprovalStatus.APPROVED:
        return [_finding(RuleErrorCode.UNAPPROVED, "APR-01", ref, f"문서 승인 상태가 {doc.approval_status}입니다")]
    return []


def rule_in_scope(ref, doc, scope, registry) -> list[Finding]:
    """SCP-01~03: 문서가 특정 제품·Lot·변경에 한정돼 있으면 Action Item 범위와 같아야 함.
    문서 쪽 값이 None(공통·해당 없음)이면 그 항목은 검사하지 않음."""
    out = []
    checks = (
        ("SCP-01", "제품", doc.product_code, scope.product_code),
        ("SCP-02", "Lot", doc.lot_code, scope.lot_code),
        ("SCP-03", "변경번호", doc.change_number, scope.change_number),
    )
    for rule_id, label, doc_value, required in checks:
        if required is not None and doc_value is not None and doc_value != required:
            out.append(_finding(
                RuleErrorCode.SCOPE_MISMATCH, rule_id, ref,
                f"{label}이(가) 다릅니다: 문서 {doc_value}, 요청 범위 {required}",
            ))  # fmt: skip
    return out


def rule_disclosable(ref, doc, scope, registry) -> list[Finding]:
    """RST-01: 감사 공개 가능 등급이 아니면 증빙으로 제출할 수 없음."""
    if doc.disclosure_class != DisclosureClass.AUDIT_DISCLOSABLE:
        return [_finding(RuleErrorCode.RESTRICTED, "RST-01", ref, f"공개 등급이 {doc.disclosure_class}이라 증빙으로 제출할 수 없습니다")]
    return []


# 메타데이터만으로 판정하는 규칙 (파일 무결성 검사 제외). 평가 스크립트가 이 목록을 따로 씁니다.
METADATA_RULES: tuple[DocumentRule, ...] = (
    rule_effective_on_reference_date,
    rule_approved,
    rule_in_scope,
    rule_disclosable,
)
DOCUMENT_RULES: tuple[DocumentRule, ...] = (rule_docref_matches_registry, *METADATA_RULES)


# ---------------------------------------------------------------------------
# Action Item 단위 규칙
# ---------------------------------------------------------------------------


# 필수 증빙을 채운 것으로 보지 않는 증빙 코드 (함정 문서·상호참조 목록 등, master-data.md §4)
NOT_SATISFYING_CODES = frozenset({"OTHER"})


def check_required_evidence(
    scope: ValidationScope, selected: Iterable[DocumentFacts]
) -> list[Finding]:
    """REQ-00/01/02: 필수 증빙 코드가 모두 제출됐는지 (Required Evidence Matrix 기준).

    제출 문서의 증빙 코드는 저장된 documents.evidence_type_code를 씁니다.
    코드가 NULL이거나 OTHER인 문서는 필수를 채운 것으로 보지 않습니다 (fail-closed).
    """
    selected = list(selected)
    if not selected:
        return [_finding(RuleErrorCode.DOC_MISSING, "REQ-00", None, "제출된 증빙이 없습니다")]
    if scope.required_evidence_codes is None:
        return [_finding(
            RuleErrorCode.POTENTIAL_GAP, "REQ-02", None,
            "Action Item에 요청 증빙 코드가 없어 필수 증빙을 판단할 수 없습니다. 사람이 확인해야 합니다",
        )]  # fmt: skip
    present = {
        d.evidence_type_code for d in selected
        if d.evidence_type_code and d.evidence_type_code not in NOT_SATISFYING_CODES
    }  # fmt: skip
    findings = [
        _finding(RuleErrorCode.DOC_MISSING, "REQ-01", None, f"필수 증빙 '{code}'이(가) 제출되지 않았습니다")
        for code in scope.required_evidence_codes
        if code not in present
    ]
    if scope.undetermined_evidence_codes:
        # 판단할 수 없는 코드가 섞여도 나머지 필수 검사는 그대로 함 (예전에는 전체를 건너뜀 — 유수환 발견)
        codes = ", ".join(scope.undetermined_evidence_codes)
        findings.append(_finding(
            RuleErrorCode.POTENTIAL_GAP, "REQ-02", None,
            f"요청 증빙 코드 {codes}은(는) Required Evidence Matrix로 필수 증빙을 판단할 수 없습니다. 사람이 확인해야 합니다",
        ))  # fmt: skip
    return findings


# ---------------------------------------------------------------------------
# 진입점
# ---------------------------------------------------------------------------


def run_document_rules(
    ref: DocRef,
    doc: DocumentFacts,
    scope: ValidationScope,
    registry: Mapping[uuid.UUID, DocumentFacts],
    rules: Iterable[DocumentRule] = DOCUMENT_RULES,
) -> list[Finding]:
    findings: list[Finding] = []
    for rule in rules:
        findings.extend(rule(ref, doc, scope, registry))
    return findings


def validate(
    action_item_id: uuid.UUID,
    selections: Iterable[DocRef],
    scope: ValidationScope,
    registry: Mapping[uuid.UUID, DocumentFacts],
    *,
    extra_findings: Iterable[Finding] = (),
    now: datetime | None = None,
) -> ValidationResult:
    """contracts §5-B: 선택된 증빙(DocRef 목록)을 검증합니다.

    extra_findings: 같은 검증에 포함할 다른 판정 결과 (Context Checker의 본문 검사 등).

    registry: 판정에 쓸 저장된 문서 정보 (document_id → DocumentFacts).
        같은 문서번호의 다른 버전도 들어 있어야 '더 최신 버전' 규칙이 동작합니다.
    """
    findings: list[Finding] = []
    selected_docs: list[DocumentFacts] = []
    for ref in selections:
        doc = registry.get(ref.document_id)
        if doc is None:
            findings.append(_finding(RuleErrorCode.WRONG_VERSION, "VER-00", ref, "등록되지 않은 문서입니다"))
            continue
        selected_docs.append(doc)
        findings.extend(run_document_rules(ref, doc, scope, registry))
    findings.extend(check_required_evidence(scope, selected_docs))
    findings.extend(extra_findings)

    # 결과 순서를 고정해 재현 가능하게 함
    findings.sort(key=lambda f: (str(f.document.document_id) if f.document else "", f.rule_id))
    passed = not any(f.severity == Severity.BLOCKING for f in findings)
    return ValidationResult(
        action_item_id=action_item_id,
        passed=passed,
        findings=tuple(findings),
        rule_set_version=RULE_SET_VERSION,
        validated_at=now or datetime.now(UTC),
    )
