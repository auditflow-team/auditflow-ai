"""상태 머신 DB 통합 테스트."""

import uuid

import pytest
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditRequest, AuditSession, ErrorTicket
from app.governance.audit_trail import ActorContext, list_events
from app.governance.state_machine import (
    InvalidTransition,
    NotFound,
    StaleVersion,
    create_error_ticket,
    transition_action_item,
    transition_error_ticket,
)
from support_people import test_assignment, test_auditor

USER = ActorContext("dept-user", "DEPARTMENT", "QA")
QA = ActorContext("qa-1", "QA_REVIEWER", "QA")


def _item(engine, status="DRAFT", **scope) -> uuid.UUID:
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(
            audit_session_id=sess.id, audit_request_id=req.id, title="i", source="LLM", status=status,
            **{"product_code": "P-01", "lot_code": "L-2507", "change_number": "CHG-2507", **test_assignment(s), **scope},
        )  # fmt: skip
        s.add(item)
        s.flush()
        return item.id


def _move(engine, item_id, to, actor=USER, **kw):
    with Session(engine) as s, s.begin():
        return transition_action_item(s, item_id, to, actor=actor, **kw).status


def _ticket(engine, item_id, severity="BLOCKING") -> uuid.UUID:
    with Session(engine) as s, s.begin():
        t = create_error_ticket(
            s, action_item_id=item_id, error_code="SCOPE_MISMATCH", severity=severity, rule_id="SCP-02",
            rule_set_version="test", message="Lot 불일치", actor=USER,
        )  # fmt: skip
        return t.id


def _tmove(engine, ticket_id, to, **kw):
    with Session(engine) as s, s.begin():
        return transition_error_ticket(s, ticket_id, to, actor=USER, **kw).status


STATUS = "ACTION_ITEM_STATUS_CHANGED"


def _events(engine, entity_type, entity_id):
    """업무 이벤트 (모든 전이마다 남는 ACTION_ITEM_STATUS_CHANGED는 _status_events로 따로 확인)."""
    with Session(engine) as s:
        return [(e.event_type, e.payload.get("after"))
                for e in list_events(s, entity_type=entity_type, entity_id=entity_id) if e.event_type != STATUS]  # fmt: skip


def _status_events(engine, entity_id):
    with Session(engine) as s:
        return [(e.payload["before"], e.payload["after"], e.payload["reason"], e.actor_id)
                for e in list_events(s, entity_type="action_item", entity_id=entity_id, event_types=[STATUS])]  # fmt: skip


# ---------- Action Item ----------


def test_happy_path_to_audit_ready_records_events(migrated_db):
    item_id = _item(migrated_db)
    for to in ("CONFIRMED", "ASSIGNED", "COLLECTING", "SUBMITTED", "QA_REVIEW"):
        assert _move(migrated_db, item_id, to) == to
    assert _move(migrated_db, item_id, "AUDIT_READY", actor=QA) == "AUDIT_READY"
    assert _events(migrated_db, "action_item", item_id) == [
        ("ACTION_ITEM_CONFIRMED", "CONFIRMED"),
        ("EVIDENCE_SUBMITTED", "SUBMITTED"),
        ("QA_REVIEW_DECIDED", "AUDIT_READY"),
    ]


def test_every_transition_records_one_status_event_and_updates_status_changed_at(migrated_db):
    # contracts §3.1·§6.1 (#90): 모든 상태 변경마다 ACTION_ITEM_STATUS_CHANGED 1건 + status_changed_at 갱신
    item_id = _item(migrated_db)
    with Session(migrated_db) as s:
        created = s.get(ActionItem, item_id).status_changed_at
    path = ["CONFIRMED", "ASSIGNED", "COLLECTING", "SUBMITTED", "QA_REVIEW", "AUDIT_READY", "COLLECTING"]
    stamps, prev = [], "DRAFT"
    for to in path:
        reason = "다시 열기" if (prev, to) == ("AUDIT_READY", "COLLECTING") else None
        _move(migrated_db, item_id, to, actor=QA if to == "AUDIT_READY" else USER, reason=reason)
        with Session(migrated_db) as s:
            stamps.append(s.get(ActionItem, item_id).status_changed_at)
        prev = to
    befores = ["DRAFT"] + path[:-1]
    assert [(b, a) for b, a, _, _ in _status_events(migrated_db, item_id)] == list(zip(befores, path))
    assert _status_events(migrated_db, item_id)[-1][2] == "다시 열기"  # 다시 열기(AUDIT_READY→COLLECTING)도 기록
    assert created <= stamps[0] and all(a <= b for a, b in zip(stamps, stamps[1:]))
    assert len(set(stamps)) == len(stamps)  # 전이마다 새 시각 (트랜잭션마다 now())


def test_invalid_transition_changes_nothing(migrated_db):
    item_id = _item(migrated_db)
    with Session(migrated_db) as s:
        before = s.get(ActionItem, item_id).status_changed_at
    with pytest.raises(InvalidTransition):
        _move(migrated_db, item_id, "AUDIT_READY")
    with Session(migrated_db) as s:
        assert s.get(ActionItem, item_id).status == "DRAFT"
        assert s.get(ActionItem, item_id).status_changed_at == before
    assert _events(migrated_db, "action_item", item_id) == []
    assert _status_events(migrated_db, item_id) == []


def test_open_blocking_ticket_blocks_qa_review(migrated_db):
    item_id = _item(migrated_db, status="SUBMITTED")
    ticket_id = _ticket(migrated_db, item_id)
    with pytest.raises(InvalidTransition, match="SCOPE_MISMATCH"):
        _move(migrated_db, item_id, "QA_REVIEW")
    # 티켓을 해결하면 넘어갈 수 있음
    _tmove(migrated_db, ticket_id, "ASSIGNED", assigned_department="Validation")
    for to in ("FIX_IN_PROGRESS", "RECHECK", "RESOLVED"):
        _tmove(migrated_db, ticket_id, to)
    assert _move(migrated_db, item_id, "QA_REVIEW") == "QA_REVIEW"


def test_warning_ticket_does_not_block(migrated_db):
    item_id = _item(migrated_db, status="SUBMITTED")
    _ticket(migrated_db, item_id, severity="WARNING")
    assert _move(migrated_db, item_id, "QA_REVIEW") == "QA_REVIEW"


def test_qa_rejection_needs_reason(migrated_db):
    item_id = _item(migrated_db, status="QA_REVIEW")
    with pytest.raises(InvalidTransition, match="사유"):
        _move(migrated_db, item_id, "COLLECTING", actor=QA)
    assert _move(migrated_db, item_id, "COLLECTING", actor=QA, reason="Lot 범위 재확인") == "COLLECTING"
    [(event, after)] = _events(migrated_db, "action_item", item_id)
    assert (event, after) == ("QA_REVIEW_DECIDED", "COLLECTING")


def test_stale_version_is_rejected(migrated_db):
    item_id = _item(migrated_db)
    with Session(migrated_db) as s:
        seen_version = s.get(ActionItem, item_id).row_version
    _move(migrated_db, item_id, "CONFIRMED")  # 다른 사람이 먼저 바꿈
    with pytest.raises(StaleVersion):
        _move(migrated_db, item_id, "ASSIGNED", expected_row_version=seen_version)


def test_unknown_item(migrated_db):
    with pytest.raises(NotFound):
        _move(migrated_db, uuid.uuid4(), "CONFIRMED")


# ---------- Error Ticket ----------


def test_ticket_lifecycle_and_events(migrated_db):
    item_id = _item(migrated_db, status="SUBMITTED")
    ticket_id = _ticket(migrated_db, item_id)
    with pytest.raises(InvalidTransition, match="담당 부서"):
        _tmove(migrated_db, ticket_id, "ASSIGNED")
    _tmove(migrated_db, ticket_id, "ASSIGNED", assigned_department="Validation")
    _tmove(migrated_db, ticket_id, "FIX_IN_PROGRESS")
    _tmove(migrated_db, ticket_id, "RECHECK")
    _tmove(migrated_db, ticket_id, "FIX_IN_PROGRESS")  # 재검증 실패 → 다시 수정
    _tmove(migrated_db, ticket_id, "RECHECK")
    _tmove(migrated_db, ticket_id, "RESOLVED")
    with pytest.raises(InvalidTransition):
        _tmove(migrated_db, ticket_id, "OPEN")  # 종결된 티켓은 다시 열 수 없음
    events = _events(migrated_db, "error_ticket", ticket_id)
    assert events[0] == ("ERROR_TICKET_CREATED", None)
    assert [after for _, after in events[1:]] == [
        "ASSIGNED", "FIX_IN_PROGRESS", "RECHECK", "FIX_IN_PROGRESS", "RECHECK", "RESOLVED",
    ]  # fmt: skip


def test_reject_needs_reason(migrated_db):
    item_id = _item(migrated_db, status="SUBMITTED")
    ticket_id = _ticket(migrated_db, item_id)
    with pytest.raises(InvalidTransition, match="사유"):
        _tmove(migrated_db, ticket_id, "REJECTED")
    assert _tmove(migrated_db, ticket_id, "REJECTED", reason="오탐: 공통 절차 문서") == "REJECTED"
    with Session(migrated_db) as s:
        assert s.get(ErrorTicket, ticket_id).status == "REJECTED"


# ---------- 확정할 때 범위 칸 검사 (contracts §3.1) ----------


def test_confirm_requires_explicit_unrestricted_for_empty_scope(migrated_db):
    item_id = _item(migrated_db, lot_code=None)
    with pytest.raises(InvalidTransition, match="lot_code"):
        _move(migrated_db, item_id, "CONFIRMED")
    assert _move(migrated_db, item_id, "CONFIRMED", unrestricted_scope_fields=["lot_code"]) == "CONFIRMED"
    with Session(migrated_db) as s:
        [event] = list_events(s, entity_type="action_item", entity_id=item_id, event_types=["ACTION_ITEM_CONFIRMED"])
    assert event.payload["unrestricted_scope_fields"] == ["lot_code"]  # '제한 없음 확정' 기록
    assert event.payload["scope"] == {"product_code": "P-01", "lot_code": None, "change_number": "CHG-2507"}


def test_unrestricted_cannot_hide_a_value_or_unknown_field(migrated_db):
    item_id = _item(migrated_db)
    with pytest.raises(InvalidTransition, match="값이 있는 칸"):
        _move(migrated_db, item_id, "CONFIRMED", unrestricted_scope_fields=["lot_code"])
    with pytest.raises(InvalidTransition, match="범위 칸이 아닙니다"):
        _move(migrated_db, item_id, "CONFIRMED", unrestricted_scope_fields=["department"])
    _move(migrated_db, item_id, "CONFIRMED")
    with pytest.raises(InvalidTransition, match="DRAFT"):
        _move(migrated_db, item_id, "ASSIGNED", unrestricted_scope_fields=["lot_code"])


@pytest.mark.parametrize("missing", [{"assignee_id": None, "reviewer_id": None}, {"reviewer_id": None}, {"assignee_id": None}])
def test_assigned_requires_assignee_and_reviewer_before_db_check(migrated_db, missing):
    # 서버가 DB CHECK보다 먼저 알기 쉬운 오류로 막음 (contracts §3.1)
    item = _item(migrated_db, "CONFIRMED", **missing)
    with Session(migrated_db) as s, s.begin(), pytest.raises(InvalidTransition, match="담당자"):
        transition_action_item(s, item, "ASSIGNED", actor=USER)
