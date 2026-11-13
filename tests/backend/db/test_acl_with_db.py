"""사내 문서 열람 범위 (app.governance.acl) DB 테스트 — 2026-11-12: 사람별 권한표 삭제, 등록된 직원은 모든 문서 (ADMIN 제외)."""

import uuid
from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Document
from app.governance.acl import AclDenied, readable_document_ids, search_allowed_document_ids
from app.governance.audit_trail import ActorContext
from support_people import test_assignment, test_auditor

FULL = ActorContext("demo-user", "ASSIGNEE", "VALIDATION")
LIMITED = ActorContext("demo-limited", "ASSIGNEE", "VALIDATION")


def _item(s: Session) -> ActionItem:
    sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
    s.add(sess)
    s.flush()
    req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
    s.add(req)
    s.flush()
    item = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="VR", source="LLM", status="ASSIGNED", **test_assignment(s))
    s.add(item)
    s.flush()
    return item


def _doc(s: Session, disclosure_class: str) -> uuid.UUID:
    doc_id = uuid.uuid4()
    s.add(Document(
        id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"VR-{doc_id.hex[:6]}", version="v1.0",
        sha256=doc_id.hex * 2, title="VR", document_type="Validation", approval_status="APPROVED",
        effective_from=date(2025, 8, 1), owner_department="QA", disclosure_class=disclosure_class, raw_metadata={},
    ))  # fmt: skip
    s.flush()
    return doc_id


@pytest.fixture
def world(migrated_db):
    with Session(migrated_db) as s, s.begin():
        item_id = _item(s).id
        docs = {c: _doc(s, c) for c in ("AUDIT_DISCLOSABLE", "RESTRICTED", "INTERNAL_ONLY")}
    return migrated_db, item_id, docs


def _allowed(engine, item_id, actor, **kw):
    with Session(engine) as s:
        return search_allowed_document_ids(s, actor, s.get(ActionItem, item_id), **kw)


def test_every_staff_member_sees_every_document_class(world):
    """사람별 권한표가 없어졌으므로, 예전 '제한 사용자'(demo-limited)도 제한·내부 문서까지 모두 봄."""
    engine, item_id, docs = world
    for actor in (FULL, LIMITED, ActorContext("val-1", "ASSIGNEE", "VALIDATION"), ActorContext("head-1", "QA", "QA")):
        assert _allowed(engine, item_id, actor) == frozenset(docs.values())


def test_role_and_department_do_not_change_scope(world):
    engine, item_id, docs = world
    for role, dept in [("QA", "QA"), ("QA_HEAD", None), ("SCRIBE", None)]:
        assert _allowed(engine, item_id, ActorContext("demo-limited", role, dept)) == frozenset(docs.values())


@pytest.mark.parametrize("actor", [ActorContext("", "ASSIGNEE", None), ActorContext("admin-1", "ADMIN", None)])
def test_empty_actor_and_admin_are_denied_not_empty(world, actor):
    """빈 결과로 바꾸지 않고 거부 (contracts §1: ADMIN은 문서 권한 없음). 등록·활성 확인은 API 공통 요청 주체 확인이 먼저 함."""
    engine, item_id, docs = world
    with pytest.raises(AclDenied):
        _allowed(engine, item_id, actor)
    with Session(engine) as s:
        assert readable_document_ids(s, actor, set(docs.values())) == frozenset()  # 조회 응답 가리기용은 빈 집합


def test_missing_action_item_is_denied(world):
    engine, _, _ = world
    with Session(engine) as s, pytest.raises(AclDenied):
        search_allowed_document_ids(s, FULL, None)


def test_acl_is_read_only(world):
    engine, item_id, _ = world
    with Session(engine) as s:
        before = s.scalar(select(func.count()).select_from(AuditEvent))
    _allowed(engine, item_id, FULL)
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(AuditEvent)) == before
