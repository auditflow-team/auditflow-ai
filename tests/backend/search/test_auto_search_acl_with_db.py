"""자동 검색 접근 확인(SearchService.check_access) + 실제 검색 ACL(app.governance.acl, ADR-014) + 실제 마이그레이션 DB.

check_access는 /auto-search가 저장된 request_text로 검색하기 전에 부릅니다 (contracts §5-K, PROPOSED).
ADR-014(2026-11-12) 이후 ACL 정책: 등록 직원은 모든 문서, 빈 요청 주체와 ADMIN은 거부.
여기서는 check_access가 그 정책을 그대로 따르고, search()와 같은 순서(ACL 403 → 404 → 422)를 지키며,
검색·기록을 하지 않는지 확인합니다. Needs TEST_DATABASE_URL (CI: throwaway pgvector service).
"""

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent
from app.governance.acl import search_allowed_document_ids
from app.governance.audit_trail import ActorContext
from app.search.service import SearchForbidden, SearchNotFound, SearchService, SearchValidationError
from test_search_acl_with_db import world  # noqa: F401 — 같은 DB fixture 재사용


def _check(world, actor_id, role="ASSIGNEE", item_id=None, session_id=None):
    engine, real_item_id, real_session_id, _, runtime = world
    with Session(engine) as s, s.begin():
        item = SearchService(acl=search_allowed_document_ids, runtime=runtime).check_access(
            s, ActorContext(actor_id, role, "VALIDATION"), item_id or real_item_id, session_id or real_session_id)
        return item.id


def _search_events(engine):
    with Session(engine) as s:
        return list(s.scalars(select(AuditEvent).where(AuditEvent.event_type == "SEARCH_EXECUTED")))


def test_registered_staff_pass_and_nothing_is_searched_or_recorded(world):
    """ADR-014: 사람별 권한표 없이 등록 직원이면 통과. check_access는 검색도 SEARCH_EXECUTED 기록도 하지 않음."""
    for actor_id in ("demo-user", "demo-limited"):
        assert _check(world, actor_id) == world[1]
    assert _search_events(world[0]) == []


@pytest.mark.parametrize(("actor_id", "role"), [("", "ASSIGNEE"), ("admin-1", "ADMIN")])
def test_empty_actor_and_admin_are_forbidden_like_search(world, actor_id, role):
    with pytest.raises(SearchForbidden):
        _check(world, actor_id, role=role)
    assert _search_events(world[0]) == []


@pytest.mark.parametrize("target", ["missing", "other_session"])
def test_denied_actor_cannot_tell_whether_the_action_item_exists(world, target):
    kw = {"missing": {"item_id": uuid.uuid4()}, "other_session": {"session_id": uuid.uuid4()}}[target]
    with pytest.raises(SearchForbidden) as denied:
        _check(world, "admin-1", role="ADMIN", **kw)
    with pytest.raises(SearchForbidden) as reference:
        _check(world, "admin-1", role="ADMIN")
    assert str(denied.value) == str(reference.value)


def test_registered_actor_gets_404_and_422_and_the_placeholder_is_never_added(world):
    engine, item_id, session_id, _, runtime = world
    service = SearchService(acl=search_allowed_document_ids, runtime=runtime)
    actor = ActorContext("demo-limited", "ASSIGNEE", "VALIDATION")
    with Session(engine) as s:
        with pytest.raises(SearchNotFound):
            service.check_access(s, actor, uuid.uuid4(), session_id)
        assert not s.new and not s.dirty
        with pytest.raises(SearchValidationError):
            service.check_access(s, actor, item_id, uuid.uuid4())
        assert not s.new and not s.dirty
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(ActionItem)) == 1
