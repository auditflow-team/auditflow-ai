"""공통 API 앱 테스트: 트랜잭션, 오류 형식, request_id, actor."""


import pytest
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.api.deps import TransactionalRoute, get_actor, get_db
from app.db.models import AuditEvent, AuditSession
from app.governance import release_gate, state_machine
from app.governance.evidence import EvidenceError
from app.main import API_PREFIX, create_app

ACTOR_HEADERS = {"X-Actor-Id": "qa-1", "X-Actor-Role": "QA", "X-Actor-Department": "QA"}


def _new_session(code: str, status: str = "ACTIVE") -> AuditSession:
    return AuditSession(code=code, title="t", audit_date="2026-11-05", status=status)


def _test_router() -> APIRouter:
    r = APIRouter(route_class=TransactionalRoute)

    @r.post("/t/ok")
    def ok(db: Session = Depends(get_db)):
        db.add(_new_session("AUD-OK"))
        return {"saved": True}

    @r.post("/t/fail-after-write")
    def fail_after_write(db: Session = Depends(get_db)):
        db.add(_new_session("AUD-ROLLBACK"))
        db.flush()
        raise state_machine.InvalidTransition("상태상 불가")

    @r.post("/t/commit-fails")
    def commit_fails(db: Session = Depends(get_db)):
        db.add(_new_session("AUD-BAD", status="NOT_A_STATUS"))  # flush 안 함 → commit 때 CHECK 위반
        return {"saved": True}

    errors = {
        "stale": state_machine.StaleVersion("다른 사람이 먼저 바꿈"),
        "orm-stale": StaleDataError("UPDATE statement expected to update 1 row(s); 0 were matched."),
        "not-found": state_machine.NotFound("없음"),
        "evidence": EvidenceError("COLLECTING에서만"),
        "hash": release_gate.HashMismatch("해시 다름"),
        "version": release_gate.VersionMismatch("버전 다름"),
        "release-404": release_gate.NotFound("세션 없음"),
        "release-reason": release_gate.ReleaseError("사유 필요"),
        "boom": RuntimeError("SELECT * FROM secret_table"),
    }

    @r.get("/t/raise/{name}")
    def raise_(name: str):
        raise errors[name]

    class Body(BaseModel):
        n: int

    @r.post("/t/validate")
    def validate(body: Body):
        return body

    @r.get("/t/whoami")
    def whoami(actor=Depends(get_actor)):
        return {"actor_id": actor.actor_id, "role": actor.role, "department": actor.department_code}

    return r


@pytest.fixture
def client(migrated_db, api_people):
    app = create_app()
    app.include_router(_test_router(), prefix=API_PREFIX)
    return TestClient(app, raise_server_exceptions=False)


def _count(engine, code) -> int:
    with Session(engine) as s:
        return s.scalar(select(func.count()).select_from(AuditSession).where(AuditSession.code == code))


def test_health_and_request_id(client):
    r = client.get(f"{API_PREFIX}/health", headers={"X-Request-ID": "req-123"})
    assert r.status_code == 200
    assert r.json()["db"] == "ok" and "SIMULATION" in r.json()["notice"]
    assert r.headers["X-Request-ID"] == "req-123"
    assert len(client.get(f"{API_PREFIX}/health").headers["X-Request-ID"]) == 32  # 없으면 새로 만듦


def test_successful_request_is_committed(client, migrated_db):
    assert client.post(f"{API_PREFIX}/t/ok").status_code == 200
    assert _count(migrated_db, "AUD-OK") == 1


def test_error_rolls_back_writes(client, migrated_db):
    r = client.post(f"{API_PREFIX}/t/fail-after-write")
    assert r.status_code == 409
    assert _count(migrated_db, "AUD-ROLLBACK") == 0


def test_commit_failure_is_not_reported_as_success(client, migrated_db):
    # 핵심: commit이 실패하면 200이 아니라 오류가 나가야 함 (contracts §5-D)
    r = client.post(f"{API_PREFIX}/t/commit-fails")
    assert r.status_code == 500
    assert r.json()["error"]["code"] == "INTERNAL_ERROR"
    assert _count(migrated_db, "AUD-BAD") == 0


@pytest.mark.parametrize(
    ("name", "status", "code", "details"),
    [
        ("stale", 409, "ROW_VERSION_CONFLICT", {}),
        ("orm-stale", 409, "ROW_VERSION_CONFLICT", {}),  # DB 낙관적 잠금 충돌도 500이 아니라 409
        ("not-found", 404, "NOT_FOUND", {}),
        ("evidence", 409, "INVALID_STATE_TRANSITION", {}),
        ("hash", 409, "HASH_MISMATCH", {}),
        ("version", 409, "VERSION_MISMATCH", {}),
        ("release-404", 404, "NOT_FOUND", {}),
        ("release-reason", 422, "VALIDATION_ERROR", {}),
    ],
)
def test_domain_errors_use_common_error_format(client, name, status, code, details):
    r = client.get(f"{API_PREFIX}/t/raise/{name}", headers={"X-Request-ID": "req-9"})
    assert r.status_code == status
    error = r.json()["error"]
    assert (error["code"], error["details"], error["request_id"]) == (code, details, "req-9")
    assert error["message"]


def test_unexpected_error_hides_internals(client):
    r = client.get(f"{API_PREFIX}/t/raise/boom")
    assert r.status_code == 500
    assert r.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "secret_table" not in r.text


def test_unknown_path_and_invalid_body(client):
    r = client.get(f"{API_PREFIX}/no-such-path")
    assert (r.status_code, r.json()["error"]["code"]) == (404, "NOT_FOUND")
    r = client.post(f"{API_PREFIX}/t/validate", json={"n": "not-a-number"})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")
    assert r.json()["error"]["details"]["errors"]


def test_actor_comes_from_headers_and_is_required(client):
    r = client.get(f"{API_PREFIX}/t/whoami", headers=ACTOR_HEADERS)
    assert r.json() == {"actor_id": "qa-1", "role": "QA", "department": "QA"}
    r = client.get(f"{API_PREFIX}/t/whoami", headers={"X-Actor-Id": "qa-1"})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "ACCESS_DENIED")


def test_actor_is_verified_against_people(client, migrated_db):
    # 공통 확인 (acl.md §6): 등록표와 다르면 403, 부서는 헤더가 아니라 등록표 값
    r = client.get(f"{API_PREFIX}/t/whoami", headers={"X-Actor-Id": "val-1", "X-Actor-Role": "ASSIGNEE", "X-Actor-Department": "QA"})
    assert r.json() == {"actor_id": "val-1", "role": "ASSIGNEE", "department": "VALIDATION"}
    for headers, reason in [
        ({"X-Actor-Id": "nobody", "X-Actor-Role": "ASSIGNEE"}, "NOT_REGISTERED"),
        ({"X-Actor-Id": "val-1", "X-Actor-Role": "QA"}, "ROLE_NOT_REGISTERED"),
        ({"X-Actor-Id": "val-1", "X-Actor-Role": "TBD"}, "UNKNOWN_ROLE"),
        ({"X-Actor-Id": "demo-user", "X-Actor-Role": "QA_REVIEWER"}, "UNKNOWN_ROLE"),
    ]:
        r = client.get(f"{API_PREFIX}/t/whoami", headers=headers)
        assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": reason}
    with Session(migrated_db) as s:
        denied = s.scalars(select(AuditEvent).where(AuditEvent.event_type == "ACCESS_DENIED")).all()
    assert [e.payload["reason"] for e in denied] == ["NOT_REGISTERED", "ROLE_NOT_REGISTERED", "UNKNOWN_ROLE", "UNKNOWN_ROLE"]
    assert {e.payload["path"] for e in denied} == {f"{API_PREFIX}/t/whoami"}


def test_system_actor_cannot_call_api(client):
    # 시스템 actor(system-scheduler / SYSTEM, contracts §1, 2026-11-09)는 Audit Trail 기록용이라 API 요청 주체가 될 수 없음
    for headers, reason in [
        ({"X-Actor-Id": "system-scheduler", "X-Actor-Role": "SYSTEM"}, "UNKNOWN_ROLE"),
        ({"X-Actor-Id": "system-scheduler", "X-Actor-Role": "ASSIGNEE"}, "NOT_REGISTERED"),
        ({"X-Actor-Id": "val-1", "X-Actor-Role": "SYSTEM"}, "UNKNOWN_ROLE"),
    ]:
        r = client.get(f"{API_PREFIX}/t/whoami", headers=headers)
        assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": reason}


def test_rejection_is_recorded_even_with_long_path_or_headers(client, migrated_db):
    # 기록 칸(64자)보다 긴 경로·헤더여도 500이 아니라 403 + 기록
    long_id = "x" * 200
    r = client.get(f"{API_PREFIX}/t/whoami", headers={"X-Actor-Id": long_id, "X-Actor-Role": "R" * 100})
    assert r.status_code == 403
    with Session(migrated_db) as s:
        [e] = s.scalars(select(AuditEvent).where(AuditEvent.event_type == "ACCESS_DENIED")).all()
    assert (e.actor_id, len(e.actor_role), e.payload["reason"]) == ("x" * 64, 32, "UNKNOWN_ROLE")
