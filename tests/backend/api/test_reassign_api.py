"""담당자 변경 · 비활성 인원 재배정 API 테스트 (담당: 유수환). contracts §3.1 P5, proposal-people-registry.md §4."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Person
from app.main import API_PREFIX, create_app
from scripts.seed_people import seed_people
from support_people import test_auditor

SCOPE = {"product_code": "P-01", "lot_code": "L-2507", "change_number": "CHG-2507"}


def _h(actor_id: str, role: str) -> dict:
    return {"X-Actor-Id": actor_id, "X-Actor-Role": role}


SCRIBE = _h("scribe-1", "SCRIBE")
VAL1 = _h("val-1", "ASSIGNEE")  # A-01(VALIDATION)의 기본 담당자, 등록 책임자 qa-1
VAL2 = _h("val-2", "ASSIGNEE")  # 같은 부서 담당자
REVIEWER = _h("qa-1", "REVIEWER")
LEAD = _h("lead-1", "BACK_ROOM_LEAD")


@pytest.fixture
def api(migrated_db):
    with Session(migrated_db) as s, s.begin():
        seed_people(s)
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="CHG-2507 Validation Report")
        s.add(req)
        s.flush()
        ids = {"session": sess.id, "request": req.id}
    return TestClient(create_app(), raise_server_exceptions=False), migrated_db, ids


def _assigned(client, engine, ids, codes=("VALIDATION",)) -> str:
    """DRAFT를 만들고 확정 API로 ASSIGNED까지 (VALIDATION → 담당 val-1 / 책임 qa-1)."""
    with Session(engine) as s, s.begin():
        item = ActionItem(audit_session_id=ids["session"], audit_request_id=ids["request"], title="VR", source="LLM",
                          status="DRAFT", evidence_type_codes=list(codes), **SCOPE)  # fmt: skip
        s.add(item)
        s.flush()
        item_id = str(item.id)
    r = client.post(f"{API_PREFIX}/action-items/{item_id}/confirm", json={"unrestricted_scope_fields": []}, headers=SCRIBE)
    assert r.status_code == 200, r.text
    return item_id


def _set_status(engine, item_id: str, status: str) -> None:
    """테스트 준비용: 상태만 바꿈 (증빙 제출 과정 없이)."""
    with Session(engine) as s, s.begin():
        s.get(ActionItem, uuid.UUID(item_id)).status = status


def _person(engine, person_id: str, **changes) -> None:
    with Session(engine) as s, s.begin():
        p = s.get(Person, person_id)
        for k, v in changes.items():
            setattr(p, k, v)


def _item(engine, item_id: str) -> ActionItem:
    with Session(engine) as s:
        item = s.get(ActionItem, uuid.UUID(item_id))
        s.expunge(item)
        return item


def _changed_events(engine) -> list[dict]:
    with Session(engine) as s:
        return [e.payload for e in s.scalars(select(AuditEvent).where(AuditEvent.event_type == "ASSIGNEE_CHANGED").order_by(AuditEvent.id))]


def _post(client, item_id, headers, **body):
    return client.post(f"{API_PREFIX}/action-items/{item_id}/reassign", json={"reason": "담당 범위 아님", **body}, headers=headers)


def _err(r):
    e = r.json()["error"]
    return r.status_code, e["code"], e.get("details", {}).get("reason")


# ---------- 담당자 본인 변경 (P5) ----------


@pytest.mark.parametrize("status", ["ASSIGNED", "COLLECTING"])
def test_assignee_hands_over_to_same_department_and_reviewer_follows(api, status):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    _set_status(engine, item_id, status)
    before = _item(engine, item_id)

    r = _post(client, item_id, VAL1, new_assignee_id="val-2", expected_row_version=before.row_version)

    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["assignee_id"], body["reviewer_id"], body["status"]) == ("val-2", "qa-1", status)  # 상태는 그대로
    assert body["row_version"] == before.row_version + 1
    after = _item(engine, item_id)
    assert after.status_changed_at == before.status_changed_at  # 재배정은 상태 시각을 바꾸지 않음
    [event] = _changed_events(engine)
    assert event["before"] == {"assignee_id": "val-1", "reviewer_id": "qa-1"}
    assert event["after"] == {"assignee_id": "val-2", "reviewer_id": "qa-1"}
    assert (event["reason"], event["trigger"], event["status"]) == ("담당 범위 아님", "SELF", status)


def test_reviewer_follows_new_assignees_registered_reviewer(api):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    _person(engine, "val-2", reviewer_id="head-1")  # 새 담당자의 등록 책임자가 다르면 그 사람으로 바뀜
    r = _post(client, item_id, VAL1, new_assignee_id="val-2")
    assert r.status_code == 200, r.text
    assert (r.json()["assignee_id"], r.json()["reviewer_id"]) == ("val-2", "head-1")


def test_only_current_assignee_can_hand_over(api):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    assert _err(_post(client, item_id, VAL2, new_assignee_id="val-2")) == (403, "ACCESS_DENIED", "NOT_ITEM_ASSIGNEE")
    assert _changed_events(engine) == []


@pytest.mark.parametrize("headers", [REVIEWER, SCRIBE, _h("head-1", "QA")])
def test_other_roles_cannot_reassign(api, headers):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    assert _err(_post(client, item_id, headers, new_assignee_id="val-2")) == (403, "ACCESS_DENIED", "ROLE_NOT_ALLOWED")


@pytest.mark.parametrize("status", ["SUBMITTED", "QA_REVIEW", "AUDIT_READY"])
def test_cannot_reassign_after_submission(api, status):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    _set_status(engine, item_id, status)
    assert _err(_post(client, item_id, VAL1, new_assignee_id="val-2")) == (409, "INVALID_STATE_TRANSITION", "STATUS_NOT_REASSIGNABLE")
    assert _item(engine, item_id).assignee_id == "val-1"


@pytest.mark.parametrize(
    ("new_assignee_id", "reason"),
    [
        (None, "NEW_ASSIGNEE_REQUIRED"),
        ("val-1", "SAME_ASSIGNEE"),
        ("qa-2", "DEPARTMENT_MISMATCH"),  # 다른 부서는 TBD (§9) → MVP는 같은 부서만
        ("qa-1", "ASSIGNEE_UNAVAILABLE"),  # ASSIGNEE 역할 없음
        ("nobody", "ASSIGNEE_UNAVAILABLE"),
    ],
)
def test_new_assignee_must_be_usable(api, new_assignee_id, reason):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    assert _err(_post(client, item_id, VAL1, new_assignee_id=new_assignee_id)) == (422, "VALIDATION_ERROR", reason)


def test_inactive_candidate_is_rejected(api):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    _person(engine, "val-2", active=False)
    assert _err(_post(client, item_id, VAL1, new_assignee_id="val-2")) == (422, "VALIDATION_ERROR", "ASSIGNEE_UNAVAILABLE")


def test_new_assignee_without_usable_reviewer_is_rejected(api):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    _person(engine, "val-2", reviewer_id=None)
    assert _err(_post(client, item_id, VAL1, new_assignee_id="val-2")) == (422, "VALIDATION_ERROR", "REVIEWER_UNAVAILABLE")
    assert _item(engine, item_id).assignee_id == "val-1"


def test_reason_is_required(api):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    assert _err(_post(client, item_id, VAL1, new_assignee_id="val-2", reason="   ")) == (422, "VALIDATION_ERROR", "REASON_REQUIRED")
    r = client.post(f"{API_PREFIX}/action-items/{item_id}/reassign", json={"new_assignee_id": "val-2"}, headers=VAL1)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")


def test_unknown_fields_are_rejected(api):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    r = _post(client, item_id, VAL1, new_assignee_id="val-2", reviewer_id="head-1")  # 책임자는 서버가 정함
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")


def test_stale_row_version_is_rejected(api):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    stale = _item(engine, item_id).row_version - 1
    assert _err(_post(client, item_id, VAL1, new_assignee_id="val-2", expected_row_version=stale))[:2] == (409, "ROW_VERSION_CONFLICT")


def test_unknown_item_is_404(api):
    client, _, _ = api
    r = _post(client, uuid.uuid4(), VAL1, new_assignee_id="val-2")
    assert (r.status_code, r.json()["error"]["code"]) == (404, "NOT_FOUND")


# ---------- 비활성 인원 재배정 (BACK_ROOM_LEAD) ----------


def test_lead_cannot_reassign_when_everyone_is_active(api):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    assert _err(_post(client, item_id, LEAD, new_assignee_id="val-2")) == (409, "INVALID_STATE_TRANSITION", "REASSIGNMENT_NOT_NEEDED")


def test_lead_reassigns_when_assignee_is_inactive(api):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    _person(engine, "val-1", active=False)
    listed = client.get(f"{API_PREFIX}/action-items/{item_id}", headers=LEAD).json()
    assert listed["needs_reassignment"] is True

    r = _post(client, item_id, LEAD, new_assignee_id="val-2")

    assert r.status_code == 200, r.text
    assert (r.json()["assignee_id"], r.json()["reviewer_id"], r.json()["needs_reassignment"]) == ("val-2", "qa-1", False)
    [event] = _changed_events(engine)
    assert (event["trigger"], event["before"]["assignee_id"], event["after"]["assignee_id"]) == ("INACTIVE_REASSIGN", "val-1", "val-2")


def test_lead_must_pick_new_assignee_when_assignee_is_inactive(api):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    _person(engine, "val-1", active=False)
    assert _err(_post(client, item_id, LEAD)) == (422, "VALIDATION_ERROR", "NEW_ASSIGNEE_REQUIRED")


def test_lead_resets_only_reviewer_when_reviewer_is_inactive(api):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    _person(engine, "val-1", reviewer_id="head-1")  # 담당자의 등록 책임자를 먼저 바꿔 둠 (시드 수정에 해당)
    _person(engine, "qa-1", active=False)

    r = _post(client, item_id, LEAD)

    assert r.status_code == 200, r.text
    assert (r.json()["assignee_id"], r.json()["reviewer_id"]) == ("val-1", "head-1")
    [event] = _changed_events(engine)
    assert event["before"] == {"assignee_id": "val-1", "reviewer_id": "qa-1"}
    assert event["after"] == {"assignee_id": "val-1", "reviewer_id": "head-1"}


def test_lead_cannot_change_active_assignee_when_only_reviewer_is_inactive(api):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    _person(engine, "val-1", reviewer_id="head-1")
    _person(engine, "qa-1", active=False)
    assert _err(_post(client, item_id, LEAD, new_assignee_id="val-2")) == (422, "VALIDATION_ERROR", "ASSIGNEE_STILL_ACTIVE")


def test_lead_reviewer_reset_fails_when_registered_reviewer_is_still_inactive(api):
    client, engine, ids = api
    item_id = _assigned(client, engine, ids)
    _person(engine, "qa-1", active=False)  # val-1의 등록 책임자도 qa-1 → 다시 지정할 사람이 없음
    assert _err(_post(client, item_id, LEAD)) == (422, "VALIDATION_ERROR", "REVIEWER_UNAVAILABLE")
    assert _item(engine, item_id).reviewer_id == "qa-1"
