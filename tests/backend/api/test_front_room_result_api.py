"""Front Room 결과 기록·조회 API (contracts §5-H, P8) 테스트 (담당: 유수환)."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession
from app.governance.audit_session import close_audit_session
from app.governance.audit_trail import ActorContext
from app.main import API_PREFIX, create_app
from support_people import TEST_ASSIGNEE, test_assignment, test_auditor

SCRIBE = {"X-Actor-Id": "scribe-1", "X-Actor-Role": "SCRIBE"}


@pytest.fixture
def world(migrated_db, api_people):
    with Session(migrated_db) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        ready = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="VR", source="LLM", status="AUDIT_READY",
                           display_no="Z-01", **test_assignment(s))  # fmt: skip
        collecting = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="STB", source="LLM",
                                status="COLLECTING", display_no="Z-02", **test_assignment(s))  # fmt: skip
        s.add_all([ready, collecting])
        s.flush()
        ids = (sess.id, ready.id, collecting.id)
    return TestClient(create_app(), raise_server_exceptions=False), migrated_db, ids


def _post(client, item, body, headers=SCRIBE):
    return client.post(f"{API_PREFIX}/action-items/{item}/front-room-results", json=body, headers=headers)


def _list(client, sid):
    return client.get(f"{API_PREFIX}/front-room-results", params={"audit_session_id": str(sid)}, headers=SCRIBE)


def _events(engine):
    with Session(engine) as s:
        return list(s.scalars(select(AuditEvent).where(AuditEvent.event_type == "FRONT_ROOM_RESULT_RECORDED")))


def test_results_stack_as_history_and_status_stays_audit_ready(world):
    client, engine, (sid, ready, _) = world
    assert _post(client, ready, {"result": "IN_FRONT_ROOM"}).status_code == 201
    r = _post(client, ready, {"result": "PASS", "memo": "  감독관 확인 완료 "})
    assert r.status_code == 201, r.text
    assert r.json()["result"] == "PASS" and r.json()["memo"] == "감독관 확인 완료" and r.json()["recorded_by"] == "scribe-1"
    rows = _list(client, sid).json()["items"]
    assert [x["result"] for x in rows] == ["PASS", "IN_FRONT_ROOM"]  # 최근 순, 덮어쓰지 않음
    with Session(engine) as s:
        assert s.get(ActionItem, ready).status == "AUDIT_READY"  # 결과는 상태가 아님
    events = _events(engine)
    assert len(events) == 2
    last = max(events, key=lambda e: e.occurred_at)
    assert last.payload["result"] == "PASS" and last.payload["recorded_by"] == "scribe-1" and last.payload["memo"] == "감독관 확인 완료"
    assert last.entity_id == str(ready) and last.audit_session_id == sid


def test_only_audit_ready_items(world):
    client, engine, (_, _, collecting) = world
    r = _post(client, collecting, {"result": "PASS"})
    assert r.status_code == 409 and r.json()["error"]["details"]["reason"] == "NOT_AUDIT_READY"
    assert _events(engine) == []


def test_who_can_record(world):
    client, _, (_, ready, _) = world
    assert _post(client, ready, {"result": "FAIL"}, {"X-Actor-Id": TEST_ASSIGNEE, "X-Actor-Role": "ASSIGNEE"}).status_code == 201
    other = _post(client, ready, {"result": "FAIL"}, {"X-Actor-Id": "val-2", "X-Actor-Role": "ASSIGNEE"})
    assert other.status_code == 403 and other.json()["error"]["details"]["reason"] == "NOT_ITEM_ASSIGNEE"
    qa = _post(client, ready, {"result": "PASS"}, {"X-Actor-Id": "qa-1", "X-Actor-Role": "QA"})
    assert qa.status_code == 403 and qa.json()["error"]["details"]["reason"] == "ROLE_NOT_ALLOWED"


def test_bad_values_unknown_item_and_closed_session(world):
    client, engine, (sid, ready, _) = world
    assert _post(client, ready, {"result": "MAJOR"}).status_code == 422  # 범위 밖 값
    assert _post(client, ready, {"result": "PASS", "extra": 1}).status_code == 422
    assert _post(client, ready, {"result": "PASS", "memo": "x" * 1001}).status_code == 422
    assert _post(client, uuid.uuid4(), {"result": "PASS"}).status_code == 404
    assert _list(client, uuid.uuid4()).status_code == 404
    with Session(engine) as s, s.begin():
        close_audit_session(s, sid, actor=ActorContext("head-1", "QA_HEAD", "QA"), acknowledge_incomplete=True, reason="시연 종료")
    r = _post(client, ready, {"result": "PASS"})
    assert r.status_code == 409 and r.json()["error"]["details"]["reason"] == "AUDIT_SESSION_CLOSED"
    assert _list(client, sid).status_code == 200  # 조회는 종료 뒤에도 됨


def test_audited_and_fail_severity(world):
    """2026-11-14 팀 확인: 감사 완료(AUDITED) → Post-Audit에서 Pass/Fail, Fail은 Major/Minor (없으면 검토 중)"""
    client, engine, (sid, ready, _) = world
    assert _post(client, ready, {"result": "AUDITED"}).json()["fail_severity"] is None
    considering = _post(client, ready, {"result": "FAIL"})
    assert considering.status_code == 201 and considering.json()["fail_severity"] is None
    major = _post(client, ready, {"result": "FAIL", "fail_severity": "MAJOR"})
    assert major.status_code == 201, major.text
    assert [(x["result"], x["fail_severity"]) for x in _list(client, sid).json()["items"]] == [
        ("FAIL", "MAJOR"), ("FAIL", None), ("AUDITED", None),
    ]  # fmt: skip
    last = max(_events(engine), key=lambda e: e.occurred_at)
    assert last.payload["result"] == "FAIL" and last.payload["fail_severity"] == "MAJOR"
    assert _post(client, ready, {"result": "PASS", "fail_severity": "MINOR"}).status_code == 422  # FAIL에만
    assert _post(client, ready, {"result": "FAIL", "fail_severity": "CRITICAL"}).status_code == 422
