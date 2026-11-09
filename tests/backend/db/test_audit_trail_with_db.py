"""Audit Trail 인터페이스 DB 통합 테스트."""

import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession
from app.governance.audit_trail import (
    ActorContext,
    AuditTrailError,
    EventType,
    list_events,
    record_event,
)
from support_people import test_auditor

ACTOR = ActorContext("demo-user", "FRONT_ROOM", None)


def _seed_item(engine) -> tuple[uuid.UUID, uuid.UUID]:
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="i", source="LLM")
        s.add(item)
        s.flush()
        return sess.id, item.id


def _count(engine) -> int:
    with Session(engine) as s:
        return s.scalar(select(func.count()).select_from(AuditEvent))


def test_event_is_saved_with_business_change(migrated_db):
    session_id, item_id = _seed_item(migrated_db)
    with Session(migrated_db) as s, s.begin():
        item = s.get(ActionItem, item_id)
        item.status = "CONFIRMED"
        record_event(
            s,
            event_type=EventType.ACTION_ITEM_CONFIRMED,
            actor=ACTOR,
            entity_type="action_item",
            entity_id=item_id,
            audit_session_id=session_id,
            payload={"before": "DRAFT", "after": "CONFIRMED"},
        )
    with Session(migrated_db) as s:
        [event] = list_events(s, entity_type="action_item", entity_id=item_id)
        assert event.event_type == "ACTION_ITEM_CONFIRMED"
        assert event.payload == {"before": "DRAFT", "after": "CONFIRMED"}
        assert event.audit_session_id == session_id
        assert s.get(ActionItem, item_id).status == "CONFIRMED"


def test_rollback_removes_both_change_and_event(migrated_db):
    _, item_id = _seed_item(migrated_db)
    before = _count(migrated_db)
    with pytest.raises(RuntimeError):
        with Session(migrated_db) as s, s.begin():
            s.get(ActionItem, item_id).status = "CONFIRMED"
            record_event(
                s, event_type=EventType.ACTION_ITEM_CONFIRMED, actor=ACTOR,
                entity_type="action_item", entity_id=item_id,
            )  # fmt: skip
            raise RuntimeError("업무 처리 중 오류")
    assert _count(migrated_db) == before
    with Session(migrated_db) as s:
        assert s.get(ActionItem, item_id).status == "DRAFT"


def test_failed_event_write_blocks_business_change(migrated_db):
    """기록이 실패하면 업무 변경도 완료되지 않아야 함 (contracts §5-D)."""
    _, item_id = _seed_item(migrated_db)
    too_long_actor = ActorContext("x" * 200, "FRONT_ROOM")  # actor_id 컬럼(64자) 초과 → DB 오류
    with pytest.raises(DBAPIError):
        with Session(migrated_db) as s, s.begin():
            s.get(ActionItem, item_id).status = "CONFIRMED"
            record_event(
                s, event_type=EventType.ACTION_ITEM_CONFIRMED, actor=too_long_actor,
                entity_type="action_item", entity_id=item_id,
            )  # fmt: skip
    with Session(migrated_db) as s:
        assert s.get(ActionItem, item_id).status == "DRAFT"


def test_unknown_event_type_is_rejected(migrated_db):
    with Session(migrated_db) as s, pytest.raises(AuditTrailError, match="contracts"):
        record_event(s, event_type="SOMETHING_NEW", actor=ACTOR, entity_type="x", entity_id="1")


def test_empty_actor_is_rejected(migrated_db):
    with Session(migrated_db) as s, pytest.raises(AuditTrailError):
        record_event(
            s, event_type=EventType.DOCUMENT_VIEWED, actor=ActorContext("", "QA"),
            entity_type="document", entity_id="1",
        )  # fmt: skip


def test_list_is_in_recorded_order_and_filterable(migrated_db):
    session_id, item_id = _seed_item(migrated_db)
    with Session(migrated_db) as s, s.begin():
        for etype in (EventType.ACTION_ITEM_EDITED, EventType.ACTION_ITEM_CONFIRMED, EventType.DEPARTMENT_ASSIGNED):
            record_event(
                s, event_type=etype, actor=ACTOR, entity_type="action_item",
                entity_id=item_id, audit_session_id=session_id,
            )  # fmt: skip
    with Session(migrated_db) as s:
        all_events = list_events(s, audit_session_id=session_id)
        assert [e.event_type for e in all_events] == [
            "ACTION_ITEM_EDITED", "ACTION_ITEM_CONFIRMED", "DEPARTMENT_ASSIGNED",
        ]  # fmt: skip
        only = list_events(s, audit_session_id=session_id, event_types=[EventType.DEPARTMENT_ASSIGNED])
        assert [e.event_type for e in only] == ["DEPARTMENT_ASSIGNED"]
        page = list_events(s, audit_session_id=session_id, limit=1, offset=1)
        assert [e.event_type for e in page] == ["ACTION_ITEM_CONFIRMED"]


def test_recorded_event_cannot_be_edited(migrated_db):
    with Session(migrated_db) as s, s.begin():
        event = record_event(
            s, event_type=EventType.DOCUMENT_VIEWED, actor=ACTOR, entity_type="document", entity_id="d1",
        )  # fmt: skip
        event_id = event.id
    with pytest.raises(DBAPIError, match="append-only"):
        with migrated_db.begin() as conn:
            conn.execute(text("UPDATE audit_events SET entity_id = 'd2' WHERE id = :id"), {"id": event_id})
