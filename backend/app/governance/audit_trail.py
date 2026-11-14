"""Audit Trail 기록·조회 인터페이스 (contracts §5-D, §6, 담당: 신예림).

모든 담당자는 이 모듈로만 Audit Trail을 기록합니다. audit_events 테이블에 직접 쓰지 않습니다.

사용 예 (업무 변경과 같은 트랜잭션 안에서):

    with Session(engine) as s, s.begin():
        item.status = "CONFIRMED"
        record_event(
            s,
            event_type=EventType.ACTION_ITEM_CONFIRMED,
            actor=ActorContext("demo-user", "FRONT_ROOM", None),
            entity_type="action_item",
            entity_id=item.id,
            audit_session_id=item.audit_session_id,
            payload={"before": "DRAFT", "after": "CONFIRMED"},
        )

record_event는 commit하지 않고 호출자의 트랜잭션에 기록을 추가만 합니다.
그래서 업무 변경과 기록은 함께 저장되거나 함께 취소됩니다.
기록에 실패하면 업무 변경도 완료되지 않습니다 (contracts §5-D 조건, PROPOSED).
"""

from __future__ import annotations

import dataclasses
import enum
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AuditEvent


class EventType(StrEnum):
    """contracts §6.1 — 기록 대상 CONFIRMED / 이벤트 이름 PROPOSED.

    목록에 없는 이름은 기록할 수 없습니다. 새 이벤트가 필요하면 contracts §6.1을 먼저 갱신합니다.
    """

    AUDIT_REQUEST_CREATED = "AUDIT_REQUEST_CREATED"
    ACTION_ITEMS_EXTRACTED = "ACTION_ITEMS_EXTRACTED"
    ACTION_ITEM_EDITED = "ACTION_ITEM_EDITED"
    ACTION_ITEM_CONFIRMED = "ACTION_ITEM_CONFIRMED"
    ACTION_ITEM_STATUS_CHANGED = "ACTION_ITEM_STATUS_CHANGED"  # 모든 상태 변경마다 1건 (#90 합의)
    DEPARTMENT_ASSIGNED = "DEPARTMENT_ASSIGNED"
    ASSIGNEE_CHANGED = "ASSIGNEE_CHANGED"  # 2026-11-06 합의 (#47, P5)
    # 인원 관리 (관리자 API, 유수환) — 2026-11-06 합의 (#64, docs/proposal-people-registry.md §5)
    PERSON_REGISTERED = "PERSON_REGISTERED"
    PERSON_UPDATED = "PERSON_UPDATED"
    PERSON_DEACTIVATED = "PERSON_DEACTIVATED"
    DEFAULT_ASSIGNEE_CHANGED = "DEFAULT_ASSIGNEE_CHANGED"
    SEARCH_EXECUTED = "SEARCH_EXECUTED"
    EVIDENCE_ANSWER_GENERATED = "EVIDENCE_ANSWER_GENERATED"  # 근거 기반 참고 답변 처리 종료 (생성 성공 여부 무관), 2026-11-11 최윤지·신예림 합의
    EVIDENCE_SELECTED = "EVIDENCE_SELECTED"
    EVIDENCE_EXCLUDED = "EVIDENCE_EXCLUDED"
    EVIDENCE_ATTACHED = "EVIDENCE_ATTACHED"
    EVIDENCE_UPLOADED = "EVIDENCE_UPLOADED"  # 담당자가 PDF를 올려 문서로 등록 (2026-11-13)
    EVIDENCE_SUBMITTED = "EVIDENCE_SUBMITTED"
    VALIDATION_RUN = "VALIDATION_RUN"
    EVIDENCE_PRECHECKED = "EVIDENCE_PRECHECKED"  # 미리 검사 실행 (최종 판정 아님), 2026-11-09 최윤지 동의
    ERROR_TICKET_CREATED = "ERROR_TICKET_CREATED"
    ERROR_TICKET_STATUS_CHANGED = "ERROR_TICKET_STATUS_CHANGED"
    QA_REVIEW_DECIDED = "QA_REVIEW_DECIDED"
    RELEASE_APPROVED = "RELEASE_APPROVED"
    RELEASE_APPROVAL_REVOKED = "RELEASE_APPROVAL_REVOKED"
    RELEASE_GATE_EVALUATED = "RELEASE_GATE_EVALUATED"
    EXPORT_REQUESTED = "EXPORT_REQUESTED"
    EXPORT_COMPLETED = "EXPORT_COMPLETED"
    EXPORT_BLOCKED = "EXPORT_BLOCKED"
    DOCUMENT_VIEWED = "DOCUMENT_VIEWED"
    SCHEDULE_CONFIRMED = "SCHEDULE_CONFIRMED"  # 일정 (§3.4, #90 합의, 기록 호출은 유수환 API)
    SCHEDULE_CANCELLED = "SCHEDULE_CANCELLED"
    ACCESS_DENIED = "ACCESS_DENIED"
    DOCUMENT_PRESENTED = "DOCUMENT_PRESENTED"  # Front Room 문서 제시, 2026-11-06 합의 (#47, P7)
    FRONT_ROOM_RESULT_RECORDED = "FRONT_ROOM_RESULT_RECORDED"  # 2026-11-06 합의 (#47, P8)
    AUDIT_SESSION_STARTED = "AUDIT_SESSION_STARTED"
    AUDIT_SESSION_CLOSED = "AUDIT_SESSION_CLOSED"
    NOTIFICATION_SENT = "NOTIFICATION_SENT"
    ESCALATION_TRIGGERED = "ESCALATION_TRIGGERED"


@dataclass(frozen=True)
class ActorContext:
    """contracts §1 ActorContext. role 값 목록은 TBD라 빈 문자열만 막습니다."""

    actor_id: str
    role: str
    department_code: str | None = None


class AuditTrailError(ValueError):
    pass


def to_json_value(value: Any) -> Any:
    """payload를 JSONB에 저장할 수 있는 값으로 바꿉니다.

    UUID·날짜·Enum·dataclass(DocRef 등)를 문자열·dict로 바꾸고,
    바꿀 수 없는 값은 조용히 str()로 넘기지 않고 오류로 알립니다.
    """
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_json_value(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        out = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise AuditTrailError(f"payload의 key는 문자열이어야 합니다: {key!r}")
            out[key] = to_json_value(item)
        return out
    if isinstance(value, (list, tuple, set, frozenset)):
        items = sorted(value, key=str) if isinstance(value, (set, frozenset)) else value
        return [to_json_value(item) for item in items]
    raise AuditTrailError(f"payload에 저장할 수 없는 값입니다: {type(value).__name__}")


def record_event(
    session: Session,
    *,
    event_type: EventType | str,
    actor: ActorContext,
    entity_type: str,
    entity_id: uuid.UUID | str,
    audit_session_id: uuid.UUID | None = None,
    payload: Mapping[str, Any] | None = None,
) -> AuditEvent:
    """이벤트 1건을 호출자의 트랜잭션에 추가합니다. commit은 호출자가 합니다."""
    try:
        event_type = EventType(event_type)
    except ValueError as exc:
        raise AuditTrailError(
            f"contracts §6.1에 없는 이벤트입니다: {event_type!r}. 새 이벤트는 contracts를 먼저 갱신하세요."
        ) from exc
    if not actor.actor_id or not actor.role:
        raise AuditTrailError("actor_id와 role은 비어 있을 수 없습니다")
    if not entity_type or not str(entity_id):
        raise AuditTrailError("entity_type과 entity_id는 비어 있을 수 없습니다")

    event = AuditEvent(
        event_type=event_type.value,
        actor_id=actor.actor_id,
        actor_role=actor.role,
        actor_department_code=actor.department_code,
        audit_session_id=audit_session_id,
        entity_type=entity_type,
        entity_id=str(entity_id),
        payload=to_json_value(dict(payload or {})),
    )
    session.add(event)
    session.flush()  # 여기서 DB 오류(길이 초과 등)가 나면 호출자의 트랜잭션도 실패함
    return event


def _filtered(
    stmt,
    *,
    audit_session_id: uuid.UUID | None,
    entity_type: str | None,
    entity_id: uuid.UUID | str | None,
    event_types: list[EventType] | None,
):
    if audit_session_id is not None:
        stmt = stmt.where(AuditEvent.audit_session_id == audit_session_id)
    if entity_type is not None:
        stmt = stmt.where(AuditEvent.entity_type == entity_type)
    if entity_id is not None:
        stmt = stmt.where(AuditEvent.entity_id == str(entity_id))
    if event_types:
        stmt = stmt.where(AuditEvent.event_type.in_([EventType(t).value for t in event_types]))
    return stmt


def list_events(
    session: Session,
    *,
    audit_session_id: uuid.UUID | None = None,
    entity_type: str | None = None,
    entity_id: uuid.UUID | str | None = None,
    event_types: list[EventType] | None = None,
    newest_first: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[AuditEvent]:
    """기록 순서(기본: 오래된 것부터, newest_first=True면 최신부터)대로 조회합니다. 목록 API(contracts §2 limit/offset)에서 씁니다."""
    if not 1 <= limit <= 500:
        raise AuditTrailError("limit은 1~500 사이여야 합니다")
    order = AuditEvent.id.desc() if newest_first else AuditEvent.id
    stmt = _filtered(
        select(AuditEvent).order_by(order), audit_session_id=audit_session_id, entity_type=entity_type,
        entity_id=entity_id, event_types=event_types,
    )  # fmt: skip
    return list(session.scalars(stmt.limit(limit).offset(offset)))


def count_events(
    session: Session,
    *,
    audit_session_id: uuid.UUID | None = None,
    entity_type: str | None = None,
    entity_id: uuid.UUID | str | None = None,
    event_types: list[EventType] | None = None,
) -> int:
    """list_events와 같은 조건의 전체 건수 (목록 응답의 total)."""
    stmt = _filtered(
        select(func.count()).select_from(AuditEvent), audit_session_id=audit_session_id,
        entity_type=entity_type, entity_id=entity_id, event_types=event_types,
    )  # fmt: skip
    return session.scalar(stmt)
