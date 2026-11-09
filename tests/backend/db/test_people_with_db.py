"""인원 등록표·기본 담당자 표·Action Item 담당자 칸 DB 제약 테스트 (contracts §3.1, proposal-people-registry.md)."""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.db.models import ActionItem, AuditRequest, AuditSession, DefaultAssignee, Person
from support_people import test_auditor


def _person(person_id, roles=("ASSIGNEE",), **kw) -> Person:
    return Person(person_id=person_id, name=person_id, department_code="QA", roles=list(roles), **kw)


def _add(engine, *rows):
    with Session(engine) as s, s.begin():
        s.add_all(rows)


def _item(engine, **kw) -> uuid.UUID:
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="t", source="LLM", status="ASSIGNED", **kw)
        s.add(item)
        s.flush()
        return item.id


@pytest.fixture
def people(migrated_db):
    _add(migrated_db, _person("qa-1", ("REVIEWER", "QA")))
    _add(migrated_db, _person("val-1", reviewer_id="qa-1"), _person("admin-1", ("ADMIN",)))
    return migrated_db


def test_registered_person_defaults(people):
    with Session(people) as s:
        p = s.get(Person, "val-1")
        assert (p.active, p.row_version, p.reviewer_id, p.roles) == (True, 1, "qa-1", ["ASSIGNEE"])


@pytest.mark.parametrize("roles", [[], ["ASSIGNEE", "SUPERUSER"], ["DEPARTMENT_OWNER"]])
def test_roles_must_be_known_and_non_empty(people, roles):
    with pytest.raises(IntegrityError, match="ck_people_roles_allowed"):
        _add(people, Person(person_id="x-1", name="x", department_code="QA", roles=roles))


def test_reviewer_cannot_be_self_and_must_exist(people):
    with pytest.raises(IntegrityError, match="ck_people_reviewer_not_self"):
        _add(people, _person("x-1", reviewer_id="x-1"))
    with pytest.raises(IntegrityError, match="fk_people_reviewer_id_people"):
        _add(people, _person("x-2", reviewer_id="nobody"))
    with pytest.raises(IntegrityError, match="fk_people_backup_id_people"):
        _add(people, _person("x-3", backup_id="nobody"))


def test_concurrent_admin_edit_is_rejected_by_row_version(people):
    with Session(people) as a, Session(people) as b:
        pa, pb = a.get(Person, "val-1"), b.get(Person, "val-1")
        pa.name = "먼저 저장"
        a.commit()
        pb.name = "나중 저장"
        with pytest.raises(StaleDataError):
            b.commit()
    with Session(people) as s:
        assert (s.get(Person, "val-1").name, s.get(Person, "val-1").row_version) == ("먼저 저장", 2)


def test_default_assignee_must_be_registered_person(people):
    _add(people, DefaultAssignee(evidence_type_code="VALIDATION", person_id="val-1"))
    with pytest.raises(IntegrityError):  # PK 중복: 증빙 코드마다 1명
        _add(people, DefaultAssignee(evidence_type_code="VALIDATION", person_id="qa-1"))
    with pytest.raises(IntegrityError, match="fk_default_assignees_person_id_people"):
        _add(people, DefaultAssignee(evidence_type_code="SOP", person_id="nobody"))


def test_action_item_assignee_and_reviewer(people):
    item_id = _item(people, assignee_id="val-1", reviewer_id="qa-1")
    with Session(people) as s:
        assert (s.get(ActionItem, item_id).assignee_id, s.get(ActionItem, item_id).reviewer_id) == ("val-1", "qa-1")
    with pytest.raises(IntegrityError, match="ck_action_items_no_self_review"):
        _item(people, assignee_id="val-1", reviewer_id="val-1")
    with pytest.raises(IntegrityError, match="fk_action_items_assignee_id_people"):
        _item(people, assignee_id="nobody", reviewer_id="qa-1")


@pytest.mark.parametrize("kw", [{}, {"assignee_id": "val-1"}, {"reviewer_id": "qa-1"}])
def test_assigned_requires_both_assignee_and_reviewer(people, kw):
    # 'ASSIGNED부터 필수' CHECK (배정 로직 #81 이후 추가, 마이그레이션 4b1e0c7a9d21)
    with pytest.raises(IntegrityError, match="ck_action_items_assignee_required_after_confirm"):
        _item(people, **kw)


def test_registry_change_does_not_touch_assigned_items(people):
    item_id = _item(people, assignee_id="val-1", reviewer_id="qa-1")
    _add(people, _person("qa-9", ("REVIEWER",)))
    with Session(people) as s, s.begin():
        p = s.get(Person, "val-1")
        p.reviewer_id, p.active = "qa-9", False
    with Session(people) as s:
        assert s.get(ActionItem, item_id).reviewer_id == "qa-1"  # 배정 때 저장한 값 그대로
