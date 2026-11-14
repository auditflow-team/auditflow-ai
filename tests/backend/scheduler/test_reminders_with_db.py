"""Scheduler ↔ PostgreSQL integration (실제 DB 필요, TEST_DATABASE_URL 전용 DB).

Slots are inserted directly (유수환's schedule API is not merged yet), the same way
tests/backend/db/test_schedule_slots_with_db.py does. Nothing here touches a dev or RAG DB.
"""

import threading
import uuid
from datetime import UTC, datetime, timedelta, timezone

import pytest
from support_people import qa_approved
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.api.page_source import get_page_source
from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Auditor, Person, ScheduleSlot
from app.governance.actor_check import ActorRejected, verify_actor
from app.governance.audit_trail import ActorContext
from app.main import API_PREFIX, create_app
from app.scheduler import db as scheduler_db
from app.scheduler.db import SYSTEM_ACTOR, run_db_tick
from app.scheduler.runner import DbReminderRunner

START = datetime(2026, 11, 10, 1, 0, tzinfo=UTC)  # 10:00 KST
KST = timezone(timedelta(hours=9))


def at(minutes_before_start: float) -> datetime:
    return START - timedelta(minutes=minutes_before_start)


@pytest.fixture
def world(migrated_db):
    """One session, two auditors, people (a1/r1 + replacements a2/r2), three AUDIT_READY items A-01..A-03."""
    with Session(migrated_db) as s, s.begin():
        s.add_all([
            Person(person_id="r1", name="책임자1", department_code="QA", roles=["REVIEWER"]),
            Person(person_id="r2", name="책임자2", department_code="QA", roles=["REVIEWER"]),
            Person(person_id="a1", name="담당자1", department_code="VAL", roles=["ASSIGNEE"], reviewer_id="r1"),
            Person(person_id="a2", name="담당자2", department_code="VAL", roles=["ASSIGNEE"], reviewer_id="r2"),
        ])  # fmt: skip
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-10")
        s.add(sess)
        s.flush()
        auditors = [Auditor(audit_session_id=sess.id, code=c, name=f"감사관 {c}") for c in "AB"]
        s.add_all(auditors)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=auditors[0].auditor_id, raw_text="요청")
        s.add(req)
        s.flush()
        items = []
        for n in range(1, 4):
            it = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title=f"t{n}", source="LLM",
                            status="AUDIT_READY", display_no=f"A-0{n}", assignee_id="a1", reviewer_id="r1")  # fmt: skip
            s.add(it)
            s.flush()
            qa_approved(s, it)  # 일정 배치 전제: QA 승인 (2026-11-13)
            items.append(it.id)
        return migrated_db, sess.id, [a.auditor_id for a in auditors], items


def slot(engine, sid, auditor, item=None, start=START, minutes=30, kind=None, status="CONFIRMED", reason=None):
    with Session(engine) as s, s.begin():
        row = ScheduleSlot(
            audit_session_id=sid, auditor_id=auditor, kind=kind or ("ACTION_ITEM" if item else "FIXED"),
            action_item_id=item, label=None if item else "현장 투어", starts_at=start,
            ends_at=start + timedelta(minutes=minutes), status=status, cancel_reason=reason,
        )  # fmt: skip
        s.add(row)
        s.flush()
        return row.id


def cancel(engine, slot_id, reason="감사관 요청으로 시간 변경"):
    with Session(engine) as s, s.begin():
        row = s.get(ScheduleSlot, slot_id)
        row.status, row.cancel_reason = "CANCELLED", reason


def sent(engine, slot_id=None) -> list[AuditEvent]:
    with Session(engine) as s:
        stmt = select(AuditEvent).where(AuditEvent.event_type == "NOTIFICATION_SENT").order_by(AuditEvent.id)
        if slot_id is not None:
            stmt = stmt.where(AuditEvent.entity_id == str(slot_id))
        return list(s.scalars(stmt))


def set_people(engine, item, assignee=None, reviewer=None, **active):
    with Session(engine) as s, s.begin():
        it = s.get(ActionItem, item)
        it.assignee_id, it.reviewer_id = assignee or it.assignee_id, reviewer or it.reviewer_id
        for pid, flag in active.items():
            s.get(Person, pid).active = flag


# 1. T-30 / T-10 정상 발송 + 6. Audit Trail 기록
def test_t30_and_t10_are_recorded_once_each_in_audit_trail(world):
    engine, sid, (a, _), items = world
    sl = slot(engine, sid, a, items[0])

    assert run_db_tick(engine, at(31)).sent == []  # before the T-30 window
    r = run_db_tick(engine, at(30))
    assert [x.offset_minutes for x in r.sent] == [30]
    assert [x.offset_minutes for x in run_db_tick(engine, at(20)).already_sent] == [30]
    r = run_db_tick(engine, at(10))
    assert [x.offset_minutes for x in r.sent] == [10] and r.superseded == []  # T-30 already recorded
    assert run_db_tick(engine, at(1)).sent == []
    assert run_db_tick(engine, at(0)).sent == []  # started: nothing more

    events = sent(engine)
    assert [e.payload["reminder"] for e in events] == ["T-30", "T-10"]
    e = events[0]
    assert (e.actor_id, e.actor_role, e.actor_department_code) == ("system-scheduler", "SYSTEM", None)
    assert (e.entity_type, e.entity_id, e.audit_session_id) == ("schedule_slot", str(sl), sid)
    assert e.payload == {
        "schedule_slot_id": str(sl), "action_item_id": str(items[0]), "display_no": "A-01", "auditor_id": str(a),
        "reminder": "T-30", "offset_minutes": 30, "starts_at": "2026-11-10T01:00:00+00:00",
        "due_at": "2026-11-10T00:30:00+00:00", "assignee_id": "a1", "reviewer_id": "r1",
        "recipients": ["a1", "r1"], "skipped_recipients": [], "channel": "IN_APP",
    }  # fmt: skip


def test_catch_up_after_downtime_sends_only_latest_offset(world):
    engine, sid, (a, _), items = world
    slot(engine, sid, a, items[0])
    r = run_db_tick(engine, at(5))  # runner was down through both windows
    assert [x.offset_minutes for x in r.sent] == [10] and [x.offset_minutes for x in r.superseded] == [30]
    assert [e.payload["reminder"] for e in sent(engine)] == ["T-10"]


# 2. CANCELLED 미발송 (+ 취소 후 재배치는 새 칸으로 새 알림)
def test_cancelled_slots_are_never_sent(world):
    engine, sid, (a, b), items = world
    slot(engine, sid, a, items[0], status="CANCELLED", reason="취소")
    slot(engine, sid, b, None, kind="FIXED")  # FIXED/BREAK have no Action Item → no reminder
    for m in (30, 10, 5):
        assert run_db_tick(engine, at(m)).sent == []
    assert sent(engine) == []


def test_cancel_between_t30_and_t10_stops_t10_and_replan_gets_fresh_reminders(world):
    engine, sid, (a, _), items = world
    old = slot(engine, sid, a, items[0])
    assert len(run_db_tick(engine, at(30)).sent) == 1
    cancel(engine, old)
    assert run_db_tick(engine, at(10)).sent == []
    new = slot(engine, sid, a, items[0], start=START + timedelta(hours=1))  # 시간 변경 = 취소 후 새 칸
    r = run_db_tick(engine, at(-30))  # = new start - 30
    assert [(x.slot_id, x.offset_minutes) for x in r.sent] == [(str(new), 30)]
    assert [(e.entity_id, e.payload["reminder"]) for e in sent(engine)] == [(str(old), "T-30"), (str(new), "T-30")]


# 3. 같은 알림 재실행 시 중복 방지 ((schedule_slot_id, reminder) 기준, 재시작해도 유지)
def test_rerun_and_restart_do_not_duplicate(world):
    engine, sid, (a, _), items = world
    sl = slot(engine, sid, a, items[0])
    assert len(run_db_tick(engine, at(30)).sent) == 1
    for _ in range(3):
        assert run_db_tick(engine, at(29)).sent == []
    runner = DbReminderRunner(engine, clock=lambda: at(28))  # a fresh process: no in-memory history
    original_start = runner._scheduler.start
    runner._scheduler.start = lambda: original_start(paused=True)
    try:
        runner.start()
        assert [x.offset_minutes for x in runner.tick().already_sent] == [30]
    finally:
        runner.stop()
    assert len(sent(engine, sl)) == 1


# 4. 담당자·책임자 변경 반영 (보낼 때 다시 읽음, contracts §3.4)
def test_recipients_are_read_at_send_time(world):
    engine, sid, (a, _), items = world
    slot(engine, sid, a, items[0])
    run_db_tick(engine, at(30))
    set_people(engine, items[0], assignee="a2", reviewer="r2")  # 담당자 변경 (ASSIGNEE_CHANGED는 유수환 API)
    run_db_tick(engine, at(10))
    t30, t10 = sent(engine)
    assert t30.payload["recipients"] == ["a1", "r1"]
    assert t10.payload["recipients"] == ["a2", "r2"]
    assert (t10.payload["assignee_id"], t10.payload["reviewer_id"]) == ("a2", "r2")


def test_inactive_recipient_is_skipped_without_substitute(world):
    engine, sid, (a, _), items = world
    slot(engine, sid, a, items[0])
    set_people(engine, items[0], r1=False)
    run_db_tick(engine, at(30))
    (e,) = sent(engine)
    assert e.payload["recipients"] == ["a1"]
    assert e.payload["skipped_recipients"] == [{"role": "REVIEWER", "person_id": "r1", "reason": "INACTIVE"}]


def test_nobody_active_is_not_recorded_and_retried_while_due(world):
    engine, sid, (a, _), items = world
    slot(engine, sid, a, items[0])
    set_people(engine, items[0], a1=False, r1=False)
    r = run_db_tick(engine, at(30))
    assert r.sent == [] and [name for _, name in r.failed] == ["NoActiveRecipient"]
    assert sent(engine) == []
    set_people(engine, items[0], a1=True)
    assert len(run_db_tick(engine, at(29)).sent) == 1
    assert sent(engine)[0].payload["recipients"] == ["a1"]


def test_missing_reviewer_is_not_filled_in(world):
    # DB CHECK requires both from ASSIGNED, so this only happens for an earlier-status item. The registry default
    # (people.reviewer_id of a1 = r1) must not be used: P6 says the item's reviewer_id decides, never a guess.
    engine, sid, (a, _), items = world
    with Session(engine) as s, s.begin():
        it = s.get(ActionItem, items[0])
        it.status, it.reviewer_id = "CONFIRMED", None
        it.qa_approved_by = it.qa_approved_at = None  # 감사 대기를 떠나면 건별 QA 승인 기록도 비움 (DB CHECK, 2026-11-14)
    slot(engine, sid, a, items[0])
    run_db_tick(engine, at(30))
    (e,) = sent(engine)
    assert e.payload["recipients"] == ["a1"] and e.payload["reviewer_id"] is None
    assert e.payload["skipped_recipients"] == [{"role": "REVIEWER", "person_id": None, "reason": "NOT_ASSIGNED"}]


# 5. 동시 Runner 실행 방지 (PostgreSQL advisory lock)
def test_second_runner_skips_while_first_holds_the_lock(world, monkeypatch):
    engine, sid, (a, _), items = world
    sl = slot(engine, sid, a, items[0])
    inside, release = threading.Event(), threading.Event()
    original = scheduler_db.AuditTrailNotifier.send

    def slow_send(self, reminder):
        original(self, reminder)
        inside.set()
        assert release.wait(10)

    monkeypatch.setattr(scheduler_db.AuditTrailNotifier, "send", slow_send)
    results = {}
    first = threading.Thread(target=lambda: results.setdefault("first", run_db_tick(engine, at(30))))
    first.start()
    try:
        assert inside.wait(10)
        assert run_db_tick(engine, at(30)) is None  # lock busy → whole tick skipped
        # The first tick holds the slot FOR SHARE: a concurrent cancel waits instead of racing the notification.
        with Session(engine) as s, s.begin():
            s.execute(text("SET LOCAL lock_timeout = '300ms'"))
            with pytest.raises(OperationalError, match="lock timeout"):
                s.execute(text("UPDATE schedule_slots SET status='CANCELLED', cancel_reason='x' WHERE id=:i"), {"i": sl})
    finally:
        release.set()
        first.join(10)
    assert len(results["first"].sent) == 1
    monkeypatch.setattr(scheduler_db.AuditTrailNotifier, "send", original)
    assert [x.offset_minutes for x in run_db_tick(engine, at(30)).already_sent] == [30]
    assert len(sent(engine)) == 1


def test_many_runners_at_once_record_each_reminder_once(world):
    engine, sid, (a, b), items = world
    slot(engine, sid, a, items[0])
    slot(engine, sid, b, items[1])
    barrier, results = threading.Barrier(6), []

    def tick():
        barrier.wait(10)
        results.append(run_db_tick(engine, at(30)))

    threads = [threading.Thread(target=tick) for _ in range(6)]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    assert sum(len(r.sent) for r in results if r is not None) == 2
    assert sorted(e.payload["display_no"] for e in sent(engine)) == ["A-01", "A-02"]


# 7. 타임존: KST로 넣고 KST 세션으로 읽어도 같은 순간, 기록은 UTC
def test_timezone_handling(world, test_database_url):
    engine, sid, (a, _), items = world
    kst_engine = create_engine(test_database_url, connect_args={"options": "-c timezone=Asia/Seoul"})
    try:
        slot(kst_engine, sid, a, items[0], start=START.astimezone(KST))
        assert run_db_tick(kst_engine, (START - timedelta(minutes=31)).astimezone(KST)).sent == []
        assert len(run_db_tick(kst_engine, (START - timedelta(minutes=30)).astimezone(KST)).sent) == 1
        assert run_db_tick(engine, at(30)).sent == []  # UTC session, same instant → duplicate
        (e,) = sent(engine)
        assert e.payload["starts_at"] == "2026-11-10T01:00:00+00:00"
        with pytest.raises(ValueError, match="timezone-aware"):
            run_db_tick(engine, datetime(2026, 11, 10, 9, 30))
    finally:
        kst_engine.dispose()


# 시스템 actor는 API 인증에 쓸 수 없음
def test_system_actor_cannot_authenticate(world):
    engine, *_ = world
    with Session(engine) as s:
        with pytest.raises(ActorRejected) as exc:
            verify_actor(s, SYSTEM_ACTOR)
        assert exc.value.reason == "UNKNOWN_ROLE"
        with pytest.raises(ActorRejected) as exc:
            verify_actor(s, ActorContext("system-scheduler", "SCHEDULER"))
        assert exc.value.reason == "NOT_REGISTERED"
    with pytest.raises(IntegrityError, match="roles_allowed"), Session(engine) as s, s.begin():
        s.add(Person(person_id="system-scheduler", name="x", department_code="SYS", roles=["SYSTEM"]))


# 9. PR #95 알림 UI 호환: UI와 같은 조회(GET /audit-events)로 읽은 항목이 rules.ts 규칙 7이 읽는 형태인지
def test_payload_matches_notification_bell_rule(world, api_people):
    engine, sid, (a, _), items = world
    slot(engine, sid, a, items[0])
    run_db_tick(engine, at(30))
    app = create_app()
    app.dependency_overrides[get_page_source] = lambda: None
    client = TestClient(app, raise_server_exceptions=False)
    types = "&".join(f"event_type={t}" for t in ("SCHEDULE_CONFIRMED", "NOTIFICATION_SENT"))
    r = client.get(f"{API_PREFIX}/audit-events?audit_session_id={sid}&{types}&order=newest&limit=100&offset=0",
                   headers={"X-Actor-Id": "val-1", "X-Actor-Role": "ASSIGNEE"})  # fmt: skip
    assert r.status_code == 200
    (e,) = r.json()["items"]
    assert e["event_type"] == "NOTIFICATION_SENT"
    assert e["actor"] == {"actor_id": "system-scheduler", "role": "SYSTEM", "department_code": None}
    # rules.ts actionItemIdOf: entity_type is not action_item → payload.action_item_id
    assert e["entity_type"] == "schedule_slot" and e["payload"]["action_item_id"] == str(items[0])
    # rule 7: recipients is an array containing the viewer's actor_id; offset_minutes is a number
    assert e["payload"]["recipients"] == ["a1", "r1"] and all(isinstance(x, str) for x in e["payload"]["recipients"])
    assert type(e["payload"]["offset_minutes"]) is int and e["payload"]["offset_minutes"] == 30
