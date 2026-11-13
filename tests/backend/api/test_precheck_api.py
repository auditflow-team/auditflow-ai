"""증빙 미리 검사 API (POST /api/v1/action-items/{id}/evidence/precheck, PROPOSED) 테스트."""

import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.page_source import get_page_source
from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Document, ErrorTicket, EvidenceSelection
from app.main import API_PREFIX, create_app
from app.governance.context_checker import CONTEXT_RULE_SET_VERSION
from support_people import test_assignment, test_auditor

USER = {"X-Actor-Id": "val-1", "X-Actor-Role": "ASSIGNEE"}  # 시연 인원: 검색 허용 3종
LIMITED = {"X-Actor-Id": "demo-limited", "X-Actor-Role": "ASSIGNEE"}  # 예전 '제한 사용자' — 2026-11-12부터 모든 문서 열람
ADMIN = {"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"}  # 문서 권한 없음 (contracts §1)
MISSING_BODY: set[str] = set()


class _Page:
    def __init__(self, ref, text):
        self.document, self.page, self.text, self.parser_version = ref, 1, text, "parser-test-1"


def fake_pages(ref):
    return [_Page(ref, "첨부 현재 상태 누락 1건" if str(ref.document_id) in MISSING_BODY else "정상 본문")]


@pytest.fixture
def api(migrated_db, api_people):
    MISSING_BODY.clear()
    app = create_app()
    app.dependency_overrides[get_page_source] = lambda: fake_pages
    return TestClient(app, raise_server_exceptions=False), app, migrated_db


def _item(engine, status="COLLECTING", codes=("VALIDATION",)) -> uuid.UUID:
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(
            audit_session_id=sess.id, audit_request_id=req.id, title="VR", source="LLM", status=status,
            evidence_type_codes=list(codes), product_code="P-01", lot_code="L-2507", change_number="CHG-2507",
            **test_assignment(s),
        )  # fmt: skip
        s.add(item)
        s.flush()
        return item.id


def _doc(engine, **overrides) -> dict:
    doc_id = uuid.uuid4()
    values = dict(
        id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"VR-{doc_id.hex[:6]}", version="v1.0",
        sha256=doc_id.hex * 2, title="VR", document_type="Validation", evidence_type_code="VALIDATION",
        approval_status="APPROVED", effective_from=date(2025, 8, 1), product_code="P-01", lot_code="L-2507",
        change_number="CHG-2507", owner_department="VALIDATION", disclosure_class="AUDIT_DISCLOSABLE", raw_metadata={},
    )  # fmt: skip
    values.update(overrides)
    with Session(engine) as s, s.begin():
        s.add(Document(**values))
    return {"document_id": str(doc_id), "version": values["version"], "sha256": values["sha256"]}


def _post(client, item_id, docs, headers=USER, **extra):
    return client.post(f"{API_PREFIX}/action-items/{item_id}/evidence/precheck", json={"documents": docs, **extra},
                       headers=headers)  # fmt: skip


def _counts(engine):
    with Session(engine) as s:
        return tuple(s.scalar(select(func.count()).select_from(m)) for m in (AuditEvent, ErrorTicket, EvidenceSelection))


def test_verdict_per_document_in_request_order_and_not_final(api):
    client, _, engine = api
    item = _item(engine)
    bad, good = _doc(engine, approval_status="DRAFT"), _doc(engine)
    r = _post(client, item, [bad, good])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["final"] is False and body["context_check_status"] == "RUN" and body["rule_set_version"]
    # 판정 기준일(감사일)과 본문 규칙 버전을 응답에 함께 줌 → 배지가 "감사일 기준" 판정임을 밝힐 수 있음 (2026-11-11 합의)
    assert body["reference_date"] == "2026-11-05"
    assert body["context_rule_set_version"] == CONTEXT_RULE_SET_VERSION
    assert [x["document"] for x in body["results"]] == [bad, good]
    assert [x["verdict"] for x in body["results"]] == ["BLOCKING", "CLEAR"]
    assert [f["error_code"] for f in body["results"][0]["findings"]] == ["UNAPPROVED"]
    assert body["results"][1]["findings"] == []


def test_nothing_changes_and_only_the_run_is_recorded(api):
    client, _, engine = api
    item = _item(engine)
    MISSING_BODY.clear()
    draft = _doc(engine, approval_status="DRAFT")
    MISSING_BODY.add(draft["document_id"])  # 본문 일부가 결과 메시지에 들어가는 경우
    events, tickets, selections = _counts(engine)
    assert _post(client, item, [draft]).status_code == 200
    assert _counts(engine) == (events + 1, tickets, selections)  # 티켓·증빙 선택 그대로, 기록은 실행 1건만
    with Session(engine) as s:
        assert (s.get(ActionItem, item).status, s.get(ActionItem, item).row_version) == ("COLLECTING", 1)
        ev = s.scalars(select(AuditEvent).where(AuditEvent.event_type == "EVIDENCE_PRECHECKED")).one()
    assert (ev.actor_id, ev.entity_type, ev.entity_id) == ("val-1", "action_item", str(item))
    assert ev.payload["final"] is False and ev.payload["context_check_status"] == "RUN"
    assert ev.payload["reference_date"] == "2026-11-05"
    assert ev.payload["context_rule_set_version"] == CONTEXT_RULE_SET_VERSION
    assert ev.payload["documents"] == [{"document": draft, "verdict": "BLOCKING", "error_codes": ["DOC_MISSING", "UNAPPROVED"]}]
    assert "누락 1건" not in str(ev.payload)  # 본문 일부(finding 메시지)는 기록하지 않음


def test_denied_precheck_records_no_run(api):
    client, _, engine = api
    item = _item(engine)
    restricted = _doc(engine, disclosure_class="RESTRICTED")
    assert _post(client, item, [restricted], headers=ADMIN).status_code == 403
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.event_type == "EVIDENCE_PRECHECKED")) == 0


def test_required_evidence_is_not_checked_but_body_and_version_are(api):
    client, _, engine = api
    item = _item(engine, codes=("VALIDATION", "SOP"))  # SOP가 없어도 REQ 판정은 하지 않음 (묶음 판정)
    missing = _doc(engine)
    MISSING_BODY.add(missing["document_id"])
    stale = _doc(engine)
    stale_ref = {**stale, "version": "v0.9"}  # 등록된 문서의 다른 버전 → 오류가 아니라 WRONG_VERSION 결과
    body = _post(client, item, [missing, stale_ref]).json()
    codes = [{f["error_code"] for f in x["findings"]} for x in body["results"]]
    assert codes == [{"DOC_MISSING"}, {"WRONG_VERSION"}]
    assert all(f["rule_id"].startswith(("CTX", "VER")) for x in body["results"] for f in x["findings"])


def test_parser_not_connected_is_reported_not_hidden(api):
    client, app, engine = api
    app.dependency_overrides[get_page_source] = lambda: None
    body = _post(client, _item(engine), [_doc(engine)]).json()
    assert body["context_check_status"] == "NOT_CONNECTED"  # CLEAR라도 본문 검사를 안 했음을 화면이 표시


def test_restricted_documents_are_checked_for_any_staff_and_unknown_document_is_403(api):
    """2026-11-12: 사람별 열람 권한표 삭제 — 제한 문서도 누구나 미리 검사. 없는 문서는 그대로 403 (존재 여부 구분 안 함)."""
    client, _, engine = api
    item = _item(engine)
    restricted = _doc(engine, disclosure_class="RESTRICTED", approval_status="DRAFT", version="v1.0")
    ok = _doc(engine)
    r = _post(client, item, [ok, restricted], headers=LIMITED)
    assert r.status_code == 200, r.text
    assert len(r.json()["results"]) == 2
    unknown = {"document_id": str(uuid.uuid4()), "version": "v1.0", "sha256": "a" * 64}
    for headers in (LIMITED, USER):
        r = _post(client, item, [ok, unknown], headers=headers)
        assert r.status_code == 403, r.text
        err = r.json()["error"]
        assert err["code"] == "ACCESS_DENIED" and err["details"] == {"reason": "OUTSIDE_ACL_SCOPE"}
        assert "WRONG_VERSION" not in r.text and "UNAPPROVED" not in r.text


def test_unregistered_actor_and_admin_are_403(api):
    client, _, engine = api
    item, doc = _item(engine), _doc(engine)
    assert _post(client, item, [doc], headers={"X-Actor-Id": "stranger", "X-Actor-Role": "ASSIGNEE"}).status_code == 403
    r = _post(client, item, [doc], headers={"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"})
    assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "NO_DOCUMENT_ACCESS"}


@pytest.mark.parametrize("status", ["DRAFT", "CONFIRMED", "QA_REVIEW", "AUDIT_READY"])
def test_only_assigned_or_collecting(api, status):
    client, _, engine = api
    r = _post(client, _item(engine, status=status), [_doc(engine)])
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"


def test_unknown_item_is_404(api):
    client, _, engine = api
    assert _post(client, uuid.uuid4(), [_doc(engine)]).status_code == 404


def test_bad_requests_are_422(api):
    client, _, engine = api
    item, doc = _item(engine), _doc(engine)
    assert _post(client, item, []).status_code == 422
    assert _post(client, item, [_doc(engine) for _ in range(11)]).status_code == 422
    assert _post(client, item, [doc, doc]).status_code == 422
    assert _post(client, item, [doc], relevance_score=0.9).status_code == 422  # 검색 점수는 받지 않음
    assert _post(client, item, [{**doc, "relevance_score": 0.9}]).status_code == 422


def test_unregistered_actor_gets_403_even_for_unknown_item(api):
    # 권한 없는 사용자에게 Action Item 존재 여부(404)를 알려주지 않음 (최윤지 지적)
    client, _, engine = api
    stranger = {"X-Actor-Id": "stranger", "X-Actor-Role": "ASSIGNEE"}
    doc = _doc(engine)
    for item_id in (_item(engine), uuid.uuid4()):
        r = _post(client, item_id, [doc], headers=stranger)
        assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "NOT_REGISTERED"}  # 공통 확인에서 먼저
    r = _post(client, uuid.uuid4(), [doc], headers={"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"})
    assert r.status_code == 403  # ADMIN도 조회 전에 막힘
