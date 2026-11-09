"""QA Head 감사 종료 (담당: 신예림, contracts §3.5 합의).

- QA_HEAD만 종료합니다.
- 미완료(AUDIT_READY가 아닌 Action Item, 또는 열린 Error Ticket)가 있어도 종료할 수 있지만,
  acknowledge_incomplete=true와 사유가 없으면 IncompleteSession(409)으로 미완료 목록을 돌려줍니다.
- 종료와 AUDIT_SESSION_CLOSED 기록(미완료 목록·열린 티켓·사유)은 같은 트랜잭션입니다. commit은 호출자가 합니다.
- 종료 ≠ 공개 승인 (contracts §7-8). 종료해도 미승인 문서는 공개되지 않습니다.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.enums import ActionItemStatus as AIS
from app.db.enums import AuditSessionStatus, Role
from app.db.models import ActionItem, AuditSession, ErrorTicket
from app.governance.actor_check import require_role
from app.governance.audit_trail import ActorContext, EventType, record_event
from app.governance.state_machine import OPEN_TICKET_STATUSES, InvalidTransition, NotFound


@dataclass(frozen=True)
class IncompleteItem:
    action_item_id: uuid.UUID
    display_no: str | None
    status: str


class IncompleteSession(InvalidTransition):
    """미완료가 있는데 확인(acknowledge_incomplete + 사유)이 없음 → 409, details에 미완료 목록."""

    def __init__(self, incomplete: list[IncompleteItem], open_error_ticket_ids: list[uuid.UUID]):
        super().__init__("미완료 항목이 있습니다. 확인(acknowledge_incomplete)과 사유를 함께 보내면 종료할 수 있습니다")
        self.incomplete, self.open_error_ticket_ids = incomplete, open_error_ticket_ids


def incomplete_items(session: Session, audit_session_id: uuid.UUID) -> list[IncompleteItem]:
    rows = session.execute(
        select(ActionItem.id, ActionItem.display_no, ActionItem.status)
        .where(ActionItem.audit_session_id == audit_session_id, ActionItem.status != AIS.AUDIT_READY.value)
        .order_by(ActionItem.display_no.nulls_last(), ActionItem.created_at, ActionItem.id)
    )
    return [IncompleteItem(*r) for r in rows]


def open_error_ticket_ids(session: Session, audit_session_id: uuid.UUID) -> list[uuid.UUID]:
    return list(session.scalars(
        select(ErrorTicket.id).join(ActionItem, ActionItem.id == ErrorTicket.action_item_id)
        .where(ActionItem.audit_session_id == audit_session_id,
               ErrorTicket.status.in_([s.value for s in OPEN_TICKET_STATUSES]))
        .order_by(ErrorTicket.created_at, ErrorTicket.id)
    ))  # fmt: skip


def close_audit_session(
    session: Session,
    audit_session_id: uuid.UUID,
    *,
    actor: ActorContext,
    acknowledge_incomplete: bool = False,
    reason: str | None = None,
) -> AuditSession:
    """감사 세션을 종료합니다. 역할(403) → 존재(404) → 이미 종료(409) → 미완료 확인(409) 순서."""
    require_role(actor, Role.QA_HEAD)
    audit_session = session.get(AuditSession, audit_session_id, with_for_update=True)  # 변경 요청과 엇갈리지 않게 잠금
    if audit_session is None:
        raise NotFound(f"감사 세션이 없습니다: {audit_session_id}")
    if audit_session.status == AuditSessionStatus.CLOSED.value:
        raise InvalidTransition(f"이미 종료된 감사 세션입니다 ({audit_session.code})")
    incomplete = incomplete_items(session, audit_session.id)
    open_tickets = open_error_ticket_ids(session, audit_session.id)
    reason = reason.strip() if reason else None
    if (incomplete or open_tickets) and not (acknowledge_incomplete and reason):
        raise IncompleteSession(incomplete, open_tickets)

    audit_session.status = AuditSessionStatus.CLOSED.value
    audit_session.closed_by = actor.actor_id
    audit_session.closed_at = func.now()
    record_event(
        session, event_type=EventType.AUDIT_SESSION_CLOSED, actor=actor, entity_type="audit_session",
        entity_id=audit_session.id, audit_session_id=audit_session.id,
        payload={"incomplete": incomplete, "open_error_ticket_ids": open_tickets, "reason": reason,
                 "acknowledge_incomplete": acknowledge_incomplete},
    )  # fmt: skip
    session.flush()
    return audit_session
