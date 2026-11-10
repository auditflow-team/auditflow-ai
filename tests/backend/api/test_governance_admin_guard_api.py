"""ADMIN 업무 행동 차단 — 증빙 제외·Error Ticket 상태 변경 (contracts §1).

2026-11-10 최윤지 통합 검증에서 나온 두 API를 막고, 정상 사용자(그 건의 담당자)는 그대로 되는지 함께 확인합니다.
API·함수는 신예림 담당이며, 유수환이 최소 수정했습니다 (governance/evidence.py·state_machine.py 한 줄씩).
"""

import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.page_source import get_page_source
from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Document, ErrorTicket, EvidenceSelection
from app.main import API_PREFIX, create_app
from support_people import test_assignment, test_auditor

OWNER = {"X-Actor-Id": "val-1", "X-Actor-Role": "ASSIGNEE"}  # 그 건의 담당자 (정상 사용자)
ADMIN = {"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"}  # conftest api_people에 등록된 활성 ADMIN
MISSING_BODY: set[str] = set()


class _Page:
    def __init__(self, ref, text):
        self.document, self.page, self.text, self.parser_version = ref, 1, text, "parser-test-1"


def _pages(ref):
    return [_Page(ref, "첨부 목록 현재 상태 누락 1건" if str(ref.document_id) in MISSING_BODY else "정상 본문")]


@pytest.fixture
def client(migrated_db, api_people):
    MISSING_BODY.clear()
    app = create_app()
    app.dependency_overrides[get_page_source] = lambda: _pages
    return TestClient(app, raise_server_exceptions=False)


def _item(engine) -> tuple[uuid.UUID, uuid.UUID]:
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="CHG-2507 Validation 자료")
        s.add(req)
        s.flush()
        item = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="VR", source="LLM", status="ASSIGNED",
                          product_code="P-01", lot_code="L-2507", change_number="CHG-2507", **test_assignment(s))  # fmt: skip
        s.add(item)
        s.flush()
        return sess.id, item.id


def _doc(engine) -> dict:
    doc_id = uuid.uuid4()
    with Session(engine) as s, s.begin():
        s.add(Document(
            id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"VR-{doc_id.hex[:6]}", version="v1.0",
            sha256=doc_id.hex * 2, title="VR", document_type="Validation", approval_status="APPROVED",
            effective_from=date(2025, 8, 1), product_code="P-01", lot_code="L-2507", change_number="CHG-2507",
            owner_department="VALIDATION", disclosure_class="AUDIT_DISCLOSABLE", raw_metadata={},
        ))  # fmt: skip
    return {"document_id": str(doc_id), "version": "v1.0", "sha256": doc_id.hex * 2}


def _url(path: str) -> str:
    return f"{API_PREFIX}{path}"


def _event_count(engine) -> int:
    with Session(engine) as s:
        return s.scalar(select(func.count()).select_from(AuditEvent))


def _business_snapshot(engine):
    """Persisted business rows and Audit Trail must survive rejected requests unchanged."""
    with Session(engine) as session:
        return {
            model.__tablename__: [dict(row) for row in session.execute(
                select(model.__table__).order_by(*model.__table__.primary_key.columns)
            ).mappings()]
            for model in (ActionItem, EvidenceSelection, ErrorTicket, AuditEvent)
        }


def _assert_admin_403(r) -> None:
    assert r.status_code == 403, r.text
    assert (r.json()["error"]["code"], r.json()["error"]["details"]["reason"]) == ("ACCESS_DENIED", "ROLE_NOT_ALLOWED")


def test_admin_cannot_exclude_evidence_but_assignee_can(client, migrated_db):
    _, item = _item(migrated_db)
    ref = _doc(migrated_db)
    assert client.post(_url(f"/action-items/{item}/evidence"), json={"document": ref}, headers=OWNER).status_code == 201
    exclude = _url(f"/action-items/{item}/evidence/{ref['document_id']}/exclude")
    events = _event_count(migrated_db)
    before = _business_snapshot(migrated_db)

    _assert_admin_403(client.post(exclude, json={"reason": "관리자가 뺌"}, headers=ADMIN))
    with Session(migrated_db) as s:
        [sel] = s.scalars(select(EvidenceSelection).where(EvidenceSelection.action_item_id == item)).all()
        assert sel.status == "SELECTED"  # 그대로
    assert _business_snapshot(migrated_db) == before
    assert _event_count(migrated_db) == events  # Audit Trail에 아무것도 안 남음

    ok = client.post(exclude, json={"reason": "잘못 고름"}, headers=OWNER)  # 정상 사용자는 그대로 됨
    assert ok.status_code == 200, ok.text
    with Session(migrated_db) as s:
        assert s.scalars(select(EvidenceSelection.status).where(EvidenceSelection.action_item_id == item)).one() == "EXCLUDED"
    assert _event_count(migrated_db) == events + 1


def test_admin_cannot_change_error_ticket_status_but_assignee_can(client, migrated_db):
    sid, item = _item(migrated_db)
    ref = _doc(migrated_db)
    MISSING_BODY.add(ref["document_id"])
    client.post(_url(f"/action-items/{item}/evidence"), json={"document": ref}, headers=OWNER)
    client.post(_url(f"/action-items/{item}/evidence/submit"), json={}, headers=OWNER)
    [ticket] = client.get(_url("/error-tickets"), params={"audit_session_id": str(sid), "severity": "BLOCKING"}, headers=OWNER).json()["items"]
    status_url = _url(f"/error-tickets/{ticket['id']}/status")
    body = {"to_status": "ASSIGNED", "assigned_department": "VALIDATION", "expected_row_version": ticket["row_version"]}
    events = _event_count(migrated_db)
    before = _business_snapshot(migrated_db)

    _assert_admin_403(client.post(status_url, json=body, headers=ADMIN))
    with Session(migrated_db) as s:
        row = s.get(ErrorTicket, uuid.UUID(ticket["id"]))
        assert (row.status, row.row_version) == (ticket["status"], ticket["row_version"])  # 그대로
    assert _business_snapshot(migrated_db) == before
    assert _event_count(migrated_db) == events

    ok = client.post(status_url, json=body, headers=OWNER)  # 정상 사용자는 그대로 됨
    assert ok.status_code == 200 and ok.json()["status"] == "ASSIGNED", ok.text
    with Session(migrated_db) as s:
        row = s.get(ErrorTicket, uuid.UUID(ticket["id"]))
        assert (row.status, row.row_version, row.assigned_department) == (
            "ASSIGNED", ticket["row_version"] + 1, "VALIDATION"
        )
    assert _event_count(migrated_db) == events + 1


def test_admin_is_rejected_before_existence_check(client, migrated_db):
    """없는 티켓·건이어도 404가 아니라 403 — 역할 검사가 먼저 (존재 여부를 알려 주지 않음)."""
    before = _business_snapshot(migrated_db)
    _assert_admin_403(client.post(_url(f"/error-tickets/{uuid.uuid4()}/status"), json={"to_status": "ASSIGNED"}, headers=ADMIN))
    assert _business_snapshot(migrated_db) == before
    _assert_admin_403(client.post(_url(f"/action-items/{uuid.uuid4()}/evidence/{uuid.uuid4()}/exclude"),
                                  json={"reason": "x"}, headers=ADMIN))  # fmt: skip

    assert _business_snapshot(migrated_db) == before


@pytest.mark.parametrize("operation", ["exclude", "ticket"])
def test_closed_session_rejection_preserves_business_rows_and_audit_trail(client, migrated_db, operation):
    sid, item = _item(migrated_db)
    ref = _doc(migrated_db)
    selected = client.post(_url(f"/action-items/{item}/evidence"), json={"document": ref}, headers=OWNER)
    assert selected.status_code == 201
    ticket = client.post(_url(f"/action-items/{item}/error-tickets"),
                         json={"reason": "Closed-session regression"},
                         headers={"X-Actor-Id": "t-assignee", "X-Actor-Role": "ASSIGNEE"})
    assert ticket.status_code == 201, ticket.text
    closed = client.post(_url(f"/audit-sessions/{sid}/close"),
                         json={"acknowledge_incomplete": True, "reason": "Closed-session regression"},
                         headers={"X-Actor-Id": "head-1", "X-Actor-Role": "QA_HEAD"})
    assert closed.status_code == 200, closed.text
    before = _business_snapshot(migrated_db)
    if operation == "exclude":
        response = client.post(_url(f"/action-items/{item}/evidence/{ref['document_id']}/exclude"),
                               json={"reason": "Must not change"}, headers=OWNER)
    else:
        response = client.post(_url(f"/error-tickets/{ticket.json()['id']}/status"),
                               json={"to_status": "REJECTED", "reason": "Must not change",
                                     "expected_row_version": ticket.json()["row_version"]}, headers=OWNER)
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
    assert response.json()["error"]["details"] == {"reason": "AUDIT_SESSION_CLOSED"}
    assert _business_snapshot(migrated_db) == before
