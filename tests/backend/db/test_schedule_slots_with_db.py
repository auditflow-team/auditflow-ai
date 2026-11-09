"""일정 칸 (contracts §3.4, #90) DB 테스트: 감사관별 시간 겹침 금지, 건당 확정 1개, 취소 사유, 다시 열기 금지."""

import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from support_people import test_assignment, test_auditor

from app.db.models import ActionItem, AuditRequest, AuditSession, Auditor, ScheduleSlot
from app.governance.audit_trail import ActorContext
from app.governance.state_machine import InvalidTransition, transition_action_item

T0 = datetime(2026, 11, 10, 9, 0, tzinfo=UTC)
QA = ActorContext("qa-1", "QA", "QA")


@pytest.fixture
def world(migrated_db):
    with Session(migrated_db) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        a, b = Auditor(audit_session_id=sess.id, code="A", name="감사관 A"), Auditor(audit_session_id=sess.id, code="B", name="감사관 B")
        s.add_all([a, b])
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        items = []
        for _ in range(3):
            it = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="t", source="LLM", status="AUDIT_READY",
                            **test_assignment(s))  # fmt: skip
            s.add(it)
            s.flush()
            items.append(it.id)
        return migrated_db, sess.id, a.auditor_id, b.auditor_id, items


def _slot(engine, sid, auditor, start_min, end_min, item=None, kind=None, status="CONFIRMED", reason=None) -> uuid.UUID:
    with Session(engine) as s, s.begin():
        slot = ScheduleSlot(
            audit_session_id=sid, auditor_id=auditor, kind=kind or ("ACTION_ITEM" if item else "FIXED"),
            action_item_id=item, label=None if item else "현장 투어", starts_at=T0 + timedelta(minutes=start_min),
            ends_at=T0 + timedelta(minutes=end_min), status=status, cancel_reason=reason,
        )  # fmt: skip
        s.add(slot)
        s.flush()
        return slot.id


def test_same_auditor_cannot_have_overlapping_confirmed_slots(world):
    engine, sid, a, b, items = world
    _slot(engine, sid, a, 0, 30, items[0])
    with pytest.raises(IntegrityError, match="ex_schedule_slots_auditor_no_overlap"):
        _slot(engine, sid, a, 20, 50, items[1])
    _slot(engine, sid, b, 20, 50, items[1])  # 다른 감사관이면 같은 시간 가능
    _slot(engine, sid, a, 30, 60, items[2])  # 끝난 시각에 바로 시작은 겹침 아님 [ )
    _slot(engine, sid, a, 0, 30, None, kind="BREAK", status="CANCELLED", reason="취소")  # 취소 칸은 겹쳐도 됨


def test_cancel_then_replan_same_time(world):
    engine, sid, a, _, items = world
    slot = _slot(engine, sid, a, 0, 30, items[0])
    with Session(engine) as s, s.begin():
        x = s.get(ScheduleSlot, slot)
        x.status, x.cancel_reason = "CANCELLED", "감사관 요청으로 시간 변경"
    _slot(engine, sid, a, 0, 30, items[0])  # 취소 후 같은 시간·같은 건 새로 배치


def test_one_confirmed_slot_per_action_item(world):
    engine, sid, a, b, items = world
    _slot(engine, sid, a, 0, 30, items[0])
    with pytest.raises(IntegrityError, match="uq_schedule_slots_one_confirmed_per_item"):
        _slot(engine, sid, b, 60, 90, items[0])


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_cancel_needs_reason(world, reason):
    engine, sid, a, _, items = world
    with pytest.raises(IntegrityError, match="ck_schedule_slots_cancel_needs_reason"):
        _slot(engine, sid, a, 0, 30, items[0], status="CANCELLED", reason=reason)


def test_kind_and_time_rules(world):
    engine, sid, a, _, items = world
    with pytest.raises(IntegrityError, match="ck_schedule_slots_action_item_only_for_review"):
        _slot(engine, sid, a, 0, 30, None, kind="ACTION_ITEM")  # 리뷰 칸인데 Action Item 없음
    with pytest.raises(IntegrityError, match="ck_schedule_slots_action_item_only_for_review"):
        _slot(engine, sid, a, 0, 30, items[0], kind="BREAK")  # 휴식 칸에 Action Item
    with pytest.raises(IntegrityError, match="ck_schedule_slots_ends_after_starts"):
        _slot(engine, sid, a, 30, 30, items[0])
    with pytest.raises(IntegrityError, match="ck_schedule_slots_kind_allowed"):
        _slot(engine, sid, a, 0, 30, None, kind="LUNCH")


def test_two_schedulers_at_once_only_one_wins(world):
    # 동시에 같은 감사관·겹치는 시간으로 배치해도 DB가 하나만 받음 (API 검사를 둘 다 통과한 경우의 마지막 방어선)
    engine, sid, a, _, items = world
    results, barrier = [], threading.Barrier(2)

    def place(item, start):
        barrier.wait(5)
        try:
            _slot(engine, sid, a, start, start + 30, item)
            results.append("ok")
        except IntegrityError:
            results.append("conflict")

    threads = [threading.Thread(target=place, args=(items[0], 0)), threading.Thread(target=place, args=(items[1], 10))]
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    assert sorted(results) == ["conflict", "ok"]


def test_confirmed_schedule_blocks_reopen(world):
    engine, sid, a, _, items = world
    slot = _slot(engine, sid, a, 0, 30, items[0])
    with Session(engine) as s, s.begin(), pytest.raises(InvalidTransition, match="일정"):
        transition_action_item(s, items[0], "COLLECTING", actor=QA, reason="문서 변경")
    with Session(engine) as s, s.begin():
        x = s.get(ScheduleSlot, slot)
        x.status, x.cancel_reason = "CANCELLED", "다시 열기 위해 취소"
    with Session(engine) as s, s.begin():
        assert transition_action_item(s, items[0], "COLLECTING", actor=QA, reason="문서 변경").status == "COLLECTING"
