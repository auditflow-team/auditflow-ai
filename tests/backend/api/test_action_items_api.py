"""Action Item API 테스트 (담당: 유수환). contracts §3, §3.1."""

import uuid
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Auditor, Person
from app.main import API_PREFIX, create_app
from scripts.seed_people import seed_people
from support_people import test_auditor

SCRIBE = {"X-Actor-Id": "scribe-1", "X-Actor-Role": "SCRIBE", "X-Actor-Department": "QA"}
SCOPE = {"product_code": "P-01", "lot_code": "L-2507", "change_number": "CHG-2507"}


@pytest.fixture
def api(migrated_db):
    with Session(migrated_db) as s, s.begin():
        seed_people(s)
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        # 감사 요청은 감사관 필수 (auditor_id NOT NULL, 신예림 8a3f2c6d1e57) → 테스트 감사관 Z의 요청
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="CHG-2507 Validation Report")
        auditor = Auditor(audit_session_id=sess.id, code="A", name="감사관 A")
        s.add_all([req, auditor])
        s.flush()
        with_auditor = AuditRequest(audit_session_id=sess.id, auditor_id=auditor.auditor_id, raw_text="VR-0412")
        s.add(with_auditor)
        s.flush()
        ids = {"session": sess.id, "request": req.id, "request_a": with_auditor.id, "auditor": auditor.auditor_id}
    return TestClient(create_app(), raise_server_exceptions=False), migrated_db, ids


def _draft(engine, ids, codes=("VALIDATION",), **kw) -> str:
    with Session(engine) as s, s.begin():
        item = ActionItem(audit_session_id=ids["session"], audit_request_id=ids["request"], title="VR", source="LLM",
                          status="DRAFT", evidence_type_codes=list(codes), **{**SCOPE, **kw})  # fmt: skip
        s.add(item)
        s.flush()
        return str(item.id)


def _events(engine, kind):
    with Session(engine) as s:
        return [e.payload for e in s.scalars(select(AuditEvent).where(AuditEvent.event_type == kind).order_by(AuditEvent.id))]


def test_actor_headers_are_required(api):
    client, _, ids = api
    r = client.get(f"{API_PREFIX}/action-items", params={"audit_session_id": str(ids["session"])})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "ACCESS_DENIED")


def test_list_returns_contract_fields(api):
    client, engine, ids = api
    item_id = _draft(engine, ids)
    r = client.get(f"{API_PREFIX}/action-items", params={"audit_session_id": str(ids["session"])}, headers=SCRIBE)
    assert r.status_code == 200
    body = r.json()
    assert (body["total"], body["limit"], body["offset"]) == (1, 50, 0)
    [item] = body["items"]
    assert item["id"] == item_id
    assert set(item) >= {"id", "audit_session_id", "audit_request_id", "title", "description", "evidence_type_codes", "status",
                         "department_codes", "assignee_id", "reviewer_id", "needs_reassignment", "source",
                         "product_code", "lot_code", "change_number", "row_version", "status_changed_at", "display_no",
                         "qa_approved", "scheduled"}  # fmt: skip
    assert item["status_changed_at"] is not None  # 만들 때는 생성 시각 (contracts §3.1)
    assert (item["status"], item["department_codes"], item["assignee_id"], item["needs_reassignment"]) == ("DRAFT", [], None, False)
    assert (item["qa_approved"], item["scheduled"]) == (False, False)  # 화면 단계 이름용 (2026-11-13 ADR-018)


def test_confirm_assigns_department_assignee_and_reviewer(api):
    client, engine, ids = api
    item_id = _draft(engine, ids)
    r = client.post(f"{API_PREFIX}/action-items/{item_id}/confirm", json={"unrestricted_scope_fields": []}, headers=SCRIBE)
    assert r.status_code == 200, r.text
    item = r.json()
    assert (item["status"], item["department_codes"], item["assignee_id"], item["reviewer_id"]) == ("ASSIGNED", ["VALIDATION"], "val-1", "qa-1")
    [confirmed] = _events(engine, "ACTION_ITEM_CONFIRMED")
    [assigned] = _events(engine, "DEPARTMENT_ASSIGNED")
    assert (assigned["assignee_id"], assigned["reviewer_id"]) == ("val-1", "qa-1")


def test_status_changed_at_moves_with_status_only(api):
    """contracts §3.1: 상태가 바뀔 때만 갱신. DRAFT 수정(제목)은 시각을 바꾸지 않음."""
    client, engine, ids = api
    item_id = _draft(engine, ids)
    url = f"{API_PREFIX}/action-items/{item_id}"
    created = datetime.fromisoformat(client.get(url, headers=SCRIBE).json()["status_changed_at"])
    edited = client.patch(url, json={"title": "VR-0412"}, headers=SCRIBE).json()
    assert datetime.fromisoformat(edited["status_changed_at"]) == created
    confirmed = client.post(f"{url}/confirm", json={"unrestricted_scope_fields": []}, headers=SCRIBE).json()
    after = datetime.fromisoformat(confirmed["status_changed_at"])
    assert after > created
    assert datetime.fromisoformat(client.get(url, headers=SCRIBE).json()["status_changed_at"]) == after


def test_confirm_requires_unrestricted_for_empty_scope(api):
    client, engine, ids = api
    item_id = _draft(engine, ids, lot_code=None)
    r = client.post(f"{API_PREFIX}/action-items/{item_id}/confirm", json={"unrestricted_scope_fields": []}, headers=SCRIBE)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "INVALID_STATE_TRANSITION")
    ok = client.post(f"{API_PREFIX}/action-items/{item_id}/confirm", json={"unrestricted_scope_fields": ["lot_code"]}, headers=SCRIBE)
    assert ok.status_code == 200, ok.text


def test_confirm_with_unavailable_default_assignee_saves_nothing(api):
    client, engine, ids = api
    with Session(engine) as s, s.begin():
        s.get(Person, "val-1").active = False
    item_id = _draft(engine, ids)
    r = client.post(f"{API_PREFIX}/action-items/{item_id}/confirm", json={}, headers=SCRIBE)
    err = r.json()["error"]
    assert (r.status_code, err["code"], err["details"]["reason"]) == (409, "DEFAULT_ASSIGNEE_UNAVAILABLE", "ASSIGNEE_UNAVAILABLE")
    with Session(engine) as s:  # 확정도 저장되지 않음 (한 트랜잭션)
        assert s.get(ActionItem, uuid.UUID(item_id)).status == "DRAFT"
    assert _events(engine, "ACTION_ITEM_CONFIRMED") == []


def test_confirm_accepts_mixed_departments(api):
    # 2026-11-13: 부서가 섞여도 확정·배정됨 (담당은 첫 번째 증빙 코드 기준, contracts §3.1)
    client, engine, ids = api
    item_id = _draft(engine, ids, codes=("VALIDATION", "DEVIATION"))
    r = client.post(f"{API_PREFIX}/action-items/{item_id}/confirm", json={}, headers=SCRIBE)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["assignee_id"]) == ("ASSIGNED", "val-1")


def test_confirm_twice_is_a_state_error(api):
    client, engine, ids = api
    item_id = _draft(engine, ids)
    assert client.post(f"{API_PREFIX}/action-items/{item_id}/confirm", json={}, headers=SCRIBE).status_code == 200
    r = client.post(f"{API_PREFIX}/action-items/{item_id}/confirm", json={}, headers=SCRIBE)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "INVALID_STATE_TRANSITION")


def test_patch_draft_records_changed_fields_only(api):
    client, engine, ids = api
    item_id = _draft(engine, ids)
    r = client.patch(f"{API_PREFIX}/action-items/{item_id}",
                     json={"title": "VR-0412", "evidence_type_codes": ["VALIDATION", "STABILITY", "VALIDATION"], "lot_code": "L-2507"},
                     headers=SCRIBE)  # fmt: skip
    assert r.status_code == 200, r.text
    assert (r.json()["title"], r.json()["evidence_type_codes"]) == ("VR-0412", ["VALIDATION", "STABILITY"])
    [edited] = _events(engine, "ACTION_ITEM_EDITED")
    assert set(edited["after"]) == {"title", "evidence_type_codes"}  # lot_code는 같은 값이라 기록 안 함


@pytest.mark.parametrize(
    ("body", "reason"),
    [({"evidence_type_codes": ["NOT_A_CODE"]}, "UNKNOWN_EVIDENCE_CODE")],  # 부서 섞임은 2026-11-13부터 허용
)  # fmt: skip
def test_patch_rejects_bad_codes(api, body, reason):
    client, engine, ids = api
    item_id = _draft(engine, ids)
    r = client.patch(f"{API_PREFIX}/action-items/{item_id}", json=body, headers=SCRIBE)
    assert (r.status_code, r.json()["error"]["details"]["reason"]) == (422, reason)


def test_patch_rules(api):
    client, engine, ids = api
    item_id = _draft(engine, ids)
    assert client.patch(f"{API_PREFIX}/action-items/{item_id}", json={"relevance_score": 0.9}, headers=SCRIBE).status_code == 422
    assert client.patch(f"{API_PREFIX}/action-items/{item_id}", json={"title": None}, headers=SCRIBE).status_code == 422
    stale = client.patch(f"{API_PREFIX}/action-items/{item_id}", json={"title": "x", "expected_row_version": 99}, headers=SCRIBE)
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "ROW_VERSION_CONFLICT")
    client.post(f"{API_PREFIX}/action-items/{item_id}/confirm", json={}, headers=SCRIBE)
    after = client.patch(f"{API_PREFIX}/action-items/{item_id}", json={"title": "x"}, headers=SCRIBE)
    assert (after.status_code, after.json()["error"]["code"]) == (409, "INVALID_STATE_TRANSITION")  # DRAFT만


def test_manual_create(api):
    client, engine, ids = api
    r = client.post(f"{API_PREFIX}/action-items", json={"audit_request_id": str(ids["request"]), "source": "MANUAL"}, headers=SCRIBE)
    assert r.status_code == 201, r.text
    item = r.json()
    assert (item["status"], item["source"], item["audit_session_id"]) == ("DRAFT", "MANUAL", str(ids["session"]))
    [created] = _events(engine, "ACTION_ITEM_EDITED")
    assert created["change"] == "CREATED_MANUALLY"
    assert item["display_no"] == "Z-01"  # 그 요청 감사관(Z)의 다음 번호 (NOT NULL 이후 감사관 없는 요청은 없음)
    missing = client.post(f"{API_PREFIX}/action-items", json={"audit_request_id": str(uuid.uuid4())}, headers=SCRIBE)
    assert missing.status_code == 404


def test_manual_create_numbers_by_request_auditor_and_skips_taken_numbers(api):
    """contracts §3.1: 같은 감사관 번호를 이어 받음. UNIQUE에 걸리면 다음 번호로 다시 시도."""
    client, engine, ids = api
    with Session(engine) as s, s.begin():  # 누가 A-02를 직접 넣어 둔 상황 (순번은 그대로 0)
        s.add(ActionItem(audit_session_id=ids["session"], audit_request_id=ids["request_a"], title="x", source="MANUAL",
                         status="DRAFT", evidence_type_codes=[], display_no="A-02"))  # fmt: skip
    body = {"audit_request_id": str(ids["request_a"])}
    nos = [client.post(f"{API_PREFIX}/action-items", json=body, headers=SCRIBE).json()["display_no"] for _ in range(2)]
    assert nos == ["A-01", "A-03"]
    with Session(engine) as s:
        assert s.get(Auditor, ids["auditor"]).last_seq == 3  # 건너뛴 A-02도 다시 쓰지 않음


def test_list_shows_needs_reassignment_and_filters_status(api):
    client, engine, ids = api
    a = _draft(engine, ids)
    _draft(engine, ids, codes=("MBR",))
    client.post(f"{API_PREFIX}/action-items/{a}/confirm", json={}, headers=SCRIBE)
    with Session(engine) as s, s.begin():
        s.get(Person, "qa-1").active = False  # a의 책임자
    r = client.get(f"{API_PREFIX}/action-items", params={"audit_session_id": str(ids["session"]), "status": "ASSIGNED"}, headers=SCRIBE)
    [item] = r.json()["items"]
    assert (item["id"], item["status"], item["needs_reassignment"]) == (a, "ASSIGNED", True)
    one = client.get(f"{API_PREFIX}/action-items/{a}", headers=SCRIBE).json()
    assert one["needs_reassignment"] is True
    assert client.get(f"{API_PREFIX}/action-items/{uuid.uuid4()}", headers=SCRIBE).status_code == 404


ADMIN = {"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"}


def _register_admin(engine) -> None:
    """등록된 활성 ADMIN이어야 '역할 때문에' 막히는지 확인할 수 있음 (미등록이면 NOT_REGISTERED로 막혀 버림)."""
    with Session(engine) as s, s.begin():
        if s.get(Person, "admin-1") is None:
            s.add(Person(person_id="admin-1", name="테스트 관리자", department_code="QA", roles=["ADMIN"]))


@pytest.mark.parametrize("call", ["patch", "confirm", "reassign", "create"])
def test_admin_cannot_change_action_items(api, call):
    """contracts §1: ADMIN은 인원 관리만 — 수정·확정·담당자 변경·직접 추가 모두 403, 아무것도 바뀌지 않음 (2026-11-10 최윤지 통합 검증 결함)."""
    client, engine, ids = api
    _register_admin(engine)
    item_id = _draft(engine, ids)
    url = f"{API_PREFIX}/action-items/{item_id}"
    with Session(engine) as s:
        before = s.get(ActionItem, uuid.UUID(item_id))
        snapshot = (before.title, before.status, before.row_version)
        items_before = s.scalar(select(func.count()).select_from(ActionItem))
        events_before = s.scalar(select(func.count()).select_from(AuditEvent))
    r = {
        "patch": lambda: client.patch(url, json={"title": "관리자가 바꾼 제목"}, headers=ADMIN),
        "confirm": lambda: client.post(f"{url}/confirm", json={"unrestricted_scope_fields": []}, headers=ADMIN),
        "reassign": lambda: client.post(f"{url}/reassign", json={"new_assignee_id": "val-2", "reason": "x"}, headers=ADMIN),
        "create": lambda: client.post(f"{API_PREFIX}/action-items", json={"audit_request_id": str(ids["request_a"])}, headers=ADMIN),
    }[call]()
    assert r.status_code == 403, r.text
    assert (r.json()["error"]["code"], r.json()["error"]["details"]["reason"]) == ("ACCESS_DENIED", "ROLE_NOT_ALLOWED")
    with Session(engine) as s:
        after = s.get(ActionItem, uuid.UUID(item_id))
        assert (after.title, after.status, after.row_version) == snapshot
        assert s.scalar(select(func.count()).select_from(ActionItem)) == items_before
        assert s.scalar(select(func.count()).select_from(AuditEvent)) == events_before


def test_admin_is_rejected_before_existence_check(api):
    """없는 건이어도 404가 아니라 403 — 역할 검사가 먼저 (존재 여부를 알려 주지 않음)."""
    client, engine, _ = api
    _register_admin(engine)
    r = client.patch(f"{API_PREFIX}/action-items/{uuid.uuid4()}", json={"title": "x"}, headers=ADMIN)
    assert (r.status_code, r.json()["error"]["details"]["reason"]) == (403, "ROLE_NOT_ALLOWED")


@pytest.mark.parametrize("call", ["patch", "create", "reassign"])
def test_closed_session_blocks_action_item_changes(api, call):
    """contracts §3.5: 감사 종료 뒤 변경 금지 → 409 AUDIT_SESSION_CLOSED, 아무것도 바뀌지 않음 (2026-11-10 신예림 시연 점검)."""
    client, engine, ids = api
    item_id = _draft(engine, ids)
    with Session(engine) as s, s.begin():
        s.get(AuditSession, ids["session"]).status = "CLOSED"
        before = s.get(ActionItem, uuid.UUID(item_id))
        snapshot = (before.title, before.assignee_id, before.row_version)
        items_before = s.scalar(select(func.count()).select_from(ActionItem))
    url = f"{API_PREFIX}/action-items/{item_id}"
    r = {
        "patch": lambda: client.patch(url, json={"title": "종료 뒤 수정"}, headers=SCRIBE),
        "create": lambda: client.post(f"{API_PREFIX}/action-items", json={"audit_request_id": str(ids["request_a"])}, headers=SCRIBE),
        "reassign": lambda: client.post(f"{url}/reassign", json={"new_assignee_id": "val-2", "reason": "x"}, headers=SCRIBE),
    }[call]()
    assert r.status_code == 409, r.text
    assert (r.json()["error"]["code"], r.json()["error"]["details"]["reason"]) == ("INVALID_STATE_TRANSITION", "AUDIT_SESSION_CLOSED")
    with Session(engine) as s:
        after = s.get(ActionItem, uuid.UUID(item_id))
        assert (after.title, after.assignee_id, after.row_version) == snapshot
        assert s.scalar(select(func.count()).select_from(ActionItem)) == items_before
    assert client.get(url, headers=SCRIBE).status_code == 200  # 조회는 종료 뒤에도 됨
