"""증빙·검증·Error Ticket·QA·공개 승인 API 테스트 (HTTP 흐름)."""

import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.page_source import get_page_source
from app.db.models import ActionItem, AuditRequest, AuditSession, Document
from app.main import API_PREFIX, create_app
from support_people import test_assignment, test_auditor

OWNER = {"X-Actor-Id": "val-1", "X-Actor-Role": "ASSIGNEE"}
QA = {"X-Actor-Id": "head-1", "X-Actor-Role": "QA"}  # QA 최종 검토자 (2026-11-06 합의)
REVIEWER = {"X-Actor-Id": "t-reviewer", "X-Actor-Role": "REVIEWER"}  # 테스트 Action Item의 책임자 (support_people)
MISSING_BODY_DOCS: set[str] = set()  # 이 문서 ID의 본문에는 누락 표현이 있다고 가정


class _Page:
    def __init__(self, ref, text):
        self.document, self.page, self.text, self.parser_version = ref, 1, text, "parser-test-1"


def fake_pages(ref):
    text = "첨부 목록 현재 상태 누락 1건" if str(ref.document_id) in MISSING_BODY_DOCS else "정상 본문"
    return [_Page(ref, text)]


@pytest.fixture
def api(migrated_db, api_people):
    MISSING_BODY_DOCS.clear()
    app = create_app()
    app.dependency_overrides[get_page_source] = lambda: fake_pages
    return TestClient(app, raise_server_exceptions=False), app


def _setup(engine) -> tuple[uuid.UUID, uuid.UUID]:
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="CHG-2507 Validation 자료")
        s.add(req)
        s.flush()
        item = ActionItem(
            audit_session_id=sess.id, audit_request_id=req.id, title="VR", source="LLM", status="ASSIGNED",
            product_code="P-01", lot_code="L-2507", change_number="CHG-2507", **test_assignment(s),
        )  # fmt: skip
        s.add(item)
        s.flush()
        return sess.id, item.id


def _doc(engine) -> dict:
    doc_id = uuid.uuid4()
    with Session(engine) as s, s.begin():
        s.add(
            Document(
                id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"VR-{doc_id.hex[:6]}", version="v1.0",
                sha256=doc_id.hex * 2, title="VR", document_type="Validation", approval_status="APPROVED",
                effective_from=date(2025, 8, 1), product_code="P-01", lot_code="L-2507", change_number="CHG-2507",
                owner_department="VALIDATION", disclosure_class="AUDIT_DISCLOSABLE", raw_metadata={},
            )  # fmt: skip
        )
    return {"document_id": str(doc_id), "version": "v1.0", "sha256": doc_id.hex * 2}


def url(path: str) -> str:
    return f"{API_PREFIX}{path}"


def test_happy_path_select_submit_qa_and_release(api, migrated_db):
    client, _ = api
    sid, item = _setup(migrated_db)
    ref = _doc(migrated_db)

    r = client.post(url(f"/action-items/{item}/evidence"), json={"document": ref}, headers=OWNER)
    assert r.status_code == 201 and r.json()["status"] == "SELECTED"
    assert r.json()["title"] == "VR"  # 표시용 문서 제목

    r = client.post(url(f"/action-items/{item}/evidence/submit"), json={}, headers=OWNER)
    assert r.status_code == 200
    body = r.json()
    assert body["validation"]["passed"] is True
    assert body["action_item_status"] == "QA_REVIEW"
    # Matrix가 없어 POTENTIAL_GAP 경고만 있음 (본문 검사는 연결됨 → CTX-NA 없음)
    assert {f["rule_id"] for f in body["validation"]["findings"]} == {"REQ-02"}

    queue = client.get(url(f"/audit-sessions/{sid}/qa-review"), headers=OWNER).json()
    assert queue["total"] == 1 and queue["items"][0]["release_status"] == {ref["document_id"]: "NONE"}

    r = client.post(url(f"/action-items/{item}/qa-decision"), json={"decision": "APPROVE"}, headers=REVIEWER)
    assert r.json()["status"] == "AUDIT_READY"

    r = client.post(url("/release-approvals"), json={"audit_session_id": str(sid), "document": ref}, headers=QA)
    assert r.status_code == 201 and r.json()["status"] == "ACTIVE" and r.json()["approved_by"] == "head-1"
    approval_id = r.json()["id"]
    r = client.post(url(f"/release-approvals/{approval_id}/revoke"), json={"reason": "재검토"}, headers=QA)
    assert r.json()["status"] == "REVOKED" and r.json()["revoked_by"] == "head-1"


def test_body_stated_omission_blocks_and_ticket_flow_works(api, migrated_db):
    client, _ = api
    sid, item = _setup(migrated_db)
    ref = _doc(migrated_db)
    MISSING_BODY_DOCS.add(ref["document_id"])
    client.post(url(f"/action-items/{item}/evidence"), json={"document": ref}, headers=OWNER)

    body = client.post(url(f"/action-items/{item}/evidence/submit"), json={}, headers=OWNER).json()
    assert body["validation"]["passed"] is False  # 검증 실패도 200 응답 안의 결과 (contracts §2)
    assert body["action_item_status"] == "COLLECTING"
    assert "DOC_MISSING" in {f["error_code"] for f in body["validation"]["findings"]}

    tickets = client.get(url("/error-tickets"), params={"audit_session_id": str(sid), "severity": "BLOCKING"}, headers=OWNER).json()
    [ticket] = tickets["items"]
    assert (ticket["error_code"], ticket["rule_id"]) == ("DOC_MISSING", "CTX-01")

    r = client.post(
        url(f"/error-tickets/{ticket['id']}/status"),
        json={"to_status": "ASSIGNED", "assigned_department": "VALIDATION", "expected_row_version": ticket["row_version"]},
        headers=OWNER,
    )
    assert r.status_code == 200 and r.json()["status"] == "ASSIGNED"
    # 예전 row_version으로 다시 바꾸면 동시 수정 충돌
    r = client.post(
        url(f"/error-tickets/{ticket['id']}/status"),
        json={"to_status": "FIX_IN_PROGRESS", "expected_row_version": ticket["row_version"]},
        headers=OWNER,
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "ROW_VERSION_CONFLICT"

    evidence_view = client.get(url(f"/action-items/{item}/evidence"), headers=OWNER).json()
    assert evidence_view["latest_validation"]["context_check_status"] == "RUN"
    assert [s["title"] for s in evidence_view["selections"]] == ["VR"]



def test_release_approval_is_409_while_blocking_ticket_is_open(api, migrated_db):
    # [조건 A, 2026-11-11 세 명 합의] 검증에서 막힌 문서(열린 BLOCKING 티켓)는 QA가 공개 승인할 수 없음
    client, _ = api
    sid, item = _setup(migrated_db)
    ref = _doc(migrated_db)
    MISSING_BODY_DOCS.add(ref["document_id"])
    client.post(url(f"/action-items/{item}/evidence"), json={"document": ref}, headers=OWNER)
    client.post(url(f"/action-items/{item}/evidence/submit"), json={}, headers=OWNER)
    params = {"audit_session_id": str(sid), "severity": "BLOCKING"}
    [ticket] = client.get(url("/error-tickets"), params=params, headers=OWNER).json()["items"]

    r = client.post(url("/release-approvals"), json={"audit_session_id": str(sid), "document": ref}, headers=QA)
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "INVALID_STATE_TRANSITION"
    assert err["details"] == {"reason": "OPEN_BLOCKING_TICKETS", "error_ticket_ids": [ticket["id"]]}
    assert client.get(url(f"/audit-sessions/{sid}/qa-review"), headers=OWNER).status_code == 200

def test_parser_not_connected_leaves_warning(api, migrated_db):
    client, app = api
    app.dependency_overrides[get_page_source] = lambda: None
    _, item = _setup(migrated_db)
    client.post(url(f"/action-items/{item}/evidence"), json={"document": _doc(migrated_db)}, headers=OWNER)
    body = client.post(url(f"/action-items/{item}/evidence/submit"), json={}, headers=OWNER).json()
    assert "CTX-NA" in {f["rule_id"] for f in body["validation"]["findings"]}
    assert body["action_item_status"] == "QA_REVIEW"  # WARNING은 막지 않음


def test_input_rules_and_errors(api, migrated_db):
    client, _ = api
    sid, item = _setup(migrated_db)
    ref = _doc(migrated_db)

    # 모르는 필드(예: 검색 점수)는 거부 → 판정에 섞이지 않음
    r = client.post(url(f"/action-items/{item}/evidence"), json={"document": ref, "relevance_score": 0.9}, headers=OWNER)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")
    # 필수 증빙 기준을 호출자가 보낼 수 없음
    r = client.post(url(f"/action-items/{item}/evidence/submit"), json={"required_evidence_codes": []}, headers=OWNER)
    assert r.status_code == 422
    # 요청 주체 없음
    r = client.post(url(f"/action-items/{item}/evidence"), json={"document": ref})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "ACCESS_DENIED")
    # 없는 Action Item
    r = client.post(url(f"/action-items/{uuid.uuid4()}/evidence"), json={"document": ref}, headers=OWNER)
    assert (r.status_code, r.json()["error"]["code"]) == (404, "NOT_FOUND")
    # 상태상 불가: 선택 전 QA 승인
    r = client.post(url(f"/action-items/{item}/qa-decision"), json={"decision": "APPROVE"}, headers=REVIEWER)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "INVALID_STATE_TRANSITION")
    # 공개 승인: 등록 해시와 다른 해시
    bad = {**ref, "sha256": "f" * 64}
    r = client.post(url("/release-approvals"), json={"audit_session_id": str(sid), "document": bad}, headers=QA)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "HASH_MISMATCH")
    # 잘못된 목록 조건
    r = client.get(url("/error-tickets"), params={"status": "DONE"}, headers=OWNER)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")


def test_failed_request_changes_nothing(api, migrated_db):
    client, _ = api
    _, item = _setup(migrated_db)
    ref = _doc(migrated_db)
    client.post(url(f"/action-items/{item}/evidence"), json={"document": ref}, headers=OWNER)
    # 두 번째 선택은 409 → 같은 요청 안의 변경이 없어야 함 (선택 1건 그대로)
    assert client.post(url(f"/action-items/{item}/evidence"), json={"document": ref}, headers=OWNER).status_code == 409
    view = client.get(url(f"/action-items/{item}/evidence"), headers=OWNER).json()
    assert [s["status"] for s in view["selections"]] == ["SELECTED"]


def test_qa_reject_needs_reason_and_returns_to_collecting(api, migrated_db):
    client, _ = api
    _, item = _setup(migrated_db)
    client.post(url(f"/action-items/{item}/evidence"), json={"document": _doc(migrated_db)}, headers=OWNER)
    client.post(url(f"/action-items/{item}/evidence/submit"), json={}, headers=OWNER)  # → QA_REVIEW

    r = client.post(url(f"/action-items/{item}/qa-decision"), json={"decision": "REJECT"}, headers=REVIEWER)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "INVALID_STATE_TRANSITION")  # 사유 없음
    r = client.post(url(f"/action-items/{item}/qa-decision"), json={"decision": "REJECT", "reason": "원자료 보완"}, headers=REVIEWER)
    assert r.status_code == 200 and r.json()["status"] == "COLLECTING"
    # 반려 사유가 같은 요청에서 OTHER 티켓으로 남음 (contracts §4.3)
    tickets = client.get(url("/error-tickets"), params={"action_item_id": str(item)}, headers=OWNER).json()["items"]
    [t] = [x for x in tickets if x["error_code"] == "OTHER"]
    assert all(x["created_stage"] is None for x in tickets if x["error_code"] != "OTHER")
    assert {k: t[k] for k in ("error_code", "severity", "status", "created_stage", "created_by", "ticket_reason")} == {
        "error_code": "OTHER", "severity": "BLOCKING", "status": "OPEN", "created_stage": "REVIEWER",
        "created_by": REVIEWER["X-Actor-Id"], "ticket_reason": "원자료 보완"}  # fmt: skip


def test_only_the_items_reviewer_decides_and_only_qa_approves_release(api, migrated_db):
    # ADR-011 (2026-11-09): 책임자 검토는 그 건의 reviewer_id만, 공개 승인·무효화는 QA 역할만
    client, _ = api
    sid, item = _setup(migrated_db)
    ref = _doc(migrated_db)
    client.post(url(f"/action-items/{item}/evidence"), json={"document": ref}, headers=OWNER)
    assert client.post(url(f"/action-items/{item}/evidence/submit"), json={}, headers=OWNER).json()["action_item_status"] == "QA_REVIEW"

    for headers in (QA, {"X-Actor-Id": "qa-1", "X-Actor-Role": "REVIEWER"}):  # QA, 다른 건의 책임자
        r = client.post(url(f"/action-items/{item}/qa-decision"), json={"decision": "APPROVE"}, headers=headers)
        assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "NOT_ITEM_REVIEWER"}
    assert client.post(url(f"/action-items/{item}/qa-decision"), json={"decision": "APPROVE"}, headers=REVIEWER).status_code == 200

    body = {"audit_session_id": str(sid), "document": ref}
    r = client.post(url("/release-approvals"), json=body, headers=REVIEWER)  # 책임자는 공개 승인 못 함
    assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "ROLE_NOT_ALLOWED"}
    r = client.post(url("/release-approvals"), json=body, headers=QA)
    assert r.status_code == 201
    revoke = url(f"/release-approvals/{r.json()['id']}/revoke")
    r = client.post(revoke, json={"reason": "재검토"}, headers=REVIEWER)
    assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "ROLE_NOT_ALLOWED"}
    assert client.post(revoke, json={"reason": "재검토"}, headers=QA).status_code == 200


def test_selecting_evidence_outside_search_acl_is_403_without_details(api, migrated_db):
    # 증빙 선택도 미리 검사·PDF 열람과 같은 검색 ACL (범위 밖·없는 문서 구분 없이 같은 403)
    client, _ = api
    _, item = _setup(migrated_db)
    with Session(migrated_db) as s, s.begin():
        s.get(ActionItem, item).assignee_id = "demo-limited"
    limited = {"X-Actor-Id": "demo-limited", "X-Actor-Role": "ASSIGNEE"}
    restricted = _doc(migrated_db)
    with Session(migrated_db) as s, s.begin():
        s.get(Document, uuid.UUID(restricted["document_id"])).disclosure_class = "RESTRICTED"
    unknown = {"document_id": str(uuid.uuid4()), "version": "v1.0", "sha256": "a" * 64}
    for doc in (restricted, unknown):
        r = client.post(url(f"/action-items/{item}/evidence"), json={"document": doc}, headers=limited)
        assert r.status_code == 403, r.text
        assert r.json()["error"]["details"] == {"reason": "OUTSIDE_ACL_SCOPE"}
    r = client.post(url(f"/action-items/{uuid.uuid4()}/evidence"), json={"document": unknown},
                    headers={"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"})  # fmt: skip
    assert r.status_code == 403  # ADMIN은 Action Item 조회 전에 막힘


def test_read_routes_also_need_a_registered_actor(api, migrated_db):
    # #88 때 빠졌던 조회 경로: 헤더 없거나 미등록이면 403
    client, _ = api
    sid, item = _setup(migrated_db)
    for path in (f"/action-items/{item}/evidence", "/error-tickets", f"/audit-sessions/{sid}/qa-review", "/audit-events"):
        for headers in ({}, {"X-Actor-Id": "stranger", "X-Actor-Role": "ASSIGNEE"}):
            r = client.get(url(path), headers=headers)
            assert r.status_code == 403, (path, r.text)


def test_ticket_evidence_text_is_hidden_outside_the_readers_search_acl(api, migrated_db):
    # 본문 검사 티켓 메시지에는 본문 일부가 들어감 → 검색 허용 범위 밖 문서면 조회 응답에서 메시지만 가림
    client, _ = api
    _, item = _setup(migrated_db)
    doc = _doc(migrated_db)
    with Session(migrated_db) as s, s.begin():
        s.get(Document, uuid.UUID(doc["document_id"])).disclosure_class = "RESTRICTED"
    MISSING_BODY_DOCS.add(doc["document_id"])
    assert client.post(url(f"/action-items/{item}/evidence"), json={"document": doc}, headers=OWNER).status_code == 201
    client.post(url(f"/action-items/{item}/evidence/submit"), json={}, headers=OWNER)
    limited = {"X-Actor-Id": "demo-limited", "X-Actor-Role": "ASSIGNEE"}

    def ctx_messages(headers):
        tickets = client.get(url("/error-tickets"), params={"action_item_id": str(item)}, headers=headers).json()["items"]
        open_ = client.get(url(f"/action-items/{item}/evidence"), headers=headers).json()["open_tickets"]
        return [t["message"] for t in tickets + open_ if t["rule_id"].startswith("CTX-0") and t["document_id"]]

    full = ctx_messages(OWNER)
    assert full and all("누락 1건" in m for m in full)  # 권한 있는 사람은 근거 문장 그대로
    hidden = ctx_messages(limited)
    assert hidden and all(m == "검색 허용 범위 밖 문서라 근거 문장을 표시하지 않습니다" for m in hidden)
    body = client.get(url("/error-tickets"), params={"action_item_id": str(item)}, headers=limited).text
    assert "누락 1건" not in body  # 응답 어디에도 본문 조각 없음 (오류 코드·상태는 그대로)
