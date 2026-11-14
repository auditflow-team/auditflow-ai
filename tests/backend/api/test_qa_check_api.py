"""담당자 PDF 업로드 + QA 검토 단계 API (2026-11-13 유수환 결정, contracts §3·§4).

흐름: 업로드(담당자) → 제출 → 책임자 승인(AUDIT_READY) → QA 승인(제출 증빙 공개 승인) → 일정 배치.
QA Fail은 최종 Fail이 아니라 담당자 보완: COLLECTING + QA 단계 OTHER 티켓, 공개 승인 무효화.
"""

import uuid
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from support_people import TEST_REVIEWER, test_assignment, test_auditor

from app.api.page_source import get_page_source
from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Document, ErrorTicket, ReleaseApproval
from app.main import API_PREFIX, create_app

ASSIGNEE = {"X-Actor-Id": "val-1", "X-Actor-Role": "ASSIGNEE"}
OTHER_ASSIGNEE = {"X-Actor-Id": "val-2", "X-Actor-Role": "ASSIGNEE"}
REVIEWER = {"X-Actor-Id": TEST_REVIEWER, "X-Actor-Role": "REVIEWER"}
QA = {"X-Actor-Id": "head-1", "X-Actor-Role": "QA"}
SCHEDULER = {"X-Actor-Id": "lead-1", "X-Actor-Role": "SCHEDULER"}
PDF = b"%PDF-1.4\n% test upload\n"


def u(path: str) -> str:
    return f"{API_PREFIX}{path}"


@pytest.fixture
def api(migrated_db, api_people, monkeypatch, tmp_path):
    monkeypatch.setenv("DOCUMENT_STORAGE_PATH", str(tmp_path))
    app = create_app()
    app.dependency_overrides[get_page_source] = lambda: (lambda ref: [])
    return TestClient(app, raise_server_exceptions=False), migrated_db, tmp_path


def _item(engine, codes=("VALIDATION",)) -> tuple[uuid.UUID, uuid.UUID]:
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(
            audit_session_id=sess.id, audit_request_id=req.id, title="VR", source="LLM", status="ASSIGNED",
            evidence_type_codes=list(codes), change_number="CHG-2507", display_no="Z-01",
            **{**test_assignment(s), "assignee_id": "val-1"},
        )  # fmt: skip
        s.add(item)
        s.flush()
        return item.id, req.auditor_id


def _upload(client, item, headers=ASSIGNEE, body=PDF, name="검증 보고서.pdf"):
    return client.post(u(f"/action-items/{item}/evidence/upload"), content=body,
                       headers={**headers, "Content-Type": "application/pdf", "X-File-Name": quote(name)})  # fmt: skip


def _status(engine, item) -> str:
    with Session(engine) as s:
        return s.get(ActionItem, item).status


def _to_audit_ready(client, engine, item):
    assert _upload(client, item).status_code == 201
    r = client.post(u(f"/action-items/{item}/evidence/submit"), json={}, headers=ASSIGNEE)
    assert r.status_code == 200, r.text
    assert _status(engine, item) == "QA_REVIEW"
    r = client.post(u(f"/action-items/{item}/qa-decision"), json={"decision": "APPROVE"}, headers=REVIEWER)
    assert r.status_code == 200, r.text
    assert _status(engine, item) == "AUDIT_READY"


def _place(client, item, auditor):
    body = {"action_item_id": str(item), "auditor_id": str(auditor),
            "starts_at": "2026-11-05T10:00:00+09:00", "ends_at": "2026-11-05T10:20:00+09:00"}  # fmt: skip
    return client.post(u("/schedule-slots"), json=body, headers=SCHEDULER)


def test_upload_saves_pdf_by_hash_and_attaches_it(api):
    client, engine, files = api
    item, _ = _item(engine)
    r = _upload(client, item)
    assert r.status_code == 201, r.text
    assert (r.json()["status"], r.json()["uploaded"]) == ("SELECTED", True)
    import hashlib

    sha = hashlib.sha256(PDF).hexdigest()
    assert (files / "uploads" / f"{sha}.pdf").read_bytes() == PDF
    assert _status(engine, item) == "COLLECTING"
    with Session(engine) as s:
        [up] = s.scalars(select(Document).where(Document.doc_key.like("UPL-%"))).all()
        assert up.approval_status == "IN_REVIEW"  # 사내 발효 여부를 모르는 파일 (2026-11-14)
        [ev] = s.scalars(select(AuditEvent).where(AuditEvent.event_type == "EVIDENCE_UPLOADED")).all()
        assert ev.payload["original_name"] == "검증 보고서.pdf" and ev.payload["size"] == len(PDF)


@pytest.mark.parametrize(("headers", "body", "status"), [
    (OTHER_ASSIGNEE, PDF, 403),  # 그 건의 담당자만
    (ASSIGNEE, b"not a pdf", 409),  # PDF만 (EvidenceError → INVALID_STATE_TRANSITION)
])  # fmt: skip
def test_upload_rejects_other_assignee_and_non_pdf(api, headers, body, status):
    client, engine, _ = api
    item, _ = _item(engine)
    assert _upload(client, item, headers=headers, body=body).status_code == status


def test_qa_approval_is_required_before_scheduling(api):
    client, engine, _ = api
    item, auditor = _item(engine)
    _to_audit_ready(client, engine, item)

    r = _place(client, item, auditor)
    assert (r.status_code, r.json()["error"]["details"]["reason"]) == (409, "QA_NOT_APPROVED")

    assert client.post(u(f"/action-items/{item}/qa-check"), json={"decision": "APPROVE"}, headers=REVIEWER).status_code == 403
    r = client.post(u(f"/action-items/{item}/qa-check"), json={"decision": "APPROVE"}, headers=QA)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["qa_approved"]) == ("AUDIT_READY", True)
    with Session(engine) as s:
        assert [a.status for a in s.scalars(select(ReleaseApproval))] == ["ACTIVE"]  # ZIP 전 공개 승인을 따로 받지 않음
    assert _place(client, item, auditor).status_code == 201
    [out] = client.get(u(f"/action-items?audit_session_id={_session_of(engine, item)}"), headers=QA).json()["items"]
    assert (out["qa_approved"], out["scheduled"]) == (True, True)  # 화면 단계: 감사 대기 중


def _session_of(engine, item):
    with Session(engine) as s:
        return s.get(ActionItem, item).audit_session_id


def test_qa_fail_returns_to_assignee_for_rework_not_final_fail(api):
    client, engine, _ = api
    item, auditor = _item(engine)
    _to_audit_ready(client, engine, item)
    assert client.post(u(f"/action-items/{item}/qa-check"), json={"decision": "APPROVE"}, headers=QA).status_code == 200

    r = client.post(u(f"/action-items/{item}/qa-check"), json={"decision": "REJECT"}, headers=QA)
    assert r.status_code == 409  # 사유 필수
    r = client.post(u(f"/action-items/{item}/qa-check"), json={"decision": "REJECT", "reason": "서명 누락"}, headers=QA)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["qa_approved"]) == ("COLLECTING", False)
    with Session(engine) as s:
        assert [a.status for a in s.scalars(select(ReleaseApproval))] == ["REVOKED"]
        [t] = s.scalars(select(ErrorTicket).where(ErrorTicket.action_item_id == item)).all()
        assert (t.error_code, t.created_stage, t.status, t.ticket_reason) == ("OTHER", "QA", "FIX_IN_PROGRESS", "서명 누락")
        ticket_id = t.id

    # 담당자 보완 → 수정 완료(RECHECK) → 다시 제출 → 책임자 승인 → QA 재판단
    r = client.post(u(f"/error-tickets/{ticket_id}/status"), json={"to_status": "RECHECK", "reason": "보완"}, headers=ASSIGNEE)
    assert r.status_code == 200, r.text
    assert client.post(u(f"/action-items/{item}/evidence/submit"), json={}, headers=ASSIGNEE).status_code == 200
    assert _status(engine, item) == "QA_REVIEW"
    assert client.post(u(f"/action-items/{item}/qa-decision"), json={"decision": "APPROVE"}, headers=REVIEWER).status_code == 200
    assert _status(engine, item) == "AUDIT_READY"
    r = client.post(u(f"/action-items/{item}/qa-check"), json={"decision": "APPROVE"}, headers=QA)
    assert (r.status_code, r.json()["qa_approved"]) == (200, True)
    with Session(engine) as s:
        assert s.get(ErrorTicket, ticket_id).status == "RESOLVED"
    assert _place(client, item, auditor).status_code == 201


def test_qa_check_only_after_reviewer_approval(api):
    client, engine, _ = api
    item, _ = _item(engine)
    r = client.post(u(f"/action-items/{item}/qa-check"), json={"decision": "APPROVE"}, headers=QA)
    assert r.status_code == 409


def test_one_upload_covers_mixed_evidence_types_for_human_review(api):
    """부서 혼합 건(ADR-018): 업로드 PDF 하나로 제출해도 '필수 증빙 누락'으로 막지 않고 책임자 검토로 감."""
    client, engine, _ = api
    item, _ = _item(engine, codes=("VALIDATION", "STABILITY"))
    assert _upload(client, item).status_code == 201
    r = client.post(u(f"/action-items/{item}/evidence/submit"), json={}, headers=ASSIGNEE)
    assert (r.status_code, _status(engine, item)) == (200, "QA_REVIEW"), r.text
