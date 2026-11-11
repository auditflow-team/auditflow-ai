"""증빙 선택·제외·제출과 제출 시 검증 (contracts §5-B, §6.1 증빙·검증, 담당: 신예림).

흐름
    select_evidence   증빙 패널에서 문서 버전 하나를 고름 → EVIDENCE_SELECTED (직접 첨부면 EVIDENCE_ATTACHED)
    exclude_evidence  고른 증빙을 뺌 (사유 필수) → EVIDENCE_EXCLUDED
    submit_evidence   제출 → Rule Engine 검증 → Error Ticket 생성·정리 → 다음 상태로 이동
                      EVIDENCE_SUBMITTED, VALIDATION_RUN, ERROR_TICKET_* 이벤트가 함께 기록됨

원칙
- 검색 결과는 후보일 뿐입니다. 이 모듈로 선택한 문서만 검증 대상입니다 (contracts §5-B, CONFIRMED).
- 검색 점수는 받지 않습니다 (contracts §0-6).
- 문서 정보는 호출자가 보낸 값이 아니라 documents 테이블에 저장된 값으로 판단합니다.
  호출자가 보낸 DocRef(버전·해시)는 '사용자가 고른 것'으로 그대로 남기고, Rule Engine이 등록값과 비교합니다.
- 상태 변경은 상태 머신 함수를 거칩니다. commit은 호출자가 합니다.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import ActionItemStatus as AIS
from app.db.enums import ErrorTicketStatus as ETS
from app.db.enums import EvidenceSelectionStatus as ESS
from app.db.enums import Role, RuleErrorCode, TicketCreatedStage
from app.db.models import ActionItem, AuditSession, Document, ErrorTicket, EvidenceSelection
from app.governance.acl import AclDenied, ensure_search_grant, search_allowed_document_ids
from app.governance.actor_check import ActorRejected, ensure_document_access
from app.governance.audit_trail import ActorContext, EventType, record_event
from app.master_data import MATRIX_VERSION, RequiredEvidence, required_codes_for
from app.governance.context_checker import CONTEXT_RULE_SET_VERSION, PageSource, run_context_checks
from app.governance.rule_engine import (
    DocRef,
    DocumentFacts,
    Finding,
    ValidationResult,
    ValidationScope,
    validate,
)
from app.governance.session_guard import ensure_session_open
from app.governance.state_machine import (
    SCOPE_FIELDS,
    OPEN_TICKET_STATUSES,
    InvalidTransition,
    NotFound,
    create_error_ticket,
    open_blocking_tickets,
    transition_action_item,
    transition_error_ticket,
)

# 아직 제출 대상인 선택 (제출 후 보완 단계로 돌아와도 계속 대상)
ACTIVE_SELECTION = (ESS.SELECTED.value, ESS.SUBMITTED.value)


class EvidenceError(InvalidTransition):
    """증빙 요청이 현재 상태에서 허용되지 않음 → API에서 409 INVALID_STATE_TRANSITION."""


@dataclass(frozen=True)
class SubmissionResult:
    validation: ValidationResult
    created_tickets: tuple[uuid.UUID, ...]
    resolved_tickets: tuple[uuid.UUID, ...]  # RECHECK 상태였고 이번 검증에서 오류가 사라짐
    reopened_tickets: tuple[uuid.UUID, ...]  # RECHECK 상태였지만 같은 오류가 다시 나옴
    action_item_status: AIS


def _item_for_update(session: Session, action_item_id: uuid.UUID) -> ActionItem:
    item = session.get(ActionItem, action_item_id, with_for_update=True)
    if item is None:
        raise NotFound(f"Action Item {action_item_id}이(가) 없습니다")
    ensure_session_open(session, item.audit_session_id)  # 종료된 감사는 증빙 선택·제외·제출 금지 (contracts §3.5)
    return item


OUTSIDE_ACL_SCOPE = "OUTSIDE_ACL_SCOPE"


def _ensure_search_grant(actor: ActorContext) -> None:
    """Action Item·문서를 조회하기 전에: 문서 권한이 없는 역할(ADMIN)·검색 권한 미등록 사용자는 403.

    404·403 차이로 존재 여부를 알 수 없게 미리 검사·PDF 열람과 같은 순서로 확인합니다 (acl.md §5).
    """
    ensure_document_access(actor)
    try:
        ensure_search_grant(actor)
    except AclDenied as exc:
        raise ActorRejected(OUTSIDE_ACL_SCOPE, "검색 허용 범위 밖의 문서입니다") from exc


def _ensure_documents_allowed(session: Session, actor: ActorContext, item: ActionItem, document_ids) -> None:
    """증빙으로 다루는 문서가 그 사람의 검색 허용 범위 안인지. 범위 밖·없는 문서는 같은 403.

    제출하면 본문 검사 결과(본문 일부가 들어간 메시지)가 응답·VALIDATION_RUN에 남으므로,
    볼 수 없는 문서의 본문이 증빙 경로로 새지 않게 선택과 제출 때 모두 확인합니다.
    """
    try:
        allowed = search_allowed_document_ids(session, actor, item)
    except AclDenied as exc:
        raise ActorRejected(OUTSIDE_ACL_SCOPE, "검색 허용 범위 밖의 문서입니다") from exc
    if any(d not in allowed for d in document_ids):
        raise ActorRejected(OUTSIDE_ACL_SCOPE, "검색 허용 범위 밖의 문서입니다")


def _require_collecting(session: Session, item: ActionItem, actor: ActorContext) -> None:
    """증빙은 COLLECTING에서만 바꿀 수 있습니다. ASSIGNED면 첫 선택과 함께 COLLECTING으로 옮깁니다."""
    if item.status == AIS.ASSIGNED.value:
        transition_action_item(session, item.id, AIS.COLLECTING, actor=actor)
    elif item.status != AIS.COLLECTING.value:
        raise EvidenceError(f"Action Item이 {item.status} 상태라 증빙을 바꿀 수 없습니다 (COLLECTING에서만 가능)")


# ---------------------------------------------------------------------------
# 선택 · 제외
# ---------------------------------------------------------------------------


def select_evidence(
    session: Session,
    action_item_id: uuid.UUID,
    document: DocRef,
    *,
    actor: ActorContext,
    attached_manually: bool = False,
) -> EvidenceSelection:
    """문서 버전 하나를 증빙으로 고릅니다. 제외했던 문서를 다시 고르면 그 행을 되살립니다.

    검색 허용 범위 밖이거나 등록되지 않은 문서는 같은 403 (OUTSIDE_ACL_SCOPE) — 존재 여부를 알리지 않음.
    """
    _ensure_search_grant(actor)
    item = _item_for_update(session, action_item_id)
    _ensure_documents_allowed(session, actor, item, [document.document_id])
    if not document.sha256:
        raise EvidenceError("해시가 없는 DocRef는 증빙으로 고를 수 없습니다 (ID·버전·해시 세 값 필요)")
    _require_collecting(session, item, actor)

    selection = session.scalar(
        select(EvidenceSelection).where(
            EvidenceSelection.action_item_id == action_item_id,
            EvidenceSelection.document_id == document.document_id,
        )
    )
    if selection is not None and selection.status in ACTIVE_SELECTION:
        raise EvidenceError("이미 선택된 증빙입니다")
    if selection is None:
        selection = EvidenceSelection(action_item_id=action_item_id, document_id=document.document_id)
        session.add(selection)
    selection.document_version = document.version
    selection.document_sha256 = document.sha256
    selection.status = ESS.SELECTED.value
    selection.exclusion_reason = None
    selection.attached_manually = attached_manually
    selection.selected_by = actor.actor_id
    session.flush()

    record_event(
        session,
        event_type=EventType.EVIDENCE_ATTACHED if attached_manually else EventType.EVIDENCE_SELECTED,
        actor=actor,
        entity_type="evidence_selection",
        entity_id=selection.id,
        audit_session_id=item.audit_session_id,
        payload={"action_item_id": action_item_id, "document": document},
    )
    return selection


def exclude_evidence(
    session: Session,
    action_item_id: uuid.UUID,
    document_id: uuid.UUID,
    *,
    actor: ActorContext,
    reason: str,
) -> EvidenceSelection:
    """고른 증빙을 뺍니다. 행은 지우지 않고 EXCLUDED로 남깁니다."""
    if actor.role == Role.ADMIN.value:  # ADMIN은 업무 행동 금지 (contracts §1) — 2026-11-10 최윤지 통합 검증, 유수환 최소 수정
        raise ActorRejected("ROLE_NOT_ALLOWED", f"{actor.role} 역할은 업무 행동을 할 수 없습니다 (인원 관리 전용, contracts §1)")
    if not reason or not reason.strip():
        raise EvidenceError("증빙을 제외하려면 사유가 필요합니다")
    item = _item_for_update(session, action_item_id)
    _require_collecting(session, item, actor)
    selection = session.scalar(
        select(EvidenceSelection).where(
            EvidenceSelection.action_item_id == action_item_id,
            EvidenceSelection.document_id == document_id,
            EvidenceSelection.status.in_(ACTIVE_SELECTION),
        )
    )
    if selection is None:
        raise NotFound("선택된 증빙이 아닙니다")
    selection.status = ESS.EXCLUDED.value
    selection.exclusion_reason = reason
    session.flush()
    record_event(
        session,
        event_type=EventType.EVIDENCE_EXCLUDED,
        actor=actor,
        entity_type="evidence_selection",
        entity_id=selection.id,
        audit_session_id=item.audit_session_id,
        payload={
            "action_item_id": action_item_id,
            "document": DocRef(document_id, selection.document_version, selection.document_sha256),
            "reason": reason,
        },
    )
    return selection


# ---------------------------------------------------------------------------
# 제출 · 검증
# ---------------------------------------------------------------------------


def _registry_for(session: Session, document_ids: set[uuid.UUID]) -> dict[uuid.UUID, DocumentFacts]:
    """선택한 문서와 같은 문서번호의 다른 버전까지 읽습니다 ('더 최신 버전' 규칙에 필요)."""
    if not document_ids:
        return {}
    numbers = select(Document.document_number).where(Document.id.in_(document_ids))
    docs = session.scalars(
        select(Document).where(Document.id.in_(document_ids) | Document.document_number.in_(numbers))
    )
    return {d.id: DocumentFacts.from_model(d) for d in docs}


def required_scope_fields(required: RequiredEvidence | None) -> dict:
    """master_data.required_codes_for 결과 → ValidationScope 칸 (None = 요청 코드 없음 → REQ-02)."""
    if required is None:
        return {"required_evidence_codes": None, "undetermined_evidence_codes": ()}
    return {"required_evidence_codes": required.codes, "undetermined_evidence_codes": required.undetermined}


def scope_for(session: Session, item: ActionItem) -> ValidationScope:
    """저장된 값으로 검증 범위를 만듭니다: Action Item의 제품·Lot·변경, 감사일(기준일).

    검색(최윤지)도 같은 Action Item 범위 칸을 읽습니다 (contracts §8-3). 그래서 검색과 검증의 범위가 같습니다.
    CONFIRMED 이후 NULL 칸은 '제한 없음'이라 그 항목은 검사하지 않습니다 (확정할 때 상태 머신이 명시 여부를 확인).
    필수 증빙: Action Item의 요청 코드(evidence_type_codes) → Required Evidence Matrix(master_data.required_codes_for, 유수환).
        호출자가 필수 기준을 정하지 못하게, 저장된 요청 코드로만 만듭니다. 요청 코드가 없거나 판단할 수 없는
        코드(OTHER 등)가 있으면 그 부분만 POTENTIAL_GAP 경고, 나머지 코드는 정상 검사합니다.
    """
    audit_session = session.get(AuditSession, item.audit_session_id)
    return ValidationScope(
        reference_date=audit_session.audit_date,
        product_code=item.product_code,
        lot_code=item.lot_code,
        change_number=item.change_number,
        **required_scope_fields(required_codes_for(item.evidence_type_codes or [])),
    )


def _ticket_key(error_code: str, rule_id: str, document_id: uuid.UUID | None) -> tuple:
    return (error_code, rule_id, document_id)


def _finding_key(f: Finding) -> tuple:
    return _ticket_key(f.error_code.value, f.rule_id, f.document.document_id if f.document else None)


def submit_evidence(
    session: Session,
    action_item_id: uuid.UUID,
    *,
    actor: ActorContext,
    page_source: PageSource | None = None,
    expected_row_version: int | None = None,
) -> SubmissionResult:
    """선택한 증빙을 제출하고 검증합니다.

    1. COLLECTING → SUBMITTED (EVIDENCE_SUBMITTED)
    2. Rule Engine 검증 (VALIDATION_RUN)
    3. Error Ticket 정리
       - 새 오류: 티켓 생성 (같은 오류의 열린 티켓이 있으면 새로 만들지 않음)
       - RECHECK 티켓: 오류가 사라졌으면 RESOLVED, 남아 있으면 FIX_IN_PROGRESS
       - 그 밖의 열린 티켓은 그대로 둠 (담당자가 수정 후 RECHECK로 옮겨야 함)
    4. 막는 오류(BLOCKING)가 하나도 없으면 QA_REVIEW, 있으면 COLLECTING(보완)

    검증 범위는 호출자가 보내지 않고 저장된 값으로 만듭니다 (scope_for 참고).
    """
    _ensure_search_grant(actor)
    item = _item_for_update(session, action_item_id)
    selections = list(
        session.scalars(
            select(EvidenceSelection)
            .where(
                EvidenceSelection.action_item_id == action_item_id,
                EvidenceSelection.status.in_(ACTIVE_SELECTION),
            )
            .order_by(EvidenceSelection.created_at, EvidenceSelection.id)
        )
    )
    refs = [DocRef(s.document_id, s.document_version, s.document_sha256) for s in selections]
    # 선택 뒤 권한이 바뀌었거나 다른 사람이 제출하는 경우도 막음 (본문 일부가 검증 결과에 남기 때문)
    _ensure_documents_allowed(session, actor, item, [r.document_id for r in refs])
    transition_action_item(
        session, item.id, AIS.SUBMITTED, actor=actor, expected_row_version=expected_row_version
    )
    for s in selections:
        s.status = ESS.SUBMITTED.value

    scope = scope_for(session, item)
    registry = _registry_for(session, {r.document_id for r in refs})
    # 본문 검사(Context Checker): 등록된 문서만. 파서가 연결되기 전(page_source=None)에는 검사하지 않고 기록만 남김
    context = run_context_checks([r for r in refs if r.document_id in registry], page_source)
    result = validate(action_item_id, refs, scope, registry, extra_findings=context.findings)
    record_event(
        session,
        event_type=EventType.VALIDATION_RUN,
        actor=actor,
        entity_type="action_item",
        entity_id=item.id,
        audit_session_id=item.audit_session_id,
        payload={
            "rule_set_version": result.rule_set_version,
            "required_evidence": {
                "matrix_version": MATRIX_VERSION,
                "requested_codes": list(item.evidence_type_codes or []),
                "required_codes": None if scope.required_evidence_codes is None else list(scope.required_evidence_codes),
                "undetermined_codes": list(scope.undetermined_evidence_codes),
            },
            "context_check": {
                "status": context.status,
                "rule_set_version": CONTEXT_RULE_SET_VERSION,
                "parser_versions": context.parser_versions,
                "unavailable_documents": list(context.unavailable),
            },
            "scope": {f: getattr(scope, f) for f in SCOPE_FIELDS},
            "reference_date": scope.reference_date,
            # 범위를 제한하지 않아 검사하지 않은 칸 (나중에 '왜 Lot 검사를 안 했는지' 추적용)
            "unrestricted_scope_fields": [f for f in SCOPE_FIELDS if getattr(scope, f) is None],
            "passed": result.passed,
            "selections": refs,
            "findings": [
                {"error_code": f.error_code, "severity": f.severity, "rule_id": f.rule_id, "document": f.document}
                for f in result.findings
            ],
            "validated_at": result.validated_at,
        },
    )

    open_tickets = list(
        session.scalars(
            select(ErrorTicket).where(
                ErrorTicket.action_item_id == action_item_id,
                ErrorTicket.status.in_([s.value for s in OPEN_TICKET_STATUSES]),
            )
        )
    )
    open_by_key = {_ticket_key(t.error_code, t.rule_id, t.document_id): t for t in open_tickets}
    found_keys = set()
    created = []
    for f in result.findings:
        key = _finding_key(f)
        if key in found_keys:
            continue
        found_keys.add(key)
        if key not in open_by_key:
            ticket = create_error_ticket(
                session,
                action_item_id=action_item_id,
                error_code=f.error_code,
                severity=f.severity,
                rule_id=f.rule_id,
                rule_set_version=result.rule_set_version,
                message=f.message,
                actor=actor,
                document_id=f.document.document_id if f.document else None,
            )
            created.append(ticket.id)

    resolved, reopened = [], []
    for key, ticket in open_by_key.items():
        if ticket.status != ETS.RECHECK.value:
            continue
        if ticket.error_code == RuleErrorCode.OTHER.value:
            # 사람이 만든 티켓은 재검증으로 닫지 않음 (contracts §4.3). 담당자 단계에서 만든 것만 이 제출로 닫고,
            # 책임자 단계에서 만든 것은 RECHECK 그대로 두어 책임자가 결정 (decide_review)
            if ticket.created_stage == TicketCreatedStage.ASSIGNEE.value:
                transition_error_ticket(session, ticket.id, ETS.RESOLVED, actor=actor, reason="담당자 제출")
                resolved.append(ticket.id)
            continue
        if key in found_keys:
            transition_error_ticket(session, ticket.id, ETS.FIX_IN_PROGRESS, actor=actor)
            reopened.append(ticket.id)
        else:
            transition_error_ticket(session, ticket.id, ETS.RESOLVED, actor=actor)
            resolved.append(ticket.id)

    next_status = AIS.COLLECTING if open_blocking_tickets(session, item.id, target=AIS.QA_REVIEW) else AIS.QA_REVIEW
    transition_action_item(session, item.id, next_status, actor=actor)
    return SubmissionResult(
        validation=result,
        created_tickets=tuple(created),
        resolved_tickets=tuple(resolved),
        reopened_tickets=tuple(reopened),
        action_item_status=next_status,
    )

