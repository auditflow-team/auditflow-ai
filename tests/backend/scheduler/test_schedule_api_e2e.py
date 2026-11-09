"""Real HTTP handlers + PostgreSQL + scheduler ticks; only migrated_db is used.

The shared scheduler world supplies prerequisite AUDIT_READY items, not slots.
Every ACTION_ITEM slot in these tests is placed/cancelled through the API.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.page_source import get_page_source
from app.db.models import AuditEvent, Person
from app.main import API_PREFIX, create_app
from app.scheduler import db as scheduler_db
from app.scheduler.db import run_db_tick
from test_reminders_with_db import KST, START, at, sent, set_people, world  # noqa: F401

URL = f"{API_PREFIX}/schedule-slots"
HEADERS = {"X-Actor-Id": "schedule-e2e", "X-Actor-Role": "SCHEDULER"}


@pytest.fixture
def api_world(world):
    engine, sid, auditors, items = world
    with Session(engine) as s, s.begin():
        s.add(Person(person_id="schedule-e2e", name="Schedule E2E", department_code="QA", roles=["SCHEDULER", "QA_HEAD"]))
    app = create_app()
    app.dependency_overrides[get_page_source] = lambda: None
    with TestClient(app) as client:
        yield client, engine, sid, auditors, items


def place(w, item=0, start=START, **overrides):
    client, _, _, auditors, items = w
    body = {"action_item_id": str(items[item]), "auditor_id": str(auditors[0]),
            "starts_at": start.isoformat(), "ends_at": (start + timedelta(minutes=30)).isoformat(), **overrides}
    return client.post(URL, headers=HEADERS, json=body)


def cancel(client, slot_id):
    return client.post(f"{URL}/{slot_id}/cancel", headers=HEADERS, json={"cancel_reason": "E2E replan"})


def events(engine, kind):
    with Session(engine) as s:
        return list(s.scalars(select(AuditEvent).where(AuditEvent.event_type == kind).order_by(AuditEvent.id)))


def close_session(w):
    client, _, sid, *_ = w
    return client.post(f"{API_PREFIX}/audit-sessions/{sid}/close",
                       headers={**HEADERS, "X-Actor-Role": "QA_HEAD"}, json={})


def test_closed_session_blocks_schedule_changes_and_reminders(api_world):
    client, engine, *_ = api_world
    slot_id = place(api_world).json()["id"]
    assert close_session(api_world).status_code == 200
    for response in (place(api_world, item=1), cancel(client, slot_id)):
        assert response.status_code == 409, response.text
        assert response.json()["error"]["details"] == {"reason": "AUDIT_SESSION_CLOSED"}
    assert run_db_tick(engine, at(30)).sent == []
    assert run_db_tick(engine, at(10)).sent == []
    assert sent(engine) == []


@pytest.mark.parametrize("tick_first", [False, True])
def test_http_session_close_racing_tick(api_world, monkeypatch, tick_first):
    _, engine, *_ = api_world
    assert place(api_world).status_code == 201
    paused, release = threading.Event(), threading.Event()
    original = scheduler_db.AuditTrailNotifier.send

    def pause(self, reminder):
        if tick_first:
            original(self, reminder)  # holds session FOR SHARE as well as slot lock
        paused.set()
        assert release.wait(15)
        if not tick_first:
            original(self, reminder)

    monkeypatch.setattr(scheduler_db.AuditTrailNotifier, "send", pause)
    with ThreadPoolExecutor(max_workers=2) as pool:
        tick = pool.submit(run_db_tick, engine, at(30))
        try:
            assert paused.wait(10)
            closing = pool.submit(close_session, api_world)
            if tick_first:
                deadline = time.monotonic() + 10
                while True:
                    with engine.connect() as conn:
                        waiting = conn.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() "
                                                   "AND wait_event_type='Lock' AND query ILIKE '%audit_sessions%FOR UPDATE%'"))
                    if waiting:
                        break
                    assert time.monotonic() < deadline, "close API never waited for the session lock"
                    time.sleep(0.02)
                assert not closing.done()
            else:
                assert closing.result(timeout=10).status_code == 200
        finally:
            release.set()
        result = tick.result(timeout=10)
        assert closing.result(timeout=10).status_code == 200
    assert len(result.sent) == int(tick_first)
    assert [reason for _, reason in result.failed] == ([] if tick_first else ["SessionClosed"])
    assert len(sent(engine)) == int(tick_first)
    assert run_db_tick(engine, at(10)).sent == []


def test_http_place_ticks_and_audit_query(api_world):
    client, engine, sid, _, items = api_world
    response = place(api_world, start=START.astimezone(KST))
    assert response.status_code == 201, response.text
    slot = response.json()
    assert (slot["status"], slot["kind"], slot["starts_at"]) == ("CONFIRMED", "ACTION_ITEM", START.isoformat())
    [confirmed] = events(engine, "SCHEDULE_CONFIRMED")
    assert confirmed.entity_id == slot["id"] and confirmed.payload["action_item_id"] == str(items[0])
    assert confirmed.actor_id == HEADERS["X-Actor-Id"]
    listed = client.get(URL, headers=HEADERS, params={"audit_session_id": str(sid), "status": "CONFIRMED"})
    assert listed.status_code == 200 and listed.json()["items"] == [slot]
    assert run_db_tick(engine, at(31)).sent == []
    for minutes in (30, 10):
        assert [r.offset_minutes for r in run_db_tick(engine, at(minutes).astimezone(KST)).sent] == [minutes]
        assert [r.offset_minutes for r in run_db_tick(engine, at(minutes)).already_sent] == [minutes]
    assert run_db_tick(engine, START).sent == []
    result = client.get(f"{API_PREFIX}/audit-events", headers=HEADERS,
                        params={"audit_session_id": str(sid), "event_type": "NOTIFICATION_SENT", "order": "oldest"})
    assert result.status_code == 200, result.text
    notifications = result.json()["items"]
    assert [e["payload"]["reminder"] for e in notifications] == ["T-30", "T-10"]
    assert all(e["entity_id"] == slot["id"] and e["actor"]["role"] == "SYSTEM" for e in notifications)
    assert all(e["payload"]["recipients"] == ["a1", "r1"] for e in notifications)


@pytest.mark.parametrize("after_t30", [False, True])
def test_http_cancel_and_replan(api_world, after_t30):
    client, engine, *_ = api_world
    old = place(api_world).json()["id"]
    if after_t30:
        assert len(run_db_tick(engine, at(30)).sent) == 1
    response = cancel(client, old)
    assert response.status_code == 200 and response.json()["status"] == "CANCELLED"
    assert run_db_tick(engine, at(10)).sent == []
    [cancelled] = events(engine, "SCHEDULE_CANCELLED")
    assert cancelled.entity_id == old and cancelled.payload["cancel_reason"] == "E2E replan"
    new = place(api_world).json()["id"]
    assert new != old
    assert [r.slot_id for r in run_db_tick(engine, at(10)).sent] == [new]
    assert run_db_tick(engine, at(10)).sent == []
    assert [(e.entity_id, e.payload["reminder"]) for e in sent(engine)] == (
        [(old, "T-30")] * after_t30 + [(new, "T-10")])


@pytest.mark.parametrize("reviewer_active", [False, True])
def test_http_slot_uses_current_people_and_skips_inactive(api_world, reviewer_active):
    _, engine, _, _, items = api_world
    assert place(api_world).status_code == 201
    run_db_tick(engine, at(30))
    set_people(engine, items[0], assignee="a2", reviewer="r2", r2=reviewer_active)
    run_db_tick(engine, at(10))
    first, second = sent(engine)
    assert first.payload["recipients"] == ["a1", "r1"]
    assert (second.payload["assignee_id"], second.payload["reviewer_id"]) == ("a2", "r2")
    assert second.payload["recipients"] == (["a2", "r2"] if reviewer_active else ["a2"])
    assert second.payload["skipped_recipients"] == (
        [] if reviewer_active else [{"role": "REVIEWER", "person_id": "r2", "reason": "INACTIVE"}])


def test_http_permissions_and_duplicate_placement(api_world):
    client, engine, *_ = api_world
    slot = place(api_world).json()
    duplicate = place(api_world)
    assert duplicate.status_code == 409 and duplicate.json()["error"]["details"]["reason"] == "ALREADY_SCHEDULED"
    overlap = place(api_world, item=1)
    assert overlap.status_code == 409 and overlap.json()["error"]["code"] == "SCHEDULE_CONFLICT"
    denied = client.post(f"{URL}/{slot['id']}/cancel", headers={"X-Actor-Id": "a1", "X-Actor-Role": "ASSIGNEE"},
                         json={"cancel_reason": "unauthorized"})
    assert denied.status_code == 403
    assert len(events(engine, "SCHEDULE_CONFIRMED")) == 1 and events(engine, "SCHEDULE_CANCELLED") == []
    assert len(run_db_tick(engine, at(30)).sent) == 1


@pytest.mark.parametrize("tick_first", [False, True])
def test_http_cancel_racing_tick(api_world, monkeypatch, tick_first):
    client, engine, *_ = api_world
    slot_id = place(api_world).json()["id"]
    paused, release = threading.Event(), threading.Event()
    original = scheduler_db.AuditTrailNotifier.send

    def pause(self, reminder):
        if tick_first:
            original(self, reminder)  # holds FOR SHARE until tick commits
        paused.set()
        assert release.wait(15)
        if not tick_first:
            original(self, reminder)  # re-read after API cancellation committed

    monkeypatch.setattr(scheduler_db.AuditTrailNotifier, "send", pause)
    with ThreadPoolExecutor(max_workers=2) as pool:
        tick = pool.submit(run_db_tick, engine, at(30))
        try:
            assert paused.wait(10)
            cancellation = pool.submit(cancel, client, slot_id)
            if tick_first:
                # Prove the actual API query is blocked by the tick, not merely unscheduled.
                deadline = time.monotonic() + 10
                while True:
                    with engine.connect() as conn:
                        waiting = conn.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() "
                                                   "AND wait_event_type='Lock' AND query ILIKE '%schedule_slots%FOR UPDATE%'"))
                    if waiting:
                        break
                    assert time.monotonic() < deadline, "cancel API never waited for the slot lock"
                    time.sleep(0.02)
                assert not cancellation.done()
            else:
                assert cancellation.result(timeout=10).status_code == 200
        finally:
            release.set()
        result = tick.result(timeout=10)
        assert cancellation.result(timeout=10).status_code == 200
    assert len(result.sent) == int(tick_first)
    assert [reason for _, reason in result.failed] == ([] if tick_first else ["SlotNoLongerDue"])
    assert len(sent(engine)) == int(tick_first)
    assert run_db_tick(engine, at(10)).sent == []
