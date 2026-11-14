"""QA Head 감사 종료 API (POST /api/v1/audit-sessions/{id}/close, contracts §3.5) 테스트."""

import threading
import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from support_people import TEST_REVIEWER, qa_approved, test_assignment, test_auditor

from app.api.page_source import get_page_source
from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Document
from app.governance.audit_session import close_audit_session
from app.governance.audit_trail import ActorContext
from app.governance.session_guard import SessionClosed
from app.governance.state_machine import transition_action_item
from app.main import API_PREFIX, create_app

HEAD = {"X-Actor-Id": "head-1", "X-Actor-Role": "QA_HEAD"}
QA = {"X-Actor-Id": "head-1", "X-Actor-Role": "QA"}
OWNER = {"X-Actor-Id": "val-1", "X-Actor-Role": "ASSIGNEE"}
REVIEWER = {"X-Actor-Id": TEST_REVIEWER, "X-Actor-Role": "REVIEWER"}


class _Page:
    def __init__(self, ref):
        self.document, self.page, self.text, self.parser_version = ref, 1, "정상 본문", "parser-test-1"


@pytest.fixture
def api(migrated_db, api_people):
    app = create_app()
    app.dependency_overrides[get_page_source] = lambda: (lambda ref: [_Page(ref)])
    return TestClient(app, raise_server_exceptions=False), migrated_db


def u(path):
    return f"{API_PREFIX}{path}"


def _session(engine) -> uuid.UUID:
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        return sess.id


def _item(engine, sid, status="ASSIGNED", display_no=None) -> uuid.UUID:
    with Session(engine) as s, s.begin():
        req = AuditRequest(audit_session_id=sid, auditor_id=test_auditor(s, sid), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(
            audit_session_id=sid, audit_request_id=req.id, title="VR", source="LLM", status=status,
            display_no=display_no, evidence_type_codes=["VALIDATION"], product_code="P-01", lot_code="L-2507",
            change_number="CHG-2507", **{**test_assignment(s), "assignee_id": "val-1"},
        )  # fmt: skip
        s.add(item)
        s.flush()
        return item.id


def _doc(engine) -> dict:
    doc_id = uuid.uuid4()
    with Session(engine) as s, s.begin():
        s.add(Document(
            id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"VR-{doc_id.hex[:6]}", version="v1.0",
            sha256=doc_id.hex * 2, title="VR", document_type="Validation", evidence_type_code="VALIDATION",
            approval_status="APPROVED", effective_from=date(2025, 8, 1), product_code="P-01", lot_code="L-2507",
            change_number="CHG-2507", owner_department="VALIDATION", disclosure_class="AUDIT_DISCLOSABLE", raw_metadata={},
        ))  # fmt: skip
    return {"document_id": str(doc_id), "version": "v1.0", "sha256": doc_id.hex * 2}


def _close(client, sid, headers=HEAD, **body):
    return client.post(u(f"/audit-sessions/{sid}/close"), json=body, headers=headers)


def _status(engine, sid):
    with Session(engine) as s:
        return s.get(AuditSession, sid).status


def _closed_event(engine, sid):
    with Session(engine) as s:
        return s.scalars(select(AuditEvent).where(AuditEvent.event_type == "AUDIT_SESSION_CLOSED",
                                                  AuditEvent.audit_session_id == sid)).one()  # fmt: skip


def test_only_qa_head_and_unknown_session(api):
    client, engine = api
    sid = _session(engine)
    r = _close(client, sid, headers=QA)
    assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "ROLE_NOT_ALLOWED"}
    assert _status(engine, sid) == "ACTIVE"
    assert _close(client, uuid.uuid4()).status_code == 404


def test_close_when_everything_is_ready(api):
    client, engine = api
    sid = _session(engine)
    _item(engine, sid, status="AUDIT_READY", display_no="A-01")
    r = _close(client, sid)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["closed_by"]) == ("CLOSED", "head-1") and r.json()["closed_at"]
    ev = _closed_event(engine, sid)
    assert (ev.payload["incomplete"], ev.payload["open_error_ticket_ids"], ev.actor_id) == ([], [], "head-1")
    r = _close(client, sid)
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"  # 이미 종료


def test_incomplete_needs_acknowledge_and_reason(api):
    client, engine = api
    sid = _session(engine)
    _item(engine, sid, status="AUDIT_READY", display_no="A-01")
    pending = _item(engine, sid, status="ASSIGNED", display_no="A-02")
    report = client.post(u(f"/action-items/{pending}/error-tickets"), json={"reason": "원자료 확인"}, headers=OWNER)
    ticket_id = report.json()["id"]

    for body in ({}, {"acknowledge_incomplete": True}, {"acknowledge_incomplete": True, "reason": "  "},
                 {"reason": "일정 종료"}):  # fmt: skip
        r = _close(client, sid, **body)
        assert r.status_code == 409, r.text
        details = r.json()["error"]["details"]
        assert details["reason"] == "INCOMPLETE_ITEMS"
        assert details["incomplete"] == [{"action_item_id": str(pending), "display_no": "A-02", "status": "ASSIGNED"}]
        assert details["open_error_ticket_ids"] == [ticket_id]
        assert _status(engine, sid) == "ACTIVE"

    r = _close(client, sid, acknowledge_incomplete=True, reason="감사 일정 종료, A-02는 사후 제출")
    assert r.status_code == 200, r.text
    ev = _closed_event(engine, sid)
    assert ev.payload["incomplete"] == [{"action_item_id": str(pending), "display_no": "A-02", "status": "ASSIGNED"}]
    assert (ev.payload["open_error_ticket_ids"], ev.payload["reason"]) == ([ticket_id], "감사 일정 종료, A-02는 사후 제출")


def test_after_close_changes_are_409_but_reads_and_revoke_work(api):
    client, engine = api
    sid = _session(engine)
    item = _item(engine, sid)
    doc = _doc(engine)
    assert client.post(u(f"/action-items/{item}/evidence"), json={"document": doc}, headers=OWNER).status_code == 201
    approval = client.post(u("/release-approvals"), json={"audit_session_id": str(sid), "document": doc}, headers=QA)
    assert approval.status_code == 201, approval.text
    ticket = client.post(u(f"/action-items/{item}/error-tickets"), json={"reason": "확인"}, headers=OWNER).json()
    assert _close(client, sid, acknowledge_incomplete=True, reason="종료").status_code == 200

    closed = {"reason": "AUDIT_SESSION_CLOSED"}
    blocked = [
        client.post(u(f"/action-items/{item}/evidence"), json={"document": _doc(engine)}, headers=OWNER),
        client.post(u(f"/action-items/{item}/evidence/{doc['document_id']}/exclude"), json={"reason": "x"}, headers=OWNER),
        client.post(u(f"/action-items/{item}/evidence/submit"), json={}, headers=OWNER),
        client.post(u(f"/action-items/{item}/error-tickets"), json={"reason": "또"}, headers=OWNER),
        client.post(u(f"/error-tickets/{ticket['id']}/status"), json={"to_status": "REJECTED", "reason": "x"}, headers=OWNER),
        client.post(u("/release-approvals"), json={"audit_session_id": str(sid), "document": _doc(engine)}, headers=QA),
    ]
    for r in blocked:
        assert r.status_code == 409, r.text
        assert (r.json()["error"]["code"], r.json()["error"]["details"]) == ("INVALID_STATE_TRANSITION", closed)

    assert client.get(u(f"/action-items/{item}/evidence"), headers=OWNER).status_code == 200
    assert client.get(u("/error-tickets"), params={"action_item_id": str(item)}, headers=OWNER).status_code == 200
    assert client.get(u("/audit-events"), params={"audit_session_id": str(sid)}, headers=OWNER).status_code == 200
    r = client.post(u(f"/release-approvals/{approval.json()['id']}/revoke"), json={"reason": "종료 뒤 문제 발견"}, headers=QA)
    assert r.status_code == 200 and r.json()["status"] == "REVOKED"  # 무효화는 안전을 높이므로 허용


def test_qa_decision_is_blocked_after_close(api):
    client, engine = api
    sid = _session(engine)
    item = _item(engine, sid, status="QA_REVIEW")
    _close(client, sid, acknowledge_incomplete=True, reason="종료")
    r = client.post(u(f"/action-items/{item}/qa-decision"), json={"decision": "APPROVE"}, headers=REVIEWER)
    assert r.status_code == 409 and r.json()["error"]["details"] == {"reason": "AUDIT_SESSION_CLOSED"}


def test_change_racing_with_close_waits_and_is_then_rejected(api):
    # 종료가 세션 행을 잠근 동안 들어온 상태 변경은 기다렸다가, 종료가 확정되면 거부됨 (FOR UPDATE / FOR SHARE)
    _, engine = api
    sid = _session(engine)
    item = _item(engine, sid)
    head = ActorContext("head-1", "QA_HEAD", "QA")
    locked, release, outcome = threading.Event(), threading.Event(), []

    def closer():
        with Session(engine) as s, s.begin():
            close_audit_session(s, sid, actor=head, acknowledge_incomplete=True, reason="종료")
            locked.set()
            release.wait(5)

    def changer():
        try:
            with Session(engine) as s, s.begin():
                transition_action_item(s, item, "COLLECTING", actor=ActorContext("val-1", "ASSIGNEE", "VALIDATION"))
            outcome.append("changed")
        except SessionClosed:
            outcome.append("rejected")

    t1 = threading.Thread(target=closer)
    t1.start()
    locked.wait(5)
    t2 = threading.Thread(target=changer)
    t2.start()
    t2.join(0.5)
    assert t2.is_alive()  # 종료 트랜잭션이 끝날 때까지 기다림
    release.set()
    t1.join(5)
    t2.join(5)
    assert outcome == ["rejected"]
    with Session(engine) as s:
        assert s.get(ActionItem, item).status == "ASSIGNED"


SCRIBE = {"X-Actor-Id": "scribe-1", "X-Actor-Role": "SCRIBE"}
SCHEDULER = {"X-Actor-Id": "lead-1", "X-Actor-Role": "SCHEDULER"}


def _slot_body(item, auditor, hour):
    return {"action_item_id": str(item), "auditor_id": str(auditor),
            "starts_at": f"2026-11-05T{hour:02d}:00:00+09:00", "ends_at": f"2026-11-05T{hour:02d}:20:00+09:00"}


def test_every_change_api_in_contract_list_is_blocked_after_close(api, monkeypatch, tmp_path):
    """contracts §3.5 '종료 후' 표를 API 목록으로 고정: 변경은 모두 409, 조회는 가능.

    변경 API를 새로 만들 때 이 표에 한 줄 추가합니다. 종료 확인(ensure_session_open)을 빠뜨리면 여기서 잡힙니다.
    """
    client, engine = api
    sid = _session(engine)
    draft = _item(engine, sid, status="DRAFT")
    assigned = _item(engine, sid, status="ASSIGNED", display_no="A-01")
    ready = _item(engine, sid, status="AUDIT_READY", display_no="A-02")
    with Session(engine) as s, s.begin():
        qa_approved(s, s.get(ActionItem, ready))  # 일정 배치 전제: QA 승인 (2026-11-13)
    monkeypatch.setenv("DOCUMENT_STORAGE_PATH", str(tmp_path))  # 업로드 API가 저장 위치 확인을 넘어 종료 확인까지 가게
    with Session(engine) as s, s.begin():
        req_id = s.get(ActionItem, assigned).audit_request_id
        auditor = s.get(AuditRequest, req_id).auditor_id
    doc = _doc(engine)
    slot = client.post(u("/schedule-slots"), json=_slot_body(ready, auditor, 10), headers=SCHEDULER)
    assert slot.status_code == 201, slot.text
    assert _close(client, sid, acknowledge_incomplete=True, reason="종료").status_code == 200

    blocked = {
        "감사 요청 등록": client.post(u("/audit-requests"),
                                json={"audit_session_id": str(sid), "auditor_id": str(auditor), "raw_text": "추가 요청"},
                                headers=SCRIBE),  # fmt: skip
        "Action Item 수동 추가": client.post(u("/action-items"),
                                       json={"audit_request_id": str(req_id), "title": "늦은 추가"}, headers=SCRIBE),
        "Action Item 수정": client.patch(u(f"/action-items/{draft}"), json={"title": "종료 뒤 수정"}, headers=SCRIBE),
        "Action Item 확정(상태 변경)": client.post(u(f"/action-items/{draft}/confirm"),
                                            json={"unrestricted_scope_fields": ["product_code", "lot_code", "change_number"]},
                                            headers=SCRIBE),  # fmt: skip
        "담당자 변경(배정)": client.post(u(f"/action-items/{assigned}/reassign"),
                                  json={"new_assignee_id": "val-2", "reason": "x"}, headers=SCRIBE),
        "증빙 선택": client.post(u(f"/action-items/{assigned}/evidence"), json={"document": doc}, headers=OWNER),
        "증빙 제출": client.post(u(f"/action-items/{assigned}/evidence/submit"), json={}, headers=OWNER),
        "문제 보고(티켓)": client.post(u(f"/action-items/{assigned}/error-tickets"), json={"reason": "x"}, headers=OWNER),
        "증빙 PDF 업로드": client.post(u(f"/action-items/{assigned}/evidence/upload"), content=b"%PDF-1.4 x",
                                   headers={**OWNER, "Content-Type": "application/pdf"}),
        "QA 승인/Fail": client.post(u(f"/action-items/{ready}/qa-check"), json={"decision": "APPROVE"}, headers=QA),
        "공개 승인": client.post(u("/release-approvals"), json={"audit_session_id": str(sid), "document": doc}, headers=QA),
        "일정 배치": client.post(u("/schedule-slots"), json=_slot_body(ready, auditor, 11), headers=SCHEDULER),
        "일정 취소": client.post(u(f"/schedule-slots/{slot.json()['id']}/cancel"), json={"cancel_reason": "x"},
                             headers=SCHEDULER),
        "Front Room 결과 기록": client.post(u(f"/action-items/{ready}/front-room-results"), json={"result": "PASS"},
                                       headers=SCRIBE),
    }
    for name, r in blocked.items():
        assert r.status_code == 409, f"{name}: {r.status_code} {r.text}"
        assert r.json()["error"]["code"] == "INVALID_STATE_TRANSITION", name
        # 감사 요청 등록도 공통 함수(ensure_session_open)로 바뀌어 같은 details를 냄 (#140, 2026-11-11)
        assert r.json()["error"]["details"] == {"reason": "AUDIT_SESSION_CLOSED"}, f"{name}: {r.text}"

    with Session(engine) as s:  # 아무것도 바뀌지 않음
        items = s.scalars(select(ActionItem).where(ActionItem.audit_session_id == sid)).all()
        assert sorted(i.status for i in items) == ["ASSIGNED", "AUDIT_READY", "DRAFT"]
        assert s.get(ActionItem, assigned).assignee_id == "val-1"
        assert len(s.scalars(select(AuditRequest).where(AuditRequest.audit_session_id == sid)).all()) == 3

    for path in (f"/action-items?audit_session_id={sid}", f"/schedule-slots?audit_session_id={sid}",
                 f"/front-room-results?audit_session_id={sid}", f"/audit-events?audit_session_id={sid}"):  # fmt: skip
        assert client.get(u(path), headers=HEAD).status_code == 200, path
