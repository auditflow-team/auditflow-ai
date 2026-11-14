"""사람이 만드는 OTHER 티켓 (contracts §4.3, #90) DB 테스트.

- 책임자 반려와 같은 트랜잭션에서 1건 생성, 재검증으로 자동 해결되지 않음
- RECHECK면 만든 단계(책임자 검토)보다 앞 단계(QA_REVIEW 진입)는 막지 않음
- 만든 단계에서 승인 → RESOLVED, 다시 반려 → FIX_IN_PROGRESS
"""

import uuid
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from support_people import TEST_REVIEWER, test_assignment, test_auditor

from app.db.models import ActionItem, AuditRequest, AuditSession, Document, ErrorTicket
from app.governance.audit_trail import ActorContext, list_events
from app.governance.evidence import select_evidence, submit_evidence
from app.governance.rule_engine import DocRef
from app.governance.state_machine import (
    InvalidTransition,
    create_error_ticket,
    create_other_ticket,
    decide_review,
    transition_error_ticket,
)

ASSIGNEE = ActorContext("val-1", "ASSIGNEE", "VALIDATION")
REVIEWER = ActorContext(TEST_REVIEWER, "REVIEWER", "QA")


class _Page:
    def __init__(self, ref):
        self.document, self.page, self.text, self.parser_version = ref, 1, "정상 본문", "parser-test-1"


def _pages(ref):
    return [_Page(ref)]


@pytest.fixture
def item(migrated_db):
    """깨끗한 증빙 1건을 골라 둔 COLLECTING Action Item."""
    with Session(migrated_db) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        it = ActionItem(
            audit_session_id=sess.id, audit_request_id=req.id, title="VR", source="LLM", status="ASSIGNED",
            evidence_type_codes=["VALIDATION"], product_code="P-01", lot_code="L-2507", change_number="CHG-2507",
            **test_assignment(s),
        )  # fmt: skip
        s.add(it)
        doc_id = uuid.uuid4()
        s.add(Document(
            id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"VR-{doc_id.hex[:6]}", version="v1.0",
            sha256=doc_id.hex * 2, title="VR", document_type="Validation", evidence_type_code="VALIDATION",
            approval_status="APPROVED", effective_from=date(2025, 8, 1), product_code="P-01", lot_code="L-2507",
            change_number="CHG-2507", owner_department="VALIDATION", disclosure_class="AUDIT_DISCLOSABLE", raw_metadata={},
        ))  # fmt: skip
        s.flush()
        select_evidence(s, it.id, DocRef(doc_id, "v1.0", doc_id.hex * 2), actor=ASSIGNEE)
        return migrated_db, it.id


def _submit(engine, item_id):
    with Session(engine) as s, s.begin():
        return submit_evidence(s, item_id, actor=ASSIGNEE, page_source=_pages).action_item_status


def _decide(engine, item_id, approve, reason=None):
    with Session(engine) as s, s.begin():
        return decide_review(s, item_id, approve=approve, actor=REVIEWER, reason=reason).status


def _others(engine, item_id) -> list[ErrorTicket]:
    with Session(engine) as s:
        return list(s.scalars(select(ErrorTicket).where(ErrorTicket.action_item_id == item_id,
                                                        ErrorTicket.error_code == "OTHER").order_by(ErrorTicket.created_at)))  # fmt: skip


def _move(engine, ticket_id, *statuses):
    for to in statuses:
        with Session(engine) as s, s.begin():
            transition_error_ticket(s, ticket_id, to, actor=ASSIGNEE, assigned_department="VALIDATION")


FIXED = ("RECHECK",)  # 담당자가 고쳐 다시 확인 요청 (2026-11-13: 만들 때 그 건의 부서로 자동 배정돼 FIX_IN_PROGRESS)


def _status(engine, item_id):
    with Session(engine) as s:
        return s.get(ActionItem, item_id).status


def test_reject_creates_other_ticket_in_same_transaction(item):
    engine, item_id = item
    assert _submit(engine, item_id) == "QA_REVIEW"
    assert _decide(engine, item_id, False, "시험 조건 설명이 요청과 다름") == "COLLECTING"
    [t] = _others(engine, item_id)
    assert (t.severity, t.status, t.created_stage, t.created_by, t.ticket_reason) == (
        "BLOCKING", "FIX_IN_PROGRESS", "REVIEWER", TEST_REVIEWER, "시험 조건 설명이 요청과 다름")
    with Session(engine) as s:
        [ev] = list_events(s, entity_type="error_ticket", entity_id=t.id, event_types=["ERROR_TICKET_CREATED"])
    assert {k: ev.payload[k] for k in ("error_code", "created_stage", "created_by", "ticket_reason")} == {
        "error_code": "OTHER", "created_stage": "REVIEWER", "created_by": TEST_REVIEWER, "ticket_reason": "시험 조건 설명이 요청과 다름"}
    assert "reason" not in ev.payload  # 생성 사유는 ticket_reason 하나로만 (2026-11-09 최윤지 합의)


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_reject_without_reason_changes_nothing(item, reason):
    engine, item_id = item
    _submit(engine, item_id)
    with pytest.raises(InvalidTransition, match="사유"):
        _decide(engine, item_id, False, reason)
    assert _status(engine, item_id) == "QA_REVIEW" and _others(engine, item_id) == []


def test_full_loop_open_blocks_recheck_passes_then_approval_resolves(item):
    engine, item_id = item
    _submit(engine, item_id)
    _decide(engine, item_id, False, "보완 필요")
    [t] = _others(engine, item_id)
    assert _submit(engine, item_id) == "COLLECTING"  # 아직 고치지 않음 → 재검증이 깨끗해도 막음
    assert _others(engine, item_id)[0].status == "FIX_IN_PROGRESS"  # 재검증으로 자동 해결되지 않음
    _move(engine, t.id, *FIXED)
    assert _submit(engine, item_id) == "QA_REVIEW"  # RECHECK면 만든 단계보다 앞(QA_REVIEW 진입)은 막지 않음
    assert _others(engine, item_id)[0].status == "RECHECK"  # 제출로 닫히지 않고 책임자 결정을 기다림
    assert _decide(engine, item_id, True) == "AUDIT_READY"
    assert _others(engine, item_id)[0].status == "RESOLVED"
    with Session(engine) as s:
        evs = list_events(s, entity_type="error_ticket", entity_id=t.id, event_types=["ERROR_TICKET_STATUS_CHANGED"])
    last = evs[-1].payload
    assert (last["after"], last["created_stage"], last["created_by"], last["ticket_reason"]) == (
        "RESOLVED", "REVIEWER", TEST_REVIEWER, "보완 필요")


def test_reject_again_sends_recheck_back_and_adds_new_ticket(item):
    engine, item_id = item
    _submit(engine, item_id)
    _decide(engine, item_id, False, "1차 반려")
    _move(engine, _others(engine, item_id)[0].id, *FIXED)
    _submit(engine, item_id)
    _decide(engine, item_id, False, "2차 반려")
    first, second = _others(engine, item_id)
    assert (first.status, first.ticket_reason) == ("FIX_IN_PROGRESS", "1차 반려")
    assert (second.status, second.ticket_reason) == ("FIX_IN_PROGRESS", "2차 반려")


def test_unfixed_other_ticket_blocks_approval(item):
    engine, item_id = item
    _submit(engine, item_id)
    _decide(engine, item_id, False, "보완 필요")
    t = _others(engine, item_id)[0]
    _move(engine, t.id, *FIXED)
    _submit(engine, item_id)
    _move(engine, t.id, "FIX_IN_PROGRESS")  # QA_REVIEW 중에 담당자가 다시 고치는 중으로 되돌림
    with pytest.raises(InvalidTransition, match="BLOCKING"):
        _decide(engine, item_id, True)
    assert _status(engine, item_id) == "QA_REVIEW"


def test_assignee_stage_ticket_closes_on_assignee_submit(item):
    engine, item_id = item
    with Session(engine) as s, s.begin():
        ticket_id = create_other_ticket(s, action_item_id=item_id, stage="ASSIGNEE", reason="원자료 확인 필요",
                                        actor=ASSIGNEE).id  # fmt: skip
    assert _submit(engine, item_id) == "COLLECTING"  # 고치기 전에는 막음
    _move(engine, ticket_id, *FIXED)
    assert _submit(engine, item_id) == "QA_REVIEW"
    assert _others(engine, item_id)[0].status == "RESOLVED"  # 만든 단계(담당자)의 제출로 닫힘


def test_rule_engine_path_cannot_create_other(item):
    engine, item_id = item
    with Session(engine) as s, pytest.raises(ValueError, match="OTHER"):
        create_error_ticket(s, action_item_id=item_id, error_code="OTHER", severity="BLOCKING", rule_id="X",
                            rule_set_version="v", message="m", actor=ASSIGNEE)  # fmt: skip


def _raw_ticket(engine, item_id, **kw):
    values = dict(action_item_id=item_id, error_code="OTHER", severity="BLOCKING", rule_id="HUMAN",
                  rule_set_version="HUMAN", message="m", status="OPEN", created_stage="REVIEWER",
                  created_by="qa-1", ticket_reason="사유")  # fmt: skip
    values.update(kw)
    with Session(engine) as s, s.begin():
        s.add(ErrorTicket(**values))


@pytest.mark.parametrize(("overrides", "constraint"), [
    ({"created_by": None}, "ck_error_tickets_other_needs_origin"),
    ({"ticket_reason": "  "}, "ck_error_tickets_other_needs_origin"),
    ({"severity": "WARNING"}, "ck_error_tickets_other_needs_origin"),
    ({"created_stage": None}, "ck_error_tickets_created_stage_only_for_other"),
    ({"error_code": "UNAPPROVED"}, "ck_error_tickets_created_stage_only_for_other"),
    ({"created_stage": "HEAD"}, "ck_error_tickets_created_stage_allowed"),  # QA는 2026-11-13부터 허용
])  # fmt: skip
def test_db_rules_for_other(item, overrides, constraint):
    engine, item_id = item
    with pytest.raises(IntegrityError, match=constraint):
        _raw_ticket(engine, item_id, **overrides)


def test_db_accepts_valid_other_and_plain_rule_ticket(item):
    engine, item_id = item
    _raw_ticket(engine, item_id)
    _raw_ticket(engine, item_id, error_code="UNAPPROVED", created_stage=None, created_by=None, ticket_reason=None)
