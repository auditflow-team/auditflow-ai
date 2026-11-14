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
from app.db.enums import Role
from app.db.models import ActionItem, DefaultAssignee, DepartmentAssignment, Person
from app.governance.actor_check import ActorRejected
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
    # 2026-11-13 (유수환 결정, 팀 확인): 부서가 다른 증빙도 한 Action Item에 넣을 수 있음. 관련 부서는 모두 기록하고,
    # 담당 부서·담당자·책임자는 첫 번째 증빙 코드 기준 (코드가 없으면 fallback 코드)
    depts = departments_for(codes)
    default_code = codes[0] if codes else FALLBACK_EVIDENCE_CODE
    [(department_code, rule_id)] = departments_for(codes[:1])  # 코드가 없으면 fallback 부서·규칙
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
        "departments": [department_code] + [d for d, _ in depts if d != department_code],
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
    rules = dict(departments_for(item.evidence_type_codes or []))
    for dept in plan["departments"]:
        session.add(DepartmentAssignment(action_item_id=item.id, department_code=dept, rule_id=rules.get(dept, plan["rule_id"])))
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


# ---------- 담당자 변경 · 비활성 인원 재배정 (contracts §3.1, P5, proposal-people-registry.md §4) ----------

# 담당자를 바꿀 수 있는 상태. 제출(SUBMITTED) 이후에는 고른 증빙·Error Ticket의 주인이 꼬이므로 막습니다 (P5)
REASSIGNABLE_STATUSES = frozenset({AIS.ASSIGNED, AIS.COLLECTING})
REASON_MAX_LENGTH = 500


class ReassignInvalid(AssignmentError):
    """고른 사람이나 사유가 규칙에 맞지 않음 (422 VALIDATION_ERROR + reason)."""

    error_code = "VALIDATION_ERROR"
    http_status = 422


class ReassignNotAllowedNow(AssignmentError):
    """지금 상태·상황에서는 바꿀 수 없음 (409 INVALID_STATE_TRANSITION + reason)."""

    error_code = "INVALID_STATE_TRANSITION"
    http_status = 409


class ReassignVersionConflict(AssignmentError):
    error_code = "ROW_VERSION_CONFLICT"
    http_status = 409


def _is_active(session: Session, person_id: str | None) -> bool:
    person = session.get(Person, person_id) if person_id else None
    return person is not None and person.active


def _item_department(session: Session, item: ActionItem) -> str | None:
    return session.scalar(select(DepartmentAssignment.department_code).where(DepartmentAssignment.action_item_id == item.id))


def _registered_reviewer(session: Session, assignee: Person) -> Person:
    """새 담당자의 등록 책임자. 없거나 쓸 수 없으면 바꾸지 않습니다 (자동으로 다른 사람을 고르지 않음)."""
    reviewer = session.get(Person, assignee.reviewer_id) if assignee.reviewer_id else None
    if not _active_with_role(reviewer, "REVIEWER") or reviewer.person_id == assignee.person_id:
        raise ReassignInvalid(
            f"{assignee.person_id}의 등록 책임자가 없거나 비활성·REVIEWER 역할 없음입니다", reason="REVIEWER_UNAVAILABLE"
        )
    return reviewer


def _check_new_assignee(session: Session, item: ActionItem, new_assignee_id: str | None) -> Person:
    if not new_assignee_id:
        raise ReassignInvalid("새 담당자를 골라 주세요", reason="NEW_ASSIGNEE_REQUIRED")
    if new_assignee_id == item.assignee_id:
        raise ReassignInvalid("지금 담당자와 같은 사람입니다", reason="SAME_ASSIGNEE")
    person = session.get(Person, new_assignee_id)
    if not _active_with_role(person, "ASSIGNEE"):
        raise ReassignInvalid(f"{new_assignee_id}은(는) 등록되지 않았거나 비활성·ASSIGNEE 역할 없음입니다", reason="ASSIGNEE_UNAVAILABLE")
    # 다른 부서 사람으로 바꾸는 경우는 TBD (contracts §9) → MVP는 같은 부서만
    department = _item_department(session, item)
    if person.department_code != department:
        raise ReassignInvalid(
            f"같은 부서({department})의 담당자만 고를 수 있습니다 ({new_assignee_id}: {person.department_code})",
            reason="DEPARTMENT_MISMATCH",
        )
    return person


def reassign_action_item(
    session: Session,
    action_item_id: uuid.UUID,
    *,
    actor: ActorContext,
    new_assignee_id: str | None,
    reason: str,
    expected_row_version: int | None = None,
) -> ActionItem:
    """담당자 변경과 비활성 인원 재배정. 상태는 바꾸지 않고(status_changed_at 그대로) ASSIGNEE_CHANGED를 남깁니다.

    누가 할 수 있나 (contracts §3.1, 2026-11-06 합의):
    - ASSIGNEE: 그 Action Item의 **현재 담당자 본인**만. 새 담당자를 고르고, 책임자는 새 담당자의 등록 책임자로 자동으로 바뀜
    - BACK_ROOM_LEAD: 담당자나 책임자가 **비활성일 때만**
        · 담당자가 비활성 → 새 담당자를 고름 (책임자는 위와 같이 자동)
        · 책임자만 비활성 → 담당자는 그대로, 책임자를 담당자의 현재 등록 책임자로 다시 지정 (new_assignee_id 없음)
    - 그 밖의 역할 → 403
    언제: ASSIGNED·COLLECTING에서만. commit은 호출자가 합니다.
    """
    reason = (reason or "").strip()
    if not reason:
        raise ReassignInvalid("변경 사유를 적어 주세요", reason="REASON_REQUIRED")
    if len(reason) > REASON_MAX_LENGTH:
        raise ReassignInvalid(f"사유는 {REASON_MAX_LENGTH}자 이하로 적어 주세요", reason="REASON_TOO_LONG")

    # 역할 확인은 대상 조회보다 먼저, 담당자 본인 확인은 상태 확인보다 먼저 (contracts §2: 403이 내부 상태를 드러내지 않게)
    if actor.role not in (Role.ASSIGNEE, Role.BACK_ROOM_LEAD):
        raise ActorRejected(
            "ROLE_NOT_ALLOWED", f"담당자 본인(ASSIGNEE) 또는 BACK_ROOM_LEAD만 담당자를 바꿀 수 있습니다 (요청 역할: {actor.role})"
        )
    item = session.get(ActionItem, action_item_id, with_for_update=True)
    if item is None:
        raise NotFound(f"Action Item {action_item_id}이(가) 없습니다")
    if actor.role == Role.ASSIGNEE:
        if not item.assignee_id or actor.actor_id != item.assignee_id:  # reason은 actor_check와 같은 값
            raise ActorRejected("NOT_ITEM_ASSIGNEE", "이 Action Item의 담당자 본인만 담당자를 바꿀 수 있습니다")
        trigger = "SELF"
    else:
        trigger = "INACTIVE_REASSIGN"

    if AIS(item.status) not in REASSIGNABLE_STATUSES:
        raise ReassignNotAllowedNow(
            f"{item.status} 상태에서는 담당자를 바꿀 수 없습니다 (ASSIGNED·COLLECTING만)", reason="STATUS_NOT_REASSIGNABLE"
        )
    if expected_row_version is not None and expected_row_version != item.row_version:
        raise ReassignVersionConflict("다른 사람이 먼저 바꿨습니다. 새로 불러온 뒤 다시 시도하세요")

    before = {"assignee_id": item.assignee_id, "reviewer_id": item.reviewer_id}
    if trigger == "SELF":
        assignee = _check_new_assignee(session, item, new_assignee_id)
        reviewer = _registered_reviewer(session, assignee)
    else:
        assignee_inactive = not _is_active(session, item.assignee_id)
        reviewer_inactive = not _is_active(session, item.reviewer_id)
        if not (assignee_inactive or reviewer_inactive):
            raise ReassignNotAllowedNow(
                "담당자와 책임자가 모두 활성이라 재배정할 필요가 없습니다. 담당자 본인이 바꿔야 합니다", reason="REASSIGNMENT_NOT_NEEDED"
            )
        if assignee_inactive:
            assignee = _check_new_assignee(session, item, new_assignee_id)
        else:
            if new_assignee_id not in (None, item.assignee_id):
                raise ReassignInvalid(
                    "담당자가 활성이라 담당자는 바꿀 수 없습니다. 책임자만 다시 지정합니다 (new_assignee_id 없이 보내세요)",
                    reason="ASSIGNEE_STILL_ACTIVE",
                )
            assignee = session.get(Person, item.assignee_id)
        reviewer = _registered_reviewer(session, assignee)  # 비활성인 지금 책임자는 여기서 다시 뽑히지 않음

    item.assignee_id = assignee.person_id
    item.reviewer_id = reviewer.person_id
    session.flush()  # row_version이 올라감 (낙관적 잠금)
    after = {"assignee_id": item.assignee_id, "reviewer_id": item.reviewer_id}
    record_event(
        session,
        event_type=EventType.ASSIGNEE_CHANGED,
        actor=actor,
        entity_type="action_item",
        entity_id=item.id,
        audit_session_id=item.audit_session_id,
        payload={"before": before, "after": after, "reason": reason, "trigger": trigger, "status": item.status},
    )
    return item
