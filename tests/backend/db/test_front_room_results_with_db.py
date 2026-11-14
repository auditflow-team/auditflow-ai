"""Front Room 결과 이력 테이블 (contracts §5-H) DB 테스트: 값 제한, 이력 누적, 수정·삭제 거부."""

import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditRequest, AuditSession, FrontRoomResultRecord
from support_people import test_assignment, test_auditor


@pytest.fixture
def item(migrated_db):
    with Session(migrated_db) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        it = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="t", source="LLM", status="AUDIT_READY", **test_assignment(s))
        s.add(it)
        s.flush()
        return migrated_db, sess.id, it.id


def _record(engine, sid, item_id, result, memo=None, fail_severity=None):
    with Session(engine) as s, s.begin():
        s.add(FrontRoomResultRecord(audit_session_id=sid, action_item_id=item_id, result=result, memo=memo,
                                    fail_severity=fail_severity, recorded_by="val-1"))  # fmt: skip


def test_results_accumulate_as_history_and_status_is_untouched(item):
    engine, sid, item_id = item
    for r in ("IN_FRONT_ROOM", "FAIL", "PASS"):
        _record(engine, sid, item_id, r, memo=f"{r} 메모")
    with Session(engine) as s:
        rows = s.scalars(select(FrontRoomResultRecord).where(FrontRoomResultRecord.action_item_id == item_id)
                         .order_by(FrontRoomResultRecord.recorded_at, FrontRoomResultRecord.id)).all()  # fmt: skip
        assert [r.result for r in rows] == ["IN_FRONT_ROOM", "FAIL", "PASS"]
        assert all(r.recorded_by == "val-1" and r.recorded_at is not None for r in rows)
        assert s.get(ActionItem, item_id).status == "AUDIT_READY"  # 결과는 상태가 아님


@pytest.mark.parametrize("bad", ["DONE", "pass", "EXTRA_REQUEST"])
def test_only_contract_result_values(item, bad):
    engine, sid, item_id = item
    with pytest.raises(IntegrityError, match="ck_front_room_results_result_allowed"):
        _record(engine, sid, item_id, bad)


def test_audited_and_fail_severity_values(item):
    """2026-11-14: AUDITED(감사 완료) 허용, fail_severity는 MAJOR·MINOR이고 FAIL에만"""
    engine, sid, item_id = item
    _record(engine, sid, item_id, "AUDITED")
    _record(engine, sid, item_id, "FAIL", fail_severity="MINOR")
    with pytest.raises(IntegrityError, match="ck_front_room_results_fail_severity_allowed"):
        _record(engine, sid, item_id, "FAIL", fail_severity="CRITICAL")
    with pytest.raises(IntegrityError, match="ck_front_room_results_fail_severity_only_fail"):
        _record(engine, sid, item_id, "PASS", fail_severity="MAJOR")


def test_unknown_action_item_is_rejected(item):
    engine, sid, _ = item
    with pytest.raises(IntegrityError, match="fk_front_room_results_action_item_id"):
        _record(engine, sid, uuid.uuid4(), "PASS")


@pytest.mark.parametrize(
    "sql",
    ["UPDATE front_room_results SET result = 'PASS'", "DELETE FROM front_room_results", "TRUNCATE front_room_results"],
)
def test_history_cannot_be_rewritten(item, sql):
    engine, sid, item_id = item
    _record(engine, sid, item_id, "FAIL")
    with Session(engine) as s, pytest.raises(DBAPIError, match="append-only"):
        s.execute(text(sql))
        s.commit()
    with Session(engine) as s:
        assert [r.result for r in s.scalars(select(FrontRoomResultRecord))] == ["FAIL"]
