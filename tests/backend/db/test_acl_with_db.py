"""검색 ACL 허용 범위 (app.governance.acl) DB 테스트."""

import uuid
from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Document
from app.governance.acl import MOCK_SEARCH_GRANTS, AclDenied, search_allowed_document_ids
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


def test_grants_decide_by_disclosure_class_not_department(world):
    engine, item_id, docs = world
    assert _allowed(engine, item_id, FULL) == frozenset(docs.values())  # QA 소유 문서도 권한이 있으면 보임
    assert _allowed(engine, item_id, LIMITED) == {docs["AUDIT_DISCLOSABLE"]}


@pytest.mark.parametrize("actor_id", ["", "tester", "DEMO-USER"])
def test_unregistered_actor_is_denied_not_empty(world, actor_id):
    engine, item_id, _ = world
    with pytest.raises(AclDenied):
        _allowed(engine, item_id, ActorContext(actor_id, "ASSIGNEE", None))


def test_role_and_department_do_not_widen_scope(world):
    engine, item_id, docs = world
    for role, dept in [("QA", "QA"), ("QA_HEAD", None), ("TBD", "QA")]:
        assert _allowed(engine, item_id, ActorContext("demo-limited", role, dept)) == {docs["AUDIT_DISCLOSABLE"]}


def test_registered_with_no_classes_is_empty_and_unknown_class_is_denied(world):
    engine, item_id, _ = world
    assert _allowed(engine, item_id, FULL, grants={"demo-user": frozenset()}) == frozenset()
    with pytest.raises(AclDenied):
        _allowed(engine, item_id, FULL, grants={"demo-user": frozenset({"PUBLIC"})})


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


def test_mock_grants_use_only_known_classes():
    for classes in MOCK_SEARCH_GRANTS.values():
        assert classes <= {"AUDIT_DISCLOSABLE", "RESTRICTED", "INTERNAL_ONLY"}


def test_demo_people_have_all_classes_and_admin_is_not_listed(world):
    engine, item_id, docs = world
    for person_id in ("qa-1", "qa-2", "val-1", "val-2", "prd-1", "prd-2", "scribe-1", "lead-1", "head-1"):
        assert _allowed(engine, item_id, ActorContext(person_id, "ASSIGNEE", None)) == frozenset(docs.values())
    with pytest.raises(AclDenied):  # ADMIN은 문서 권한 없음 → 검색 허용 표에 없음
        _allowed(engine, item_id, ActorContext("admin-1", "ADMIN", None))
