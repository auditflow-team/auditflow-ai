"""담당자·책임자 자동 배정 DB 테스트 (담당: 유수환). contracts §3.1."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.action_items.assignment import (
    DefaultAssigneeUnavailable,
    assign_action_item,
    confirm_and_assign,
    needs_reassignment,
    needs_reassignment_map,
    resolve_assignment,
)
from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, DefaultAssignee, DepartmentAssignment, Person
from app.governance.audit_trail import ActorContext
from app.governance.state_machine import InvalidTransition, transition_action_item
from scripts.seed_people import seed_people
from support_people import test_assignment, test_auditor  # ASSIGNED부터 담당자·책임자 필수, 감사 요청은 감사관 필수 (신예림, contracts §3.1)

SCRIBE = ActorContext("scribe-1", "SCRIBE", "QA")


@pytest.fixture
def db(migrated_db):
    with Session(migrated_db) as s, s.begin():
        seed_people(s)
    return migrated_db


def _item(engine, codes, status="CONFIRMED", **kw) -> uuid.UUID:
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="t", source="LLM",
                          status=status, evidence_type_codes=list(codes),
                          **{**(test_assignment(s) if status not in ("DRAFT", "CONFIRMED") else {}), **kw})  # fmt: skip
        s.add(item)
        s.flush()
        return item.id


def _assign(engine, item_id):
    with Session(engine) as s, s.begin():
        item = assign_action_item(s, item_id, actor=SCRIBE)
        return item.status, item.assignee_id, item.reviewer_id


@pytest.mark.parametrize(
    ("codes", "dept", "assignee", "reviewer"),
    [
        (["VALIDATION"], "VALIDATION", "val-1", "qa-1"),
        (["VALIDATION", "STABILITY"], "VALIDATION", "val-1", "qa-1"),
        (["DEVIATION"], "QA", "qa-2", "qa-1"),
        (["MBR"], "PRODUCTION", "prd-1", "prd-2"),
        ([], "QA", "qa-2", "qa-1"),  # 코드 없음 → fallback QA
    ],
)
def test_assigns_default_assignee_and_registered_reviewer(db, codes, dept, assignee, reviewer):
    item_id = _item(db, codes)
    assert _assign(db, item_id) == ("ASSIGNED", assignee, reviewer)
    with Session(db) as s:
        [row] = s.scalars(select(DepartmentAssignment).where(DepartmentAssignment.action_item_id == item_id)).all()
        assert row.department_code == dept
        [event] = s.scalars(select(AuditEvent).where(AuditEvent.event_type == "DEPARTMENT_ASSIGNED")).all()
        assert (event.payload["assignee_id"], event.payload["reviewer_id"], event.payload["department_code"]) == (assignee, reviewer, dept)
        assert event.payload["rule_id"] == row.rule_id


def test_mixed_departments_assign_by_first_code_and_record_all(db):
    # 2026-11-13: 부서가 섞여도 됨 — 담당은 첫 번째 증빙 코드(VALIDATION) 기준, 관련 부서는 모두 기록
    item_id = _item(db, ["VALIDATION", "DEVIATION"])
    assert _assign(db, item_id) == ("ASSIGNED", "val-1", "qa-1")
    with Session(db) as s:
        rows = s.scalars(select(DepartmentAssignment).where(DepartmentAssignment.action_item_id == item_id)).all()
        assert sorted(r.department_code for r in rows) == ["QA", "VALIDATION"]
        [event] = s.scalars(select(AuditEvent).where(AuditEvent.event_type == "DEPARTMENT_ASSIGNED")).all()
        assert (event.payload["department_code"], event.payload["departments"]) == ("VALIDATION", ["VALIDATION", "QA"])


@pytest.mark.parametrize(
    ("break_it", "reason"),
    [
        (lambda s: setattr(s.get(Person, "val-1"), "active", False), "ASSIGNEE_UNAVAILABLE"),
        (lambda s: setattr(s.get(Person, "val-1"), "roles", ["SCRIBE"]), "ASSIGNEE_UNAVAILABLE"),
        (lambda s: setattr(s.get(Person, "qa-1"), "active", False), "REVIEWER_UNAVAILABLE"),
        (lambda s: setattr(s.get(DefaultAssignee, "VALIDATION"), "person_id", "qa-2"), "DEPARTMENT_MISMATCH"),
        (lambda s: s.delete(s.get(DefaultAssignee, "VALIDATION")), "NO_DEFAULT_ASSIGNEE"),
    ],
)
def test_unavailable_default_assignee_is_an_error_not_a_silent_substitute(db, break_it, reason):
    with Session(db) as s, s.begin():
        break_it(s)
    item_id = _item(db, ["VALIDATION"])
    with pytest.raises(DefaultAssigneeUnavailable) as exc:
        _assign(db, item_id)
    assert exc.value.reason == reason
    with Session(db) as s:  # 아무것도 쓰지 않음 (트랜잭션 롤백)
        item = s.get(ActionItem, item_id)
        assert (item.status, item.assignee_id, item.reviewer_id) == ("CONFIRMED", None, None)


@pytest.mark.parametrize("status", ["DRAFT", "ASSIGNED", "COLLECTING"])
def test_only_confirmed_items_are_assigned(db, status):
    item_id = _item(db, ["VALIDATION"], status=status)
    with pytest.raises(InvalidTransition):
        _assign(db, item_id)


def test_confirm_and_assign_from_draft(db):
    item_id = _item(db, ["CHANGE_CONTROL"], status="DRAFT", product_code="P-01", lot_code="L-2507", change_number="CHG-2507")
    with Session(db) as s, s.begin():
        item = confirm_and_assign(s, item_id, actor=SCRIBE, expected_row_version=1)
        assert (item.status, item.assignee_id, item.reviewer_id) == ("ASSIGNED", "qa-2", "qa-1")
    with Session(db) as s:
        # 같은 트랜잭션은 시각이 같아서 id 순서로 봄
        types = [e.event_type for e in s.scalars(select(AuditEvent).order_by(AuditEvent.id))]
        # 상태가 바뀔 때마다 ACTION_ITEM_STATUS_CHANGED도 함께 남음 (contracts §6.1 #90, 신예림)
        assert types == ["ACTION_ITEM_STATUS_CHANGED", "ACTION_ITEM_CONFIRMED", "ACTION_ITEM_STATUS_CHANGED", "DEPARTMENT_ASSIGNED"]


def test_registry_change_does_not_touch_already_assigned_items(db):
    item_id = _item(db, ["VALIDATION"])
    _assign(db, item_id)
    with Session(db) as s, s.begin():
        s.get(DefaultAssignee, "VALIDATION").person_id = "val-2"
        s.get(Person, "val-1").reviewer_id = "head-1"
    with Session(db) as s:
        item = s.get(ActionItem, item_id)
        assert (item.assignee_id, item.reviewer_id) == ("val-1", "qa-1")  # 배정 당시 값 그대로


def test_needs_reassignment_is_computed_from_people(db):
    a, b = _item(db, ["VALIDATION"]), _item(db, ["MBR"])
    _assign(db, a)
    _assign(db, b)
    draft = _item(db, ["SOP"], status="DRAFT")
    with Session(db) as s:
        items = [s.get(ActionItem, i) for i in (a, b, draft)]
        assert needs_reassignment_map(s, items) == {a: False, b: False, draft: False}
    with Session(db) as s, s.begin():
        s.get(Person, "qa-1").active = False  # a의 책임자
    with Session(db) as s:
        assert needs_reassignment(s, s.get(ActionItem, a)) is True
        assert needs_reassignment(s, s.get(ActionItem, b)) is False
        assert s.get(ActionItem, a).status == "ASSIGNED"  # 상태값은 바뀌지 않음


def test_resolve_assignment_does_not_write(db):
    with Session(db) as s:
        plan = resolve_assignment(s, ["COA"])
        assert (plan["department_code"], plan["assignee_id"], plan["reviewer_id"]) == ("PRODUCTION", "prd-1", "prd-2")
        assert s.scalar(select(DepartmentAssignment)) is None


def test_state_machine_still_owns_the_transition(db):
    """배정 없이 CONFIRMED→ASSIGNED를 직접 부르는 경로는 상태 머신이 막습니다 (신예림 'ASSIGNED부터 필수', contracts §3.1)."""
    item_id = _item(db, ["VALIDATION"])
    with Session(db) as s, s.begin(), pytest.raises(InvalidTransition, match="담당자"):
        transition_action_item(s, item_id, "ASSIGNED", actor=SCRIBE)
    with Session(db) as s:
        item = s.get(ActionItem, item_id)
        assert (item.status, item.assignee_id) == ("CONFIRMED", None)  # 바뀐 것 없음
