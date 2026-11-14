"""일정 API 테스트 (담당: 유수환). contracts §3.4 Ready & Schedule."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from support_people import qa_approved, test_assignment

from app.api import schedule
from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Auditor, ScheduleSlot
from app.main import API_PREFIX, create_app
from scripts.seed_people import seed_people

SCHEDULER = {"X-Actor-Id": "lead-1", "X-Actor-Role": "SCHEDULER", "X-Actor-Department": "QA"}
LEAD = {"X-Actor-Id": "lead-1", "X-Actor-Role": "BACK_ROOM_LEAD", "X-Actor-Department": "QA"}
T0 = datetime(2026, 11, 10, 1, 0, tzinfo=UTC)  # 한국 시각 10:00
URL = f"{API_PREFIX}/schedule-slots"


def at(minutes: int) -> str:
    return (T0 + timedelta(minutes=minutes)).isoformat()


@pytest.fixture
def world(migrated_db):
    with Session(migrated_db) as s, s.begin():
        seed_people(s)
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        other = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="other", audit_date="2026-11-05")
        s.add_all([sess, other])
        s.flush()
        a, b = Auditor(audit_session_id=sess.id, code="A", name="감사관 A"), Auditor(audit_session_id=sess.id, code="B", name="감사관 B")
        stranger = Auditor(audit_session_id=other.id, code="A", name="다른 세션")
        s.add_all([a, b, stranger])
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=a.auditor_id, raw_text="요청")
        s.add(req)
        s.flush()
        items = []
        for n, status in enumerate(["AUDIT_READY", "AUDIT_READY", "AUDIT_READY", "QA_REVIEW"], start=1):
            it = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title=f"VR-{n}", source="LLM", status=status,
                            display_no=f"A-{n:02d}", **test_assignment(s))  # fmt: skip
            s.add(it)
            s.flush()
            if status == "AUDIT_READY":
                qa_approved(s, it)  # 일정 배치 전제: QA 승인 (2026-11-13)
            items.append(str(it.id))
        tour = ScheduleSlot(audit_session_id=sess.id, auditor_id=b.auditor_id, kind="FIXED", label="생산 현장 투어",
                            starts_at=T0 + timedelta(minutes=60), ends_at=T0 + timedelta(minutes=120))  # fmt: skip
        s.add(tour)
        s.flush()
        ids = {"session": str(sess.id), "a": str(a.auditor_id), "b": str(b.auditor_id), "stranger": str(stranger.auditor_id),
               "items": items, "tour": str(tour.id)}  # fmt: skip
    return TestClient(create_app(), raise_server_exceptions=False), migrated_db, ids


def _place(client, ids, item=0, auditor="a", start=0, end=30, headers=SCHEDULER, **extra):
    body = {"action_item_id": ids["items"][item], "auditor_id": ids[auditor], "starts_at": at(start), "ends_at": at(end), **extra}
    return client.post(URL, json=body, headers=headers)


def _events(engine, kind):
    with Session(engine) as s:
        return [e for e in s.scalars(select(AuditEvent).where(AuditEvent.event_type == kind).order_by(AuditEvent.id))]


def test_place_confirms_and_records_contract_payload(world):
    client, engine, ids = world
    r = _place(client, ids)
    assert r.status_code == 201, r.text
    slot = r.json()
    assert (slot["kind"], slot["status"], slot["label"], slot["action_item_id"]) == ("ACTION_ITEM", "CONFIRMED", "A-01 VR-1", ids["items"][0])
    assert datetime.fromisoformat(slot["starts_at"]) == T0 and slot["starts_at"].endswith("+00:00")  # UTC로 돌려줌
    [event] = _events(engine, "SCHEDULE_CONFIRMED")
    assert (event.entity_type, str(event.entity_id), event.actor_id) == ("schedule_slot", slot["id"], "lead-1")
    assert set(event.payload) == {"schedule_slot_id", "action_item_id", "display_no", "auditor_id", "starts_at", "ends_at",
                                  "assignee_id", "reviewer_id"}  # contracts §3.4  # fmt: skip
    assert (event.payload["display_no"], event.payload["auditor_id"]) == ("A-01", ids["a"])
    assert event.payload["assignee_id"] and event.payload["reviewer_id"]


def test_local_time_input_is_stored_as_the_same_instant(world):
    client, _, ids = world
    r = client.post(URL, headers=SCHEDULER, json={"action_item_id": ids["items"][0], "auditor_id": ids["a"],
                                                  "starts_at": "2026-11-10T10:00:00+09:00", "ends_at": "2026-11-10T10:30:00+09:00"})  # fmt: skip
    assert r.status_code == 201, r.text
    assert datetime.fromisoformat(r.json()["starts_at"]) == T0


def test_overlap_with_same_auditor_is_409_schedule_conflict(world):
    client, _, ids = world
    first = _place(client, ids, item=0, start=0, end=30).json()
    r = _place(client, ids, item=1, start=20, end=50)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "SCHEDULE_CONFLICT")
    assert r.json()["error"]["details"]["conflicting_slot"]["id"] == first["id"]
    assert _place(client, ids, item=1, start=30, end=60).status_code == 201  # [시작, 끝) — 끝난 시각에 바로 시작은 겹침 아님


def test_fixed_schedule_blocks_and_other_auditor_is_free(world):
    client, _, ids = world
    r = _place(client, ids, auditor="b", start=90, end=100)  # 감사관 B 현장 투어 (60~120분)와 겹침
    assert (r.status_code, r.json()["error"]["details"]["conflicting_slot"]["label"]) == (409, "생산 현장 투어")
    assert _place(client, ids, auditor="a", start=90, end=100).status_code == 201  # 감사관 A는 비어 있음


def test_db_constraint_violation_is_also_409(world, monkeypatch):
    """미리 검사를 지나친 뒤(동시 배치) DB 배제 제약에 걸려도 같은 409로 바꿉니다."""
    client, engine, ids = world
    _place(client, ids, item=0, start=0, end=30)
    real, calls = schedule._overlapping, []

    def miss_first_check(*args):  # 첫 미리 검사만 놓친 것처럼 (그 사이 다른 사람이 배치)
        calls.append(args)
        return None if len(calls) == 1 else real(*args)

    monkeypatch.setattr(schedule, "_overlapping", miss_first_check)
    r = _place(client, ids, item=1, start=10, end=40)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "SCHEDULE_CONFLICT")
    with Session(engine) as s:
        assert len(s.scalars(select(ScheduleSlot).where(ScheduleSlot.kind == "ACTION_ITEM")).all()) == 1  # 저장 안 됨
    assert len(_events(engine, "SCHEDULE_CONFIRMED")) == 1


def test_one_confirmed_slot_per_item_and_cancel_then_replace(world):
    client, engine, ids = world
    first = _place(client, ids, item=0, start=0, end=30).json()
    again = _place(client, ids, item=0, auditor="b", start=0, end=30)
    assert (again.status_code, again.json()["error"]["details"]["reason"]) == (409, "ALREADY_SCHEDULED")
    cancelled = client.post(f"{URL}/{first['id']}/cancel", json={"cancel_reason": "감사관 요청으로 오후로 이동"}, headers=SCHEDULER)
    assert cancelled.status_code == 200, cancelled.text
    assert (cancelled.json()["status"], cancelled.json()["cancel_reason"]) == ("CANCELLED", "감사관 요청으로 오후로 이동")
    [event] = _events(engine, "SCHEDULE_CANCELLED")
    assert event.payload == {"schedule_slot_id": first["id"], "action_item_id": ids["items"][0], "cancel_reason": "감사관 요청으로 오후로 이동"}
    assert _place(client, ids, item=0, start=0, end=30).status_code == 201  # 취소한 칸은 겹침에서 빠짐
    twice = client.post(f"{URL}/{first['id']}/cancel", json={"cancel_reason": "x"}, headers=SCHEDULER)
    assert (twice.status_code, twice.json()["error"]["details"]["reason"]) == (409, "ALREADY_CANCELLED")


def test_list_returns_session_slots_in_time_order(world):
    client, _, ids = world
    _place(client, ids, item=0, start=0, end=30)
    r = client.get(URL, params={"audit_session_id": ids["session"]}, headers=LEAD)  # 조회는 일정 담당자가 아니어도 됨
    assert r.status_code == 200, r.text
    assert [(x["kind"], x["label"]) for x in r.json()["items"]] == [("ACTION_ITEM", "A-01 VR-1"), ("FIXED", "생산 현장 투어")]
    only = client.get(URL, params={"audit_session_id": ids["session"], "status": "CANCELLED"}, headers=LEAD)
    assert only.json()["items"] == []
    assert client.get(URL, params={"audit_session_id": str(uuid.uuid4())}, headers=LEAD).status_code == 404


@pytest.mark.parametrize(
    ("kwargs", "status", "reason"),
    [({"headers": LEAD}, 403, "ROLE_NOT_ALLOWED"),  # SCHEDULER만 배치
     ({"item": 3}, 409, "NOT_AUDIT_READY"),  # QA_REVIEW
     ({"auditor": "stranger"}, 422, "UNKNOWN_AUDITOR"),  # 다른 세션 감사관
     ({"start": 30, "end": 30}, 422, "ENDS_BEFORE_STARTS")],
)  # fmt: skip
def test_place_rules(world, kwargs, status, reason):
    client, engine, ids = world
    r = _place(client, ids, **kwargs)
    assert (r.status_code, r.json()["error"]["details"].get("reason")) == (status, reason)
    assert _events(engine, "SCHEDULE_CONFIRMED") == []


def test_place_input_rules(world):
    client, _, ids = world
    naive = client.post(URL, headers=SCHEDULER, json={"action_item_id": ids["items"][0], "auditor_id": ids["a"],
                                                      "starts_at": "2026-11-10T10:00:00", "ends_at": "2026-11-10T10:30:00"})  # fmt: skip
    assert naive.status_code == 422  # 시간대 없는 시각은 받지 않음
    assert _place(client, ids, kind="BREAK").status_code == 422  # 고정 일정·휴식은 API로 만들지 않음 (시드)
    missing = client.post(URL, headers=SCHEDULER, json={"action_item_id": str(uuid.uuid4()), "auditor_id": ids["a"],
                                                        "starts_at": at(0), "ends_at": at(30)})  # fmt: skip
    assert missing.status_code == 404


def test_cancel_rules(world):
    client, _, ids = world
    slot = _place(client, ids).json()
    assert client.post(f"{URL}/{slot['id']}/cancel", json={"cancel_reason": "   "}, headers=SCHEDULER).status_code == 422
    assert client.post(f"{URL}/{slot['id']}/cancel", json={}, headers=SCHEDULER).status_code == 422
    denied = client.post(f"{URL}/{slot['id']}/cancel", json={"cancel_reason": "x"}, headers=LEAD)
    assert (denied.status_code, denied.json()["error"]["details"]["reason"]) == (403, "ROLE_NOT_ALLOWED")
    assert client.post(f"{URL}/{uuid.uuid4()}/cancel", json={"cancel_reason": "x"}, headers=SCHEDULER).status_code == 404


def test_reopen_is_blocked_while_scheduled(world):
    """contracts §3.4: 확정 일정이 있으면 다시 열기(AUDIT_READY → COLLECTING) 409 — 상태 머신(신예림)이 일정 테이블을 읽음."""
    from app.governance.audit_trail import ActorContext
    from app.governance.state_machine import InvalidTransition, transition_action_item

    client, engine, ids = world
    _place(client, ids)
    with Session(engine) as s, s.begin(), pytest.raises(InvalidTransition):
        transition_action_item(s, uuid.UUID(ids["items"][0]), "COLLECTING", actor=ActorContext("qa-1", "QA", "QA"), reason="다시 열기")
