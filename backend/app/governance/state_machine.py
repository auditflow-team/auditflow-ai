"""업무 상태 머신 — Action Item·Error Ticket 상태 전이 (담당: 신예림).

contracts §4.1(Action Item 상태, PROPOSED)·§4.3(Error Ticket 상태, CONFIRMED)의 값을 쓰고,
'어떤 상태에서 어떤 상태로 갈 수 있는지'(전이 규칙)는 이 모듈이 정합니다 (contracts §4.1, 담당자 자율).

원칙
- 허용되지 않은 전이는 InvalidTransition으로 거부합니다 → API에서는 409 INVALID_STATE_TRANSITION.
- 호출자가 마지막으로 본 row_version을 보내면, 그사이 다른 사람이 바꿨을 때 StaleVersion으로 거부합니다.
- 상태 변경과 Audit Trail 기록은 같은 트랜잭션에 들어갑니다. commit은 호출자가 합니다.
- 다른 모듈은 상태 값을 직접 쓰지 않고 이 함수들을 거칩니다 (contracts §4.1).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.enums import ActionItemStatus as AIS
from app.db.enums import ErrorTicketStatus as ETS
from app.db.enums import Role, RuleErrorCode, Severity, TicketCreatedStage
from app.db.enums import ScheduleSlotStatus
from app.db.models import ActionItem, DepartmentAssignment, ErrorTicket, Person, ScheduleSlot
from app.governance.acl import AclDenied, search_allowed_document_ids
from app.governance.actor_check import ActorRejected, ensure_document_access, ensure_item_assignee, ensure_item_reviewer
from app.governance.audit_trail import ActorContext, EventType, record_event
from app.governance.session_guard import ensure_session_open


class StateMachineError(Exception):
    """상태 머신 오류의 공통 부모."""

    error_code = "INVALID_STATE_TRANSITION"


class NotFound(StateMachineError):
    error_code = "NOT_FOUND"


class InvalidTransition(StateMachineError):
    error_code = "INVALID_STATE_TRANSITION"


class StaleVersion(StateMachineError):
    # contracts §2: 409 ROW_VERSION_CONFLICT (2026-11-06 세 명 합의)
    error_code = "ROW_VERSION_CONFLICT"


# ---------------------------------------------------------------------------
# 전이 표 (PROPOSED)
# ---------------------------------------------------------------------------

ACTION_ITEM_TRANSITIONS: Mapping[AIS, frozenset[AIS]] = {
    AIS.DRAFT: frozenset({AIS.CONFIRMED}),  # 사용자 확인
    AIS.CONFIRMED: frozenset({AIS.ASSIGNED}),  # 부서 매핑
    AIS.ASSIGNED: frozenset({AIS.COLLECTING}),  # 증빙 수집 시작
    AIS.COLLECTING: frozenset({AIS.SUBMITTED}),  # 증빙 제출
    AIS.SUBMITTED: frozenset({AIS.QA_REVIEW, AIS.COLLECTING}),  # 검증 통과 / 검증 실패 → 보완
    AIS.QA_REVIEW: frozenset({AIS.AUDIT_READY, AIS.COLLECTING}),  # QA 승인 / QA 반려 → 보완
    AIS.AUDIT_READY: frozenset({AIS.COLLECTING}),  # 다시 열기 (문서 변경·승인 무효화 등)
}

ERROR_TICKET_TRANSITIONS: Mapping[ETS, frozenset[ETS]] = {
    ETS.OPEN: frozenset({ETS.ASSIGNED, ETS.REJECTED}),
    ETS.ASSIGNED: frozenset({ETS.FIX_IN_PROGRESS, ETS.REJECTED}),
    ETS.FIX_IN_PROGRESS: frozenset({ETS.RECHECK, ETS.REJECTED}),
    ETS.RECHECK: frozenset({ETS.RESOLVED, ETS.FIX_IN_PROGRESS, ETS.REJECTED}),  # 재검증 실패 → 다시 수정
    ETS.RESOLVED: frozenset(),  # 종결
    ETS.REJECTED: frozenset(),  # 유효하지 않은 티켓으로 종결
}
OPEN_TICKET_STATUSES = frozenset(ETS) - {ETS.RESOLVED, ETS.REJECTED}

# 전이별 Audit 이벤트 (contracts §6.1). None = contracts에 맞는 이름이 없음.
# 이 전이들은 호출하는 모듈의 이벤트로 남깁니다 (예: →ASSIGNED는 DEPARTMENT_ASSIGNED,
# SUBMITTED→QA_REVIEW/COLLECTING은 VALIDATION_RUN). 전용 이벤트 이름은 contracts에 제안 필요.
ACTION_ITEM_EVENTS: Mapping[tuple[AIS, AIS], EventType | None] = {
    (AIS.DRAFT, AIS.CONFIRMED): EventType.ACTION_ITEM_CONFIRMED,
    (AIS.CONFIRMED, AIS.ASSIGNED): None,
    (AIS.ASSIGNED, AIS.COLLECTING): None,
    (AIS.COLLECTING, AIS.SUBMITTED): EventType.EVIDENCE_SUBMITTED,
    (AIS.SUBMITTED, AIS.QA_REVIEW): None,
    (AIS.SUBMITTED, AIS.COLLECTING): None,
    (AIS.QA_REVIEW, AIS.AUDIT_READY): EventType.QA_REVIEW_DECIDED,
    (AIS.QA_REVIEW, AIS.COLLECTING): EventType.QA_REVIEW_DECIDED,
    (AIS.AUDIT_READY, AIS.COLLECTING): None,
}


# Action Item 범위 칸 (contracts §3.1). 확정할 때 비어 있는 칸은 '제한 없음'을 명시해야 합니다.
SCOPE_FIELDS = ("product_code", "lot_code", "change_number")


def _check_scope_on_confirm(item: ActionItem, unrestricted: frozenset[str]) -> dict:
    """DRAFT → CONFIRMED: 빈 범위 칸마다 '제한 없음'을 명시했는지 서버에서 확인합니다.

    화면 체크박스만 믿지 않고 서버에서 다시 확인합니다 (contracts §0-8과 같은 원칙).
    돌려주는 dict는 ACTION_ITEM_CONFIRMED payload에 들어갑니다 ('제한 없음 확정' 기록).
    """
    unknown = unrestricted - set(SCOPE_FIELDS)
    if unknown:
        raise InvalidTransition(f"범위 칸이 아닙니다: {sorted(unknown)}")
    scope = {f: getattr(item, f) for f in SCOPE_FIELDS}
    conflict = sorted(f for f in unrestricted if scope[f] is not None)
    if conflict:
        raise InvalidTransition(f"값이 있는 칸은 '제한 없음'으로 확정할 수 없습니다: {conflict}")
    missing = sorted(f for f in SCOPE_FIELDS if scope[f] is None and f not in unrestricted)
    if missing:
        raise InvalidTransition(f"범위 칸이 비어 있습니다. 값을 넣거나 '제한 없음'을 명시하세요: {missing}")
    return {"scope": scope, "unrestricted_scope_fields": sorted(unrestricted)}


def _check_version(entity: str, current: int, expected: int | None) -> None:
    if expected is not None and expected != current:
        raise StaleVersion(f"{entity}이(가) 다른 사용자에 의해 바뀌었습니다 (보낸 버전 {expected}, 현재 {current})")


# ---------------------------------------------------------------------------
# Action Item
# ---------------------------------------------------------------------------


def open_blocking_tickets(session: Session, action_item_id: uuid.UUID, *, target: AIS | None = None) -> list[ErrorTicket]:
    """Action Item을 막는 열린 BLOCKING 티켓.

    target=QA_REVIEW이면, 책임자·QA가 만든 OTHER 티켓 중 담당자가 고쳐 RECHECK로 옮긴 것은 빼줍니다.
    target=AUDIT_READY이면 QA가 만든 것 중 RECHECK인 것을 빼줍니다.
    만든 단계보다 앞 단계에서는 막지 않고, 그 단계에서 만든 사람이 결정합니다 (contracts §4.3).
    """
    tickets = list(session.scalars(select(ErrorTicket).where(
        ErrorTicket.action_item_id == action_item_id,
        ErrorTicket.severity == Severity.BLOCKING.value,
        ErrorTicket.status.in_([s.value for s in OPEN_TICKET_STATUSES]),
    )))  # fmt: skip
    if target == AIS.QA_REVIEW:
        tickets = [t for t in tickets if not (_awaiting_stage(t, TicketCreatedStage.REVIEWER) or _awaiting_stage(t, TicketCreatedStage.QA))]
    elif target == AIS.AUDIT_READY:  # QA가 만든 티켓은 QA 단계에서 QA가 판단 (2026-11-13)
        tickets = [t for t in tickets if not _awaiting_stage(t, TicketCreatedStage.QA)]
    return tickets


def _awaiting_stage(ticket: ErrorTicket, stage: TicketCreatedStage) -> bool:
    """그 단계에서 만든 OTHER 티켓이 고쳐져 그 단계의 판단(RECHECK)을 기다리는지."""
    return (ticket.error_code == RuleErrorCode.OTHER.value and ticket.created_stage == stage.value
            and ticket.status == ETS.RECHECK.value)  # fmt: skip


def other_tickets(session: Session, action_item_id: uuid.UUID, stage: TicketCreatedStage, status: ETS) -> list[ErrorTicket]:
    return list(session.scalars(select(ErrorTicket).where(
        ErrorTicket.action_item_id == action_item_id, ErrorTicket.error_code == RuleErrorCode.OTHER.value,
        ErrorTicket.created_stage == stage.value, ErrorTicket.status == status.value,
    ).order_by(ErrorTicket.created_at)))  # fmt: skip


def transition_action_item(
    session: Session,
    action_item_id: uuid.UUID,
    to_status: AIS | str,
    *,
    actor: ActorContext,
    expected_row_version: int | None = None,
    reason: str | None = None,
    unrestricted_scope_fields: Iterable[str] = (),
) -> ActionItem:
    """Action Item 상태를 바꾸고, 해당 이벤트가 있으면 Audit Trail에 함께 기록합니다.

    unrestricted_scope_fields: DRAFT → CONFIRMED에서만 씁니다. 사용자가 '제한 없음'을 체크한 범위 칸 이름.
    """
    item = session.get(ActionItem, action_item_id, with_for_update=True)
    if item is None:
        raise NotFound(f"Action Item {action_item_id}이(가) 없습니다")
    ensure_session_open(session, item.audit_session_id)  # 종료된 감사는 상태 변경 금지 (contracts §3.5)
    _check_version("Action Item", item.row_version, expected_row_version)

    current, target = AIS(item.status), AIS(to_status)
    if target not in ACTION_ITEM_TRANSITIONS[current]:
        raise InvalidTransition(f"Action Item을 {current}에서 {target}(으)로 바꿀 수 없습니다")
    # 막는 오류가 남아 있으면 QA 검토·대응 준비 완료로 넘어갈 수 없음
    if target in (AIS.QA_REVIEW, AIS.AUDIT_READY):
        blocking = open_blocking_tickets(session, item.id, target=target)
        if blocking:
            codes = sorted({t.error_code for t in blocking})
            raise InvalidTransition(f"해결되지 않은 BLOCKING 오류가 있어 {target}(으)로 갈 수 없습니다: {codes}")
    # ASSIGNED부터 담당자·책임자 필수, 자기 검토 금지 (contracts §3.1). DB CHECK와 같은 규칙을 먼저 알기 쉬운 오류로
    if target == AIS.ASSIGNED:
        if not item.assignee_id or not item.reviewer_id:
            raise InvalidTransition("담당자(assignee_id)와 책임자(reviewer_id)를 정해야 ASSIGNED로 바꿀 수 있습니다")
        if item.assignee_id == item.reviewer_id:
            raise InvalidTransition("담당자와 책임자는 같은 사람일 수 없습니다")
    # 확정 일정이 있으면 다시 열기 금지 — 일정 담당자가 먼저 취소 (contracts §3.4). 일정 테이블은 읽기만 함
    if (current, target) == (AIS.AUDIT_READY, AIS.COLLECTING) and _has_confirmed_schedule(session, item.id):
        raise InvalidTransition("확정된 일정이 있어 다시 열 수 없습니다. 일정을 먼저 취소하세요")
    if (current, target) == (AIS.QA_REVIEW, AIS.COLLECTING) and not reason:
        raise InvalidTransition("QA 반려에는 사유가 필요합니다")
    unrestricted = frozenset(unrestricted_scope_fields)
    scope_payload = {}
    if (current, target) == (AIS.DRAFT, AIS.CONFIRMED):
        scope_payload = _check_scope_on_confirm(item, unrestricted)
    elif unrestricted:
        raise InvalidTransition("'제한 없음' 확정은 DRAFT → CONFIRMED에서만 할 수 있습니다")

    item.status = target.value
    item.status_changed_at = func.now()  # 같은 트랜잭션 시각 (contracts §3.1)
    # 감사 대기를 떠나면 건별 QA 승인 기록을 비움 — 다시 오면 QA가 다시 판단 (2026-11-14, DB CHECK qa_approval_only_audit_ready)
    qa_approval_cleared = current == AIS.AUDIT_READY and item.qa_approved_at is not None
    if qa_approval_cleared:
        item.qa_approved_by = None
        item.qa_approved_at = None
    # 모든 상태 변경마다 1건 (contracts §6.1, #90). 아래 업무 이벤트(확정·QA 결정 등)는 그대로 함께 남김
    record_event(
        session, event_type=EventType.ACTION_ITEM_STATUS_CHANGED, actor=actor, entity_type="action_item",
        entity_id=item.id, audit_session_id=item.audit_session_id,
        payload={"before": current, "after": target, "reason": reason,
                 **({"qa_approval_cleared": True} if qa_approval_cleared else {})},
    )  # fmt: skip
    event = ACTION_ITEM_EVENTS[(current, target)]
    if event is not None:
        payload = {"before": current, "after": target, "reason": reason, **scope_payload}
        if event == EventType.QA_REVIEW_DECIDED:
            payload["decision"] = "APPROVED" if target == AIS.AUDIT_READY else "REJECTED"
        record_event(
            session,
            event_type=event,
            actor=actor,
            entity_type="action_item",
            entity_id=item.id,
            audit_session_id=item.audit_session_id,
            payload=payload,
        )
    session.flush()  # row_version 증가와 동시 수정 충돌을 여기서 확인
    return item


def _has_confirmed_schedule(session: Session, action_item_id: uuid.UUID) -> bool:
    return session.scalar(
        select(ScheduleSlot.id).where(
            ScheduleSlot.action_item_id == action_item_id, ScheduleSlot.status == ScheduleSlotStatus.CONFIRMED.value
        ).limit(1)
    ) is not None  # fmt: skip


def decide_review(
    session: Session,
    action_item_id: uuid.UUID,
    *,
    approve: bool,
    actor: ActorContext,
    expected_row_version: int | None = None,
    reason: str | None = None,
) -> ActionItem:
    """책임자 검토(QA_REVIEW) 결정: 승인 → AUDIT_READY, 반려 → COLLECTING(사유 필수).

    그 Action Item의 책임자(reviewer_id)만 결정할 수 있습니다 (P6, 2026-11-09 ADR-011 확정). 아니면 403.
    AUDIT_READY는 외부 공개 승인이 아닙니다 (contracts §4.4).

    OTHER 티켓 (contracts §4.3) — 모두 같은 트랜잭션:
    - 승인: 책임자 단계에서 만든 OTHER 중 RECHECK인 것을 RESOLVED. 아직 고치지 않은(RECHECK 전) OTHER는 그대로 막음
    - 반려: RECHECK인 것을 FIX_IN_PROGRESS로 되돌리고, 이번 반려 사유로 OTHER 티켓 1건을 새로 만듦
    """
    item = session.get(ActionItem, action_item_id)
    if item is None:
        raise NotFound(f"Action Item {action_item_id}이(가) 없습니다")
    ensure_item_reviewer(item.reviewer_id, actor)
    _check_version("Action Item", item.row_version, expected_row_version)
    if item.status != AIS.QA_REVIEW.value:
        raise InvalidTransition(f"책임자 검토는 QA_REVIEW에서만 결정할 수 있습니다 (현재 {item.status})")
    if not approve and not (reason and reason.strip()):
        raise InvalidTransition("QA 반려에는 사유가 필요합니다")
    waiting = other_tickets(session, item.id, TicketCreatedStage.REVIEWER, ETS.RECHECK)
    for ticket in waiting:
        transition_error_ticket(session, ticket.id, ETS.RESOLVED if approve else ETS.FIX_IN_PROGRESS, actor=actor,
                                reason="책임자 승인" if approve else reason)  # fmt: skip
    target = AIS.AUDIT_READY if approve else AIS.COLLECTING
    item = transition_action_item(session, action_item_id, target, actor=actor,
                                  expected_row_version=expected_row_version, reason=reason)  # fmt: skip
    if not approve:
        create_other_ticket(session, action_item_id=item.id, stage=TicketCreatedStage.REVIEWER, reason=reason, actor=actor)
    return item


# ---------------------------------------------------------------------------
# Error Ticket
# ---------------------------------------------------------------------------


def create_error_ticket(
    session: Session,
    *,
    action_item_id: uuid.UUID,
    error_code: RuleErrorCode | str,
    severity: Severity | str,
    rule_id: str,
    rule_set_version: str,
    message: str,
    actor: ActorContext,
    document_id: uuid.UUID | None = None,
    assigned_department: str | None = None,
) -> ErrorTicket:
    """Rule Engine finding 1건으로 Error Ticket을 만들고 ERROR_TICKET_CREATED를 기록합니다.

    OTHER는 사람이 만드는 티켓이라 여기서 받지 않습니다 → create_other_ticket.
    """
    if RuleErrorCode(error_code) == RuleErrorCode.OTHER:
        raise ValueError("OTHER 티켓은 create_other_ticket으로만 만듭니다 (Rule Engine은 OTHER를 내지 않음)")
    item = session.get(ActionItem, action_item_id)
    if item is None:
        raise NotFound(f"Action Item {action_item_id}이(가) 없습니다")
    ensure_session_open(session, item.audit_session_id)
    ticket = ErrorTicket(
        action_item_id=action_item_id,
        document_id=document_id,
        error_code=RuleErrorCode(error_code).value,
        severity=Severity(severity).value,
        rule_id=rule_id,
        rule_set_version=rule_set_version,
        message=message,
        status=ETS.OPEN.value,
        assigned_department=assigned_department,
    )
    session.add(ticket)
    session.flush()
    record_event(
        session,
        event_type=EventType.ERROR_TICKET_CREATED,
        actor=actor,
        entity_type="error_ticket",
        entity_id=ticket.id,
        audit_session_id=item.audit_session_id,
        payload={
            "action_item_id": action_item_id,
            "error_code": ticket.error_code,
            "severity": ticket.severity,
            "rule_id": rule_id,
            "rule_set_version": rule_set_version,
            "document_id": document_id,
        },
    )
    return ticket


OTHER_RULE_ID = "HUMAN"  # 규칙이 아니라 사람이 만든 티켓 표시 (rule_id·rule_set_version은 NOT NULL)


def _origin(ticket: ErrorTicket) -> dict:
    """OTHER 티켓의 만든 단계·사람·사유 (contracts §4.3 기록 항목). 다른 티켓은 빈 dict.

    티켓을 만든 사유는 'ticket_reason', 상태 변경 사유는 'reason'으로 나눕니다 (2026-11-09 최윤지 합의).
    """
    if ticket.error_code != RuleErrorCode.OTHER.value:
        return {}
    return {"created_stage": ticket.created_stage, "created_by": ticket.created_by, "ticket_reason": ticket.ticket_reason}


def create_other_ticket(
    session: Session,
    *,
    action_item_id: uuid.UUID,
    stage: TicketCreatedStage | str,
    reason: str | None,
    actor: ActorContext,
    document_id: uuid.UUID | None = None,
) -> ErrorTicket:
    """사람이 지적한 문제로 OTHER 티켓(BLOCKING)을 만들고 ERROR_TICKET_CREATED를 기록합니다 (contracts §4.3).

    재검증으로 자동 해결되지 않습니다. 담당자가 고쳐 RECHECK로 옮기면, 만든 단계의 결정으로 닫힙니다
    (REVIEWER → decide_review, ASSIGNEE → 담당자 제출 submit_evidence).
    2026-11-13: 만들자마자 그 건의 부서로 배정해 FIX_IN_PROGRESS까지 옮깁니다 (전이마다 기록) — 사람이 '부서 배정'·'수정 중'을
    누르지 않고, 고친 뒤 '재검증 요청'(수정 완료)만 누릅니다. 부서 = 그 건의 배정 부서, 없으면 담당자의 부서, 둘 다 없으면 OPEN.
    """
    if not (reason and reason.strip()):
        raise InvalidTransition("OTHER 티켓에는 사유가 필요합니다")
    item = session.get(ActionItem, action_item_id)
    if item is None:
        raise NotFound(f"Action Item {action_item_id}이(가) 없습니다")
    ensure_session_open(session, item.audit_session_id)
    ticket = ErrorTicket(
        action_item_id=action_item_id, document_id=document_id, error_code=RuleErrorCode.OTHER.value,
        severity=Severity.BLOCKING.value, rule_id=OTHER_RULE_ID, rule_set_version=OTHER_RULE_ID, message=reason,
        status=ETS.OPEN.value, created_stage=TicketCreatedStage(stage).value, created_by=actor.actor_id, ticket_reason=reason,
    )  # fmt: skip
    session.add(ticket)
    session.flush()
    record_event(
        session, event_type=EventType.ERROR_TICKET_CREATED, actor=actor, entity_type="error_ticket",
        entity_id=ticket.id, audit_session_id=item.audit_session_id,
        payload={"action_item_id": action_item_id, "error_code": ticket.error_code, "severity": ticket.severity,
                 "rule_id": ticket.rule_id, "rule_set_version": ticket.rule_set_version, "document_id": document_id,
                 **_origin(ticket)},
    )  # fmt: skip
    department = session.scalar(
        select(DepartmentAssignment.department_code).where(DepartmentAssignment.action_item_id == action_item_id)
        .order_by(DepartmentAssignment.department_code).limit(1)
    )  # fmt: skip
    if not department and item.assignee_id:
        assignee = session.get(Person, item.assignee_id)
        department = assignee.department_code if assignee else None
    if department:
        transition_error_ticket(session, ticket.id, ETS.ASSIGNED, actor=actor, assigned_department=department, reason="자동 배정")
        transition_error_ticket(session, ticket.id, ETS.FIX_IN_PROGRESS, actor=actor, reason="자동 배정")
    return ticket


# 담당자가 문제를 보고할 수 있는 상태 = 제출 전 (contracts §4.3 담당자 단계)
REPORTABLE_BY_ASSIGNEE = frozenset({AIS.ASSIGNED, AIS.COLLECTING})


def report_assignee_problem(
    session: Session,
    action_item_id: uuid.UUID,
    *,
    reason: str,
    actor: ActorContext,
    document_id: uuid.UUID | None = None,
) -> ErrorTicket:
    """담당자 '문제 보고' → 담당자 단계 OTHER 티켓 (POST /action-items/{id}/error-tickets).

    순서: Action Item 존재(404) → 그 건의 담당자인지(403 NOT_ITEM_ASSIGNEE) → 제출 전 상태인지(409)
    → 사유(409) → 문서를 지정했으면 검색 허용 범위 안의 등록 문서인지(403 OUTSIDE_ACL_SCOPE, 없는 문서도 같은 403).
    고쳐서 RECHECK로 옮긴 뒤 담당자가 다시 제출하면 RESOLVED (submit_evidence).
    """
    item = session.get(ActionItem, action_item_id)
    if item is None:
        raise NotFound(f"Action Item {action_item_id}이(가) 없습니다")
    ensure_item_assignee(item.assignee_id, actor)
    ensure_session_open(session, item.audit_session_id)
    if AIS(item.status) not in REPORTABLE_BY_ASSIGNEE:
        raise InvalidTransition(f"Action Item이 {item.status} 상태라 문제를 보고할 수 없습니다 (ASSIGNED·COLLECTING만)")
    if document_id is not None:
        ensure_document_access(actor)
        try:
            allowed = search_allowed_document_ids(session, actor, item)
        except AclDenied as exc:
            raise ActorRejected("OUTSIDE_ACL_SCOPE", "검색 허용 범위 밖의 문서입니다") from exc
        if document_id not in allowed:
            raise ActorRejected("OUTSIDE_ACL_SCOPE", "검색 허용 범위 밖의 문서입니다")
    return create_other_ticket(session, action_item_id=item.id, stage=TicketCreatedStage.ASSIGNEE, reason=reason,
                               actor=actor, document_id=document_id)  # fmt: skip


def transition_error_ticket(
    session: Session,
    ticket_id: uuid.UUID,
    to_status: ETS | str,
    *,
    actor: ActorContext,
    expected_row_version: int | None = None,
    reason: str | None = None,
    assigned_department: str | None = None,
) -> ErrorTicket:
    """Error Ticket 상태를 바꾸고 ERROR_TICKET_STATUS_CHANGED를 기록합니다."""
    if actor.role == Role.ADMIN.value:  # ADMIN은 업무 행동 금지 (contracts §1) — 2026-11-10 최윤지 통합 검증, 유수환 최소 수정
        raise ActorRejected("ROLE_NOT_ALLOWED", f"{actor.role} 역할은 업무 행동을 할 수 없습니다 (인원 관리 전용, contracts §1)")
    ticket = session.get(ErrorTicket, ticket_id, with_for_update=True)
    if ticket is None:
        raise NotFound(f"Error Ticket {ticket_id}이(가) 없습니다")
    _check_version("Error Ticket", ticket.row_version, expected_row_version)

    item = session.get(ActionItem, ticket.action_item_id)
    ensure_session_open(session, item.audit_session_id)  # 종료된 감사는 티켓 변경 금지 (contracts §3.5)
    current, target = ETS(ticket.status), ETS(to_status)
    if target not in ERROR_TICKET_TRANSITIONS[current]:
        raise InvalidTransition(f"Error Ticket을 {current}에서 {target}(으)로 바꿀 수 없습니다")
    if target == ETS.REJECTED and not reason:
        raise InvalidTransition("티켓을 REJECTED로 종결하려면 사유가 필요합니다")
    if target == ETS.ASSIGNED:
        department = assigned_department or ticket.assigned_department
        if not department:
            raise InvalidTransition("ASSIGNED로 바꾸려면 담당 부서가 필요합니다")
        ticket.assigned_department = department

    ticket.status = target.value
    record_event(
        session,
        event_type=EventType.ERROR_TICKET_STATUS_CHANGED,
        actor=actor,
        entity_type="error_ticket",
        entity_id=ticket.id,
        audit_session_id=item.audit_session_id,
        payload={"before": current, "after": target, "reason": reason, "assigned_department": ticket.assigned_department,
                 **_origin(ticket)},  # fmt: skip
    )
    session.flush()
    return ticket
