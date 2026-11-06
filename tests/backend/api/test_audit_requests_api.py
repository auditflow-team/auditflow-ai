"""감사 요청 등록 API 테스트 (담당: 유수환). 가짜 LLM을 써서 실제 API를 부르지 않습니다."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.action_items.extraction import PROMPT_VERSION, ExtractionError, LlmActionItem, LlmExtraction
from app.api.audit_requests import _Unavailable, get_llm
from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession
from app.main import API_PREFIX, create_app
from scripts.seed_people import seed_people

SCRIBE = {"X-Actor-Id": "scribe-1", "X-Actor-Role": "SCRIBE", "X-Actor-Department": "QA"}
TEXT = "2025년 7월 변경 원자재(CHG-2507) 관련 Validation Report와 관련 Deviation 기록을 보여 주세요. 제품 P-01."


class FakeLLM:
    model = "fake-llm"

    def __init__(self, result: LlmExtraction | None = None, error: Exception | None = None):
        self.result, self.error, self.calls = result, error, 0

    def parse(self, system, user, schema):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


def _llm_item(title, codes, **scope):
    return LlmActionItem(title=title, description=title, evidence_type_codes=codes,
                         product_code=scope.get("product_code"), lot_code=scope.get("lot_code"),
                         change_number=scope.get("change_number"))  # fmt: skip


@pytest.fixture
def setup(migrated_db):
    with Session(migrated_db) as s, s.begin():
        seed_people(s)
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        closed = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="closed", audit_date="2026-11-04", status="CLOSED")
        s.add_all([sess, closed])
        s.flush()
        ids = {"session": str(sess.id), "closed": str(closed.id)}
    app = create_app()
    return app, migrated_db, ids


def _client(app, llm):
    app.dependency_overrides[get_llm] = lambda: llm
    return TestClient(app, raise_server_exceptions=False)


def _events(engine, kind):
    with Session(engine) as s:
        return [e.payload for e in s.scalars(select(AuditEvent).where(AuditEvent.event_type == kind).order_by(AuditEvent.id))]


def test_register_extracts_draft_items_and_records_versions(setup):
    app, engine, ids = setup
    llm = FakeLLM(LlmExtraction(items=[
        _llm_item("Validation Report", ["VALIDATION"], product_code="P-01", change_number="CHG-2507"),
        _llm_item("Deviation 기록", ["DEVIATION"], change_number="CHG-2507"),
    ]))  # fmt: skip
    r = _client(app, llm).post(f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["session"], "raw_text": TEXT}, headers=SCRIBE)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["extraction"]["status"] == "OK"
    assert [(i["status"], i["source"], i["evidence_type_codes"]) for i in body["action_items"]] == [
        ("DRAFT", "LLM", ["VALIDATION"]), ("DRAFT", "LLM", ["DEVIATION"])]
    assert body["action_items"][0]["product_code"] == "P-01"
    [created] = _events(engine, "AUDIT_REQUEST_CREATED")
    assert created["raw_text"] == TEXT
    [extracted] = _events(engine, "ACTION_ITEMS_EXTRACTED")
    assert (extracted["status"], extracted["model"], extracted["prompt_version"]) == ("OK", "fake-llm", PROMPT_VERSION)
    assert len(extracted["action_item_ids"]) == 2
    with Session(engine) as s:
        req = s.get(AuditRequest, uuid.UUID(body["audit_request_id"]))
        assert (req.raw_text, req.received_by) == (TEXT, "scribe-1")


def test_python_rules_still_apply_to_llm_output(setup):
    """요청문에 없는 범위 값은 버리고, 부서가 다르면 나눕니다 (extraction 모듈 규칙)."""
    app, engine, ids = setup
    llm = FakeLLM(LlmExtraction(items=[_llm_item("자료", ["VALIDATION", "DEVIATION"], lot_code="L-9999")]))
    r = _client(app, llm).post(f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["session"], "raw_text": TEXT}, headers=SCRIBE)
    items = r.json()["action_items"]
    assert [i["evidence_type_codes"] for i in items] == [["VALIDATION"], ["DEVIATION"]]
    assert all(i["lot_code"] is None for i in items)
    assert r.json()["extraction"]["corrections"]


def test_extraction_failure_keeps_the_request(setup):
    app, engine, ids = setup
    llm = FakeLLM(error=ExtractionError("LLM이 응답을 거부했습니다"))
    r = _client(app, llm).post(f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["session"], "raw_text": TEXT}, headers=SCRIBE)
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["extraction"]["status"], body["action_items"]) == ("FAILED", [])
    with Session(engine) as s:
        assert s.get(AuditRequest, uuid.UUID(body["audit_request_id"])) is not None  # 원문은 저장됨
        assert s.scalar(select(ActionItem)) is None
    [failed] = _events(engine, "ACTION_ITEMS_EXTRACTED")
    assert failed["status"] == "FAILED"
    # 원문이 저장됐으니 수동 추가로 이어갈 수 있음
    manual = _client(app, llm).post(f"{API_PREFIX}/action-items", json={"audit_request_id": body["audit_request_id"]}, headers=SCRIBE)
    assert manual.status_code == 201


def test_no_llm_configured_is_reported_as_failed_extraction(setup):
    app, _, ids = setup
    r = _client(app, _Unavailable("OPENAI_API_KEY가 설정되지 않았습니다")).post(
        f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["session"], "raw_text": TEXT}, headers=SCRIBE)
    assert (r.status_code, r.json()["extraction"]["status"]) == (201, "FAILED")


def test_non_document_request_gives_zero_items(setup):
    app, _, ids = setup
    r = _client(app, FakeLLM(LlmExtraction(items=[]))).post(
        f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["session"], "raw_text": "점심은 12시에 하겠습니다"}, headers=SCRIBE)
    assert (r.status_code, r.json()["action_items"], r.json()["extraction"]["status"]) == (201, [], "OK")


def test_extracted_draft_can_be_confirmed_and_assigned(setup):
    """요청 등록 → 추출(DRAFT) → 확정 → 담당자·책임자 배정까지 실제 API로 이어지는지."""
    app, _, ids = setup
    llm = FakeLLM(LlmExtraction(items=[_llm_item("Validation Report", ["VALIDATION"], product_code="P-01", change_number="CHG-2507")]))
    client = _client(app, llm)
    [item] = client.post(f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["session"], "raw_text": TEXT}, headers=SCRIBE).json()["action_items"]
    r = client.post(f"{API_PREFIX}/action-items/{item['id']}/confirm", json={"unrestricted_scope_fields": ["lot_code"]}, headers=SCRIBE)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["assignee_id"], r.json()["reviewer_id"]) == ("ASSIGNED", "val-1", "qa-1")


@pytest.mark.parametrize(
    ("body", "status"),
    [({"raw_text": TEXT}, 422),  # 세션 없음
     ({"audit_session_id": None, "raw_text": "   "}, 422),  # 공백만
     ({"audit_session_id": None, "raw_text": TEXT, "relevance_score": 1}, 422),  # 모르는 필드
     ({"audit_session_id": str(uuid.uuid4()), "raw_text": TEXT}, 404)],
)  # fmt: skip
def test_input_rules(setup, body, status):
    app, _, ids = setup
    body = {**body, **({"audit_session_id": ids["session"]} if body.get("audit_session_id", "x") is None else {})}
    llm = FakeLLM(LlmExtraction(items=[]))
    r = _client(app, llm).post(f"{API_PREFIX}/audit-requests", json=body, headers=SCRIBE)
    assert r.status_code == status
    assert llm.calls == 0  # 입력이 잘못되면 LLM을 부르지 않음


def test_closed_session_and_missing_actor(setup):
    app, _, ids = setup
    llm = FakeLLM(LlmExtraction(items=[]))
    client = _client(app, llm)
    closed = client.post(f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["closed"], "raw_text": TEXT}, headers=SCRIBE)
    assert (closed.status_code, closed.json()["error"]["code"]) == (409, "INVALID_STATE_TRANSITION")
    no_actor = client.post(f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["session"], "raw_text": TEXT})
    assert no_actor.status_code == 403
    assert llm.calls == 0
