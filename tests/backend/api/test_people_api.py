"""인원 조회 API 테스트 — 읽기 전용 (담당: 유수환). contracts §3 "인원 조회", ADR-011 보완."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import Person
from app.demo_people import DEMO_PEOPLE
from app.main import API_PREFIX, create_app
from scripts.seed_people import seed_people

LEAD = {"X-Actor-Id": "lead-1", "X-Actor-Role": "BACK_ROOM_LEAD"}
FIELDS = {"person_id", "name", "department_code", "roles", "reviewer_id", "active"}


@pytest.fixture
def client(migrated_db):
    with Session(migrated_db) as s, s.begin():
        seed_people(s)
    return TestClient(create_app(), raise_server_exceptions=False), migrated_db


def _get(client, **params):
    return client.get(f"{API_PREFIX}/people", params=params, headers=LEAD)


def test_requires_actor(client):
    c, _ = client
    r = c.get(f"{API_PREFIX}/people")
    assert (r.status_code, r.json()["error"]["code"]) == (403, "ACCESS_DENIED")


def test_lists_seeded_people_with_display_fields_only(client):
    c, _ = client
    r = _get(c, limit=200)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == len(DEMO_PEOPLE)
    assert {p["person_id"] for p in body["items"]} == {p.person_id for p in DEMO_PEOPLE}
    for item in body["items"]:
        assert set(item) == FIELDS  # backup_id·row_version·시각은 내보내지 않음
    val1 = next(p for p in body["items"] if p["person_id"] == "val-1")
    assert val1 == {"person_id": "val-1", "name": "김도윤", "department_code": "VALIDATION", "roles": ["ASSIGNEE"],
                    "reviewer_id": "qa-1", "active": True}  # fmt: skip


def test_filters_by_department_role_and_active(client):
    c, engine = client
    with Session(engine) as s, s.begin():
        s.get(Person, "val-2").active = False

    picker = _get(c, department_code="VALIDATION", role="ASSIGNEE", active="true").json()
    assert [p["person_id"] for p in picker["items"]] == ["val-1"]

    all_validation = _get(c, department_code="VALIDATION", role="ASSIGNEE").json()  # 비활성도 이름 표시용으로 포함
    assert {(p["person_id"], p["active"]) for p in all_validation["items"]} == {("val-1", True), ("val-2", False)}

    reviewers = _get(c, role="REVIEWER").json()
    assert {p["person_id"] for p in reviewers["items"]} == {"head-1", "qa-1", "prd-2"}


def test_unknown_role_is_rejected(client):
    c, _ = client
    r = _get(c, role="BOSS")
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")


def test_pagination(client):
    c, _ = client
    first = _get(c, limit=2, offset=0).json()
    second = _get(c, limit=2, offset=2).json()
    assert (first["limit"], first["offset"], len(first["items"])) == (2, 0, 2)
    assert not {p["person_id"] for p in first["items"]} & {p["person_id"] for p in second["items"]}


def test_is_read_only(client):
    c, _ = client
    for method in ("post", "patch", "put", "delete"):
        r = getattr(c, method)(f"{API_PREFIX}/people", headers=LEAD)
        assert r.status_code == 405, method
