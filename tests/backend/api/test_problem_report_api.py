"""담당자 '문제 보고' API (POST /api/v1/action-items/{id}/error-tickets, contracts §4.3 담당자 단계) 테스트."""

import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from support_people import TEST_REVIEWER, test_assignment, test_auditor

from app.api.page_source import get_page_source
from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Document, ErrorTicket
from app.main import API_PREFIX, create_app

ASSIGNEE = {"X-Actor-Id": "val-1", "X-Actor-Role": "ASSIGNEE"}  # 시연 인원, 검색 허용 3종
OTHER_ASSIGNEE = {"X-Actor-Id": "val-2", "X-Actor-Role": "ASSIGNEE"}
REVIEWER = {"X-Actor-Id": TEST_REVIEWER, "X-Actor-Role": "REVIEWER"}


class _Page:
    def __init__(self, ref):
        self.document, self.page, self.text, self.parser_version = ref, 1, "정상 본문", "parser-test-1"


@pytest.fixture
def api(migrated_db, api_people):
    app = create_app()
    app.dependency_overrides[get_page_source] = lambda: (lambda ref: [_Page(ref)])
    return TestClient(app, raise_server_exceptions=False), migrated_db


def _item(engine, status="COLLECTING") -> uuid.UUID:
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(
            audit_session_id=sess.id, audit_request_id=req.id, title="VR", source="LLM", status=status,
            evidence_type_codes=["VALIDATION"], product_code="P-01", lot_code="L-2507", change_number="CHG-2507",
            **{**test_assignment(s), "assignee_id": "val-1"},
        )  # fmt: skip
        s.add(item)
        s.flush()
        return item.id


def _doc(engine, disclosure_class="AUDIT_DISCLOSABLE") -> dict:
    doc_id = uuid.uuid4()
    with Session(engine) as s, s.begin():
        s.add(Document(
            id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"VR-{doc_id.hex[:6]}", version="v1.0",
            sha256=doc_id.hex * 2, title="VR", document_type="Validation", evidence_type_code="VALIDATION",
            approval_status="APPROVED", effective_from=date(2025, 8, 1), product_code="P-01", lot_code="L-2507",
            change_number="CHG-2507", owner_department="VALIDATION", disclosure_class=disclosure_class, raw_metadata={},
        ))  # fmt: skip
    return {"document_id": str(doc_id), "version": "v1.0", "sha256": doc_id.hex * 2}


def _report(client, item, headers=ASSIGNEE, **body):
    return client.post(f"{API_PREFIX}/action-items/{item}/error-tickets", json={"reason": "원자료 확인 필요", **body},
                       headers=headers)  # fmt: skip


def _ticket_count(engine) -> int:
    with Session(engine) as s:
        return s.scalar(select(func.count()).select_from(ErrorTicket))


def test_assignee_reports_problem_as_other_ticket(api):
    client, engine = api
    item, doc = _item(engine), _doc(engine)
    r = _report(client, item, document_id=doc["document_id"])
    assert r.status_code == 201, r.text
    t = r.json()
    assert {k: t[k] for k in ("error_code", "severity", "status", "created_stage", "created_by", "ticket_reason", "document_id")} == {
        "error_code": "OTHER", "severity": "BLOCKING", "status": "FIX_IN_PROGRESS", "created_stage": "ASSIGNEE",
        "created_by": "val-1", "ticket_reason": "원자료 확인 필요", "document_id": doc["document_id"]}  # fmt: skip
    with Session(engine) as s:
        events = list(s.scalars(select(AuditEvent).where(AuditEvent.entity_id == t["id"])))
    # 생성 1건 + 자동 배정 전이 2건(ASSIGNED·FIX_IN_PROGRESS)도 이력으로 남음 (2026-11-13)
    assert sorted(e.event_type for e in events) == ["ERROR_TICKET_CREATED", "ERROR_TICKET_STATUS_CHANGED", "ERROR_TICKET_STATUS_CHANGED"]
    ev = next(e for e in events if e.event_type == "ERROR_TICKET_CREATED")
    assert (ev.payload["created_stage"], ev.payload["ticket_reason"]) == ("ASSIGNEE", "원자료 확인 필요")
    listed = client.get(f"{API_PREFIX}/error-tickets", params={"action_item_id": str(item)}, headers=ASSIGNEE).json()["items"]
    assert [x["id"] for x in listed] == [t["id"]]


def test_report_blocks_submission_until_fixed(api):
    client, engine = api
    item, doc = _item(engine), _doc(engine)
    client.post(f"{API_PREFIX}/action-items/{item}/evidence", json={"document": doc}, headers=ASSIGNEE)
    ticket = _report(client, item).json()
    submit = lambda: client.post(f"{API_PREFIX}/action-items/{item}/evidence/submit", json={}, headers=ASSIGNEE)  # noqa: E731
    assert submit().json()["action_item_status"] == "COLLECTING"  # 고쳤다고 표시하기 전에는 다시 제출해도 막힘
    # 2026-11-13: 만들 때 그 건의 부서로 자동 배정돼 FIX_IN_PROGRESS — 담당자는 '재검증 요청'(수정 완료)만 누름
    with Session(engine) as s:
        assert s.get(ErrorTicket, uuid.UUID(ticket["id"])).status == "FIX_IN_PROGRESS"
    r = client.post(f"{API_PREFIX}/error-tickets/{ticket['id']}/status", headers=ASSIGNEE, json={"to_status": "RECHECK"})
    assert r.status_code == 200, r.text
    assert submit().json()["action_item_status"] == "QA_REVIEW"
    with Session(engine) as s:
        assert s.get(ErrorTicket, uuid.UUID(ticket["id"])).status == "RESOLVED"


@pytest.mark.parametrize("headers", [OTHER_ASSIGNEE, REVIEWER])
def test_only_the_items_assignee(api, headers):
    client, engine = api
    r = _report(client, _item(engine), headers=headers)
    assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "NOT_ITEM_ASSIGNEE"}
    assert _ticket_count(engine) == 0


@pytest.mark.parametrize("status", ["DRAFT", "CONFIRMED", "SUBMITTED", "QA_REVIEW", "AUDIT_READY"])
def test_only_before_submission(api, status):
    client, engine = api
    r = _report(client, _item(engine, status=status))
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
    assert _ticket_count(engine) == 0


def test_assigned_status_is_allowed(api):
    client, engine = api
    assert _report(client, _item(engine, status="ASSIGNED")).status_code == 201


@pytest.mark.parametrize("body", [{"reason": ""}, {"reason": "   "}, {"reason": None}, {"relevance_score": 0.9}])
def test_bad_requests_are_422(api, body):
    client, engine = api
    r = _report(client, _item(engine), **body)
    assert r.status_code == 422, r.text
    assert _ticket_count(engine) == 0


def test_restricted_document_is_allowed_and_unknown_is_403(api):
    """2026-11-12: 사람별 열람 권한표 삭제 — 제한 문서도 문제 보고에 붙일 수 있음. 등록되지 않은 문서는 그대로 403."""
    client, engine = api
    item = _item(engine)
    with Session(engine) as s, s.begin():  # 예전 '제한 사용자'를 담당자로
        s.get(ActionItem, item).assignee_id = "demo-limited"
    limited = {"X-Actor-Id": "demo-limited", "X-Actor-Role": "ASSIGNEE"}
    r = _report(client, item, headers=limited, document_id=str(uuid.uuid4()))
    assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "OUTSIDE_ACL_SCOPE"}
    assert _report(client, item, headers=limited, document_id=_doc(engine, "RESTRICTED")["document_id"]).status_code == 201
    assert _ticket_count(engine) == 1


def test_unknown_item_is_404_and_unregistered_is_403_first(api):
    client, _ = api
    assert _report(client, uuid.uuid4()).status_code == 404
    r = _report(client, uuid.uuid4(), headers={"X-Actor-Id": "stranger", "X-Actor-Role": "ASSIGNEE"})
    assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "NOT_REGISTERED"}
