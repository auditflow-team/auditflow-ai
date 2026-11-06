"""담당자·책임자 자동 배정 (담당: 유수환). contracts §3.1 "담당자·책임자 배정", proposal-people-registry.md.

확정(CONFIRMED) → 부서 매핑(master_data.departments_for) → 기본 담당자 표(default_assignees) →
그 담당자의 등록 책임자(people.reviewer_id) → ASSIGNED.

- 배정할 때 값을 Action Item에 **그대로 저장**합니다. 나중에 등록표가 바뀌어도 이미 배정된 Action Item은 바뀌지 않습니다.
- 기본 담당자나 그 책임자가 비활성·역할 없음이면 **다른 사람을 자동으로 고르지 않고** 409 DEFAULT_ASSIGNEE_UNAVAILABLE.
- 부서 매핑은 LLM이 아니라 Python 표로 정합니다 (contracts §0-4, ADR-004).
- 상태 전이는 상태 머신(신예림)을 거칩니다. CONFIRMED→ASSIGNED는 상태 머신이 이벤트를 남기지 않으므로
  여기서 DEPARTMENT_ASSIGNED(적용 규칙·담당자·책임자 포함)를 기록합니다 (contracts §6.1).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import ActionItemStatus as AIS
from app.db.models import ActionItem, DefaultAssignee, DepartmentAssignment, Person
from app.governance.audit_trail import ActorContext, EventType, record_event
from app.governance.state_machine import InvalidTransition, NotFound, transition_action_item
from app.master_data import FALLBACK_EVIDENCE_CODE, departments_for

ASSIGNMENT_RULE_VERSION = "2026-11-06.v1"


class AssignmentError(Exception):
    error_code = "ASSIGNMENT_ERROR"
    http_status = 409

    def __init__(self, message: str, *, reason: str | None = None):
        super().__init__(message)
        self.reason = reason


class DefaultAssigneeUnavailable(AssignmentError):
    """기본 담당자·책임자를 배정할 수 없음 (contracts §4.5). 자동으로 다른 사람을 고르지 않습니다."""

    error_code = "DEFAULT_ASSIGNEE_UNAVAILABLE"
    http_status = 409


class DepartmentSplitRequired(AssignmentError):
    """증빙 코드가 서로 다른 부서로 갑니다 → DRAFT에서 Action Item을 나눠야 함 (contracts §3.1, 422)."""

    error_code = "VALIDATION_ERROR"
    http_status = 422


def _active_with_role(person: Person | None, role: str) -> bool:
    return person is not None and person.active and role in person.roles


def resolve_assignment(session: Session, evidence_type_codes: Iterable[str]) -> dict:
    """증빙 코드 → 부서·규칙·담당자·책임자. DB에 쓰지 않습니다 (미리 보기·테스트에 씀)."""
    codes = list(evidence_type_codes)
    depts = departments_for(codes)
    if len(depts) != 1:
        raise DepartmentSplitRequired(
            f"서로 다른 부서로 가는 증빙이 섞여 있습니다 {[d for d, _ in depts]} — DRAFT에서 Action Item을 나눠 주세요",
            reason="MULTIPLE_DEPARTMENTS",
        )
    [(department_code, rule_id)] = depts

    # 기본 담당자는 첫 번째 증빙 코드 기준 (코드가 없으면 fallback 코드). 같은 부서라 보통 같은 사람입니다.
    default_code = codes[0] if codes else FALLBACK_EVIDENCE_CODE
    row = session.get(DefaultAssignee, default_code)
    if row is None:
        raise DefaultAssigneeUnavailable(f"증빙 코드 {default_code}의 기본 담당자가 없습니다", reason="NO_DEFAULT_ASSIGNEE")
    assignee = session.get(Person, row.person_id)
    if not _active_with_role(assignee, "ASSIGNEE"):
        raise DefaultAssigneeUnavailable(
            f"기본 담당자 {row.person_id}가 비활성이거나 ASSIGNEE 역할이 없습니다", reason="ASSIGNEE_UNAVAILABLE"
        )
    if assignee.department_code != department_code:
        raise DefaultAssigneeUnavailable(
            f"기본 담당자 {assignee.person_id}의 부서({assignee.department_code})가 매핑 부서({department_code})와 다릅니다",
            reason="DEPARTMENT_MISMATCH",
        )
    reviewer = session.get(Person, assignee.reviewer_id) if assignee.reviewer_id else None
    if not _active_with_role(reviewer, "REVIEWER") or reviewer.person_id == assignee.person_id:
        raise DefaultAssigneeUnavailable(
            f"담당자 {assignee.person_id}의 등록 책임자가 없거나 비활성·REVIEWER 역할 없음입니다", reason="REVIEWER_UNAVAILABLE"
        )
    return {
        "department_code": department_code,
        "rule_id": rule_id,
        "default_assignee_code": default_code,
        "assignee_id": assignee.person_id,
        "reviewer_id": reviewer.person_id,
    }


def assign_action_item(
    session: Session, action_item_id: uuid.UUID, *, actor: ActorContext, expected_row_version: int | None = None
) -> ActionItem:
    """CONFIRMED Action Item에 부서·담당자·책임자를 배정하고 ASSIGNED로 바꿉니다. commit은 호출자가 합니다."""
    item = session.get(ActionItem, action_item_id, with_for_update=True)
    if item is None:
        raise NotFound(f"Action Item {action_item_id}이(가) 없습니다")
    if item.status != AIS.CONFIRMED.value:
        raise InvalidTransition(f"Action Item이 {item.status} 상태라 배정할 수 없습니다 (CONFIRMED만)")
    if session.scalar(select(DepartmentAssignment).where(DepartmentAssignment.action_item_id == item.id)):
        raise InvalidTransition("이미 부서가 배정된 Action Item입니다")

    plan = resolve_assignment(session, item.evidence_type_codes)
    session.add(DepartmentAssignment(action_item_id=item.id, department_code=plan["department_code"], rule_id=plan["rule_id"]))
    item.assignee_id = plan["assignee_id"]  # 등록표 값을 그대로 저장
    item.reviewer_id = plan["reviewer_id"]
    transition_action_item(session, item.id, AIS.ASSIGNED, actor=actor, expected_row_version=expected_row_version)
    record_event(
        session,
        event_type=EventType.DEPARTMENT_ASSIGNED,
        actor=actor,
        entity_type="action_item",
        entity_id=item.id,
        audit_session_id=item.audit_session_id,
        payload={**plan, "evidence_type_codes": list(item.evidence_type_codes), "assignment_rule_version": ASSIGNMENT_RULE_VERSION},
    )
    session.flush()
    return item


def confirm_and_assign(
    session: Session,
    action_item_id: uuid.UUID,
    *,
    actor: ActorContext,
    unrestricted_scope_fields: Iterable[str] = (),
    expected_row_version: int | None = None,
) -> ActionItem:
    """확인 화면의 '확정': DRAFT→CONFIRMED(범위 '제한 없음' 확인은 상태 머신) 후 바로 배정 → ASSIGNED."""
    item = transition_action_item(
        session, action_item_id, AIS.CONFIRMED, actor=actor,
        expected_row_version=expected_row_version, unrestricted_scope_fields=unrestricted_scope_fields,
    )  # fmt: skip
    session.flush()  # row_version이 올라간 뒤 배정
    return assign_action_item(session, item.id, actor=actor)


# 담당자·책임자가 있어야 하는 상태 (ASSIGNED 이후)
_HAS_PEOPLE = frozenset(AIS) - {AIS.DRAFT, AIS.CONFIRMED}


def needs_reassignment_map(session: Session, items: Iterable[ActionItem]) -> dict[uuid.UUID, bool]:
    """조회할 때 계산하는 표시 (contracts §3.1, 저장하지 않음). 담당자나 책임자가 비활성이면 True.

    상태값이 아닙니다. 상태 머신을 바꾸지 않습니다.
    """
    items = list(items)
    ids = {pid for i in items for pid in (i.assignee_id, i.reviewer_id) if pid}
    active = {p.person_id: p.active for p in session.scalars(select(Person).where(Person.person_id.in_(ids)))} if ids else {}
    out: dict[uuid.UUID, bool] = {}
    for i in items:
        if AIS(i.status) not in _HAS_PEOPLE:
            out[i.id] = False
            continue
        people = [pid for pid in (i.assignee_id, i.reviewer_id) if pid]
        out[i.id] = any(not active.get(pid, False) for pid in people)
    return out


def needs_reassignment(session: Session, item: ActionItem) -> bool:
    return needs_reassignment_map(session, [item])[item.id]
