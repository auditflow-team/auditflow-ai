"""화면용 조회 함수 DB 통합 테스트."""

import uuid
from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Document
from app.governance.audit_trail import ActorContext
from app.governance.evidence import exclude_evidence, select_evidence, submit_evidence
from app.governance.queries import (
    QueryError,
    evidence_status,
    list_error_tickets,
    qa_review_queue,
    release_status_of,
)
from app.governance.release_gate import DocRef as GateRef
from app.governance.release_gate import approve_release, revoke_release_approval
from app.governance.rule_engine import DocRef
from app.governance.state_machine import NotFound
from support_people import test_assignment, test_auditor

ACTOR = ActorContext("val-1", "DEPARTMENT_OWNER", "VALIDATION")
QA = ActorContext("qa-1", "QA", "QA")  # 공개 승인·무효화는 QA 역할만 (contracts §5-G)
REQUIRED = ("VALIDATION",)  # Action Item 요청 증빙 코드


class _CleanPage:
    """파서가 연결된 운영 상태를 흉내 내는 가짜 페이지 (본문에 누락 표현 없음)."""

    def __init__(self, ref):
        self.document, self.page, self.text, self.parser_version = ref, 1, "정상 본문", "parser-test-1"


def clean_pages(ref):
    return [_CleanPage(ref)]


def _session(engine) -> uuid.UUID:
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        return sess.id


def _item(engine, session_id, title="VR") -> uuid.UUID:
    with Session(engine) as s, s.begin():
        req = AuditRequest(audit_session_id=session_id, auditor_id=test_auditor(s, session_id), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(
            audit_session_id=session_id, audit_request_id=req.id, title=title, source="LLM", status="ASSIGNED",
            product_code="P-01", lot_code="L-2507", change_number="CHG-2507", **test_assignment(s),
        )  # fmt: skip
        s.add(item)
        s.flush()
        return item.id


def _doc(engine, **overrides) -> DocRef:
    doc_id = uuid.uuid4()
    values = dict(
        id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"VR-{doc_id.hex[:6]}", version="v1.0",
        sha256=doc_id.hex * 2, title="VR", document_type="Validation", evidence_type_code="VALIDATION",
        approval_status="APPROVED",
        effective_from=date(2025, 8, 1), product_code="P-01", lot_code="L-2507", change_number="CHG-2507",
        owner_department="VALIDATION", disclosure_class="AUDIT_DISCLOSABLE", raw_metadata={},
    )  # fmt: skip
    values.update(overrides)
    with Session(engine) as s, s.begin():
        s.add(Document(**values))
    return DocRef(doc_id, values["version"], values["sha256"])


def _select_submit(engine, item_id, ref, required=REQUIRED):
    """required: Action Item 요청 증빙 코드. None이면 요청 코드 없음 → Matrix 판단 불가(POTENTIAL_GAP)."""
    with Session(engine) as s, s.begin():
        select_evidence(s, item_id, ref, actor=ACTOR)
        s.get(ActionItem, item_id).evidence_type_codes = list(required) if required is not None else []
    with Session(engine) as s, s.begin():
        return submit_evidence(s, item_id, actor=ACTOR, page_source=clean_pages)


def _event_count(engine) -> int:
    with Session(engine) as s:
        return s.scalar(select(func.count()).select_from(AuditEvent))


# ---------- Error List ----------


def test_error_list_filters_orders_and_pages(migrated_db):
    sid = _session(migrated_db)
    blocked = _item(migrated_db, sid, "막힘")
    warned = _item(migrated_db, sid, "경고")
    _select_submit(migrated_db, warned, _doc(migrated_db), required=None)  # POTENTIAL_GAP (WARNING)
    _select_submit(migrated_db, blocked, _doc(migrated_db, approval_status="DRAFT", lot_code="L-2508"))
    other = _item(migrated_db, _session(migrated_db))
    _select_submit(migrated_db, other, _doc(migrated_db, approval_status="DRAFT"))  # 다른 세션

    before = _event_count(migrated_db)
    with Session(migrated_db) as s:
        page = list_error_tickets(s, audit_session_id=sid)
        assert page.total == 3 and len(page.items) == 3
        assert [t.severity for t in page.items] == ["BLOCKING", "BLOCKING", "WARNING"]  # 막는 오류 먼저
        assert {t.error_code for t in page.items} == {"UNAPPROVED", "SCOPE_MISMATCH", "POTENTIAL_GAP"}

        assert {t.error_code for t in list_error_tickets(s, audit_session_id=sid, severities=["WARNING"]).items} == {
            "POTENTIAL_GAP"
        }
        assert list_error_tickets(s, action_item_id=blocked).total == 2

        first = list_error_tickets(s, audit_session_id=sid, limit=2, offset=0)
        second = list_error_tickets(s, audit_session_id=sid, limit=2, offset=2)
        assert (first.total, len(first.items), len(second.items)) == (3, 2, 1)
        assert {t.id for t in first.items}.isdisjoint({t.id for t in second.items})

        with pytest.raises(QueryError):
            list_error_tickets(s, statuses=["DONE"])
        with pytest.raises(QueryError):
            list_error_tickets(s, limit=0)
    assert _event_count(migrated_db) == before  # 조회는 기록을 남기지 않음


def test_error_list_open_only_hides_closed_tickets(migrated_db):
    from app.governance.state_machine import transition_error_ticket

    sid = _session(migrated_db)
    item = _item(migrated_db, sid)
    [ticket_id] = _select_submit(migrated_db, item, _doc(migrated_db, approval_status="DRAFT")).created_tickets
    with Session(migrated_db) as s, s.begin():
        transition_error_ticket(s, ticket_id, "REJECTED", actor=QA, reason="중복")
    with Session(migrated_db) as s:
        assert list_error_tickets(s, audit_session_id=sid).total == 1
        assert list_error_tickets(s, audit_session_id=sid, open_only=True).total == 0


# ---------- 증빙 패널 ----------


def test_evidence_status_shows_selections_tickets_and_latest_validation(migrated_db):
    sid = _session(migrated_db)
    item = _item(migrated_db, sid)
    bad = _doc(migrated_db, approval_status="DRAFT")
    _select_submit(migrated_db, item, bad)
    with Session(migrated_db) as s, s.begin():
        exclude_evidence(s, item, bad.document_id, actor=ACTOR, reason="초안")
    good = _doc(migrated_db)
    _select_submit(migrated_db, item, good)

    with Session(migrated_db) as s:
        view = evidence_status(s, item)
        with pytest.raises(NotFound):
            evidence_status(s, uuid.uuid4())
    assert view.status == "QA_REVIEW"  # 다시 제출로 UNAPPROVED 티켓이 재검증돼 해결됨 (2026-11-13)
    assert [(sel.document, sel.status) for sel in view.selections] == [(bad, "EXCLUDED"), (good, "SUBMITTED")]
    assert view.selections[0].exclusion_reason == "초안"
    assert [sel.title for sel in view.selections] == ["VR", "VR"]  # 후보 목록이 비어도 화면에 제목을 보일 수 있음
    assert view.open_tickets == ()  # 해결된 티켓은 열린 목록에 없음
    assert view.latest_validation.passed is True  # 두 번째 제출 결과 (최신)
    assert view.latest_validation.context_check_status == "RUN"  # 본문 검사 상태가 조회에 나옴


# ---------- QA Review ----------


def test_qa_queue_shows_submitted_warnings_and_release_status_per_docref(migrated_db):
    sid = _session(migrated_db)
    ready = _item(migrated_db, sid, "QA 대기")
    ref = _doc(migrated_db)
    _select_submit(migrated_db, ready, ref, required=None)  # 경고만 있음 → QA_REVIEW
    collecting = _item(migrated_db, sid, "보완 중")
    _select_submit(migrated_db, collecting, _doc(migrated_db, approval_status="DRAFT"))

    def queue():
        with Session(migrated_db) as s:
            return qa_review_queue(s, sid)

    page = queue()
    assert page.total == 1
    [entry] = page.items
    assert (entry.action_item_id, entry.submitted) == (ready, (ref,))
    assert [w.error_code for w in entry.warnings] == ["POTENTIAL_GAP"]  # QA가 확인할 경고
    assert entry.release_status == {str(ref.document_id): "NONE"}  # AUDIT_READY와 별개로 문서별 공개 승인

    with Session(migrated_db) as s, s.begin():
        approval_id = approve_release(s, audit_session_id=sid, document=GateRef(*ref.__dict__.values()), actor=QA).id
    assert queue().items[0].release_status == {str(ref.document_id): "ACTIVE"}
    assert queue().items[0].active_approval_ids == {str(ref.document_id): str(approval_id)}  # 무효화 요청에 씀
    with Session(migrated_db) as s, s.begin():
        revoke_release_approval(s, approval_id, actor=QA, reason="재검토")
    assert queue().items[0].release_status == {str(ref.document_id): "REVOKED"}
    assert queue().items[0].active_approval_ids == {}
    with Session(migrated_db) as s, s.begin():
        approve_release(s, audit_session_id=sid, document=GateRef(*ref.__dict__.values()), actor=QA)
    assert queue().items[0].release_status == {str(ref.document_id): "ACTIVE"}  # 재승인

    with Session(migrated_db) as s:
        assert qa_review_queue(s, _session(migrated_db)).total == 0  # 다른 세션


def test_qa_queue_include_ready_adds_audit_ready_items_for_release_screen(migrated_db):
    sid = _session(migrated_db)
    item = _item(migrated_db, sid, "감사 대기")
    ref = _doc(migrated_db)
    _select_submit(migrated_db, item, ref, required=None)  # QA_REVIEW
    with Session(migrated_db) as s, s.begin():  # 책임자 승인 뒤 상태 (상태 전이 자체는 state_machine 테스트가 확인)
        s.get(ActionItem, item).status = "AUDIT_READY"

    with Session(migrated_db) as s:
        assert qa_review_queue(s, sid).total == 0  # 기본값은 지금처럼 검토 대기만
        page = qa_review_queue(s, sid, include_ready=True)
    assert [(e.action_item_id, e.submitted) for e in page.items] == [(item, (ref,))]
    assert page.items[0].release_status == {str(ref.document_id): "NONE"}  # 공개 승인 화면에 쓸 문서별 상태


@pytest.mark.parametrize(
    ("rows", "expected"),
    [([], "NONE"), (["REVOKED"], "REVOKED"), (["ACTIVE", "REVOKED"], "ACTIVE"), (["REVOKED", "ACTIVE"], "ACTIVE")],
)
def test_release_status_does_not_depend_on_row_order(rows, expected):
    assert release_status_of(rows) == expected


def test_qa_queue_warnings_exclude_blocking_ticket_added_during_qa(migrated_db):
    from app.governance.state_machine import create_error_ticket

    sid = _session(migrated_db)
    item = _item(migrated_db, sid)
    _select_submit(migrated_db, item, _doc(migrated_db), required=None)  # QA_REVIEW + WARNING 1건
    with Session(migrated_db) as s, s.begin():  # QA 단계에서 사람이 직접 막는 오류를 등록
        create_error_ticket(
            s, action_item_id=item, error_code="RESTRICTED", severity="BLOCKING", rule_id="MANUAL",
            rule_set_version="manual", message="QA 확인 중 공개 제한 발견", actor=QA,
        )  # fmt: skip
    with Session(migrated_db) as s:
        [entry] = qa_review_queue(s, sid).items
    assert [w.severity for w in entry.warnings] == ["WARNING"]
