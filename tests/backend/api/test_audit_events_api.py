"""Audit Trail 조회 API 테스트."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.page_source import get_page_source
from app.governance.audit_trail import ActorContext, record_event
from app.main import API_PREFIX, create_app

OWNER = {"X-Actor-Id": "val-1", "X-Actor-Role": "ASSIGNEE", "X-Actor-Department": "VALIDATION"}


@pytest.fixture
def client(migrated_db, api_people):
    app = create_app()
    app.dependency_overrides[get_page_source] = lambda: None
    return TestClient(app, raise_server_exceptions=False)


def _events(engine, session_id, n_items=2) -> list[str]:
    """세션에 이벤트를 쌓음: Action Item마다 EVIDENCE_SELECTED → VALIDATION_RUN 순서."""
    actor = ActorContext("val-1", "DEPARTMENT_OWNER", "VALIDATION")
    item_ids = []
    with Session(engine) as s, s.begin():
        for _ in range(n_items):
            item = str(uuid.uuid4())
            item_ids.append(item)
            for event in ("EVIDENCE_SELECTED", "VALIDATION_RUN"):
                record_event(s, event_type=event, actor=actor, entity_type="action_item", entity_id=item,
                             audit_session_id=session_id, payload={"note": event})  # fmt: skip
    return item_ids


def url(path: str) -> str:
    return f"{API_PREFIX}{path}"


def test_lists_session_events_newest_first_with_total(client, migrated_db):
    sid, other = uuid.uuid4(), uuid.uuid4()
    first, second = _events(migrated_db, sid)
    _events(migrated_db, other)  # 다른 세션은 섞이지 않음

    body = client.get(url("/audit-events"), params={"audit_session_id": str(sid)}, headers=OWNER).json()
    assert (body["total"], body["limit"], body["offset"]) == (4, 50, 0)
    assert [(e["entity_id"], e["event_type"]) for e in body["items"]] == [
        (second, "VALIDATION_RUN"), (second, "EVIDENCE_SELECTED"), (first, "VALIDATION_RUN"), (first, "EVIDENCE_SELECTED"),
    ]  # fmt: skip
    e = body["items"][0]
    assert e["actor"] == {"actor_id": "val-1", "role": "DEPARTMENT_OWNER", "department_code": "VALIDATION"}
    assert e["payload"] == {"note": "VALIDATION_RUN"} and e["audit_session_id"] == str(sid) and e["occurred_at"]

    oldest = client.get(url("/audit-events"), params={"audit_session_id": str(sid), "order": "oldest"}, headers=OWNER).json()
    assert [e["id"] for e in oldest["items"]] == sorted(e["id"] for e in body["items"])


def test_filters_and_paging(client, migrated_db):
    sid = uuid.uuid4()
    first, _ = _events(migrated_db, sid)
    by_entity = client.get(url("/audit-events"), params={"entity_type": "action_item", "entity_id": first}, headers=OWNER).json()
    assert by_entity["total"] == 2 and {e["entity_id"] for e in by_entity["items"]} == {first}

    by_type = client.get(url("/audit-events"), params={"audit_session_id": str(sid), "event_type": "VALIDATION_RUN"}, headers=OWNER).json()
    assert by_type["total"] == 2 and {e["event_type"] for e in by_type["items"]} == {"VALIDATION_RUN"}

    page1 = client.get(url("/audit-events"), params={"audit_session_id": str(sid), "limit": 3}, headers=OWNER).json()
    page2 = client.get(url("/audit-events"), params={"audit_session_id": str(sid), "limit": 3, "offset": 3}, headers=OWNER).json()
    assert (page1["total"], len(page1["items"]), len(page2["items"])) == (4, 3, 1)


@pytest.mark.parametrize(
    "params",
    [{"event_type": "NOT_AN_EVENT"}, {"limit": 0}, {"limit": 501}, {"offset": -1}, {"order": "random"}],
)
def test_invalid_query_is_rejected(client, params):
    r = client.get(url("/audit-events"), params=params, headers=OWNER)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_no_write_path_exists(client, method):
    # append-only: 기록을 만들거나 바꾸는 API 경로가 없음 (기록은 각 업무 처리 안에서만 남음)
    r = client.request(method.upper(), url("/audit-events"), json={})
    assert r.status_code == 405
