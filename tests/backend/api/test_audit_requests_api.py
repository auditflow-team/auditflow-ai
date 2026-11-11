"""감사 요청 등록 API 테스트 (담당: 유수환). 가짜 LLM을 써서 실제 API를 부르지 않습니다."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.action_items.extraction import PROMPT_VERSION, ExtractionError, LlmActionItem, LlmExtraction
from app.api.audit_requests import _Unavailable, get_llm
from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Auditor, Person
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
        a, b, other = (Auditor(audit_session_id=sess.id, code="A", name="감사관 A"), Auditor(audit_session_id=sess.id, code="B", name="감사관 B"),
                       Auditor(audit_session_id=closed.id, code="A", name="다른 세션 감사관"))  # fmt: skip
        s.add_all([a, b, other])
        s.flush()
        ids = {"session": str(sess.id), "closed": str(closed.id), "auditor": str(a.auditor_id), "auditor_b": str(b.auditor_id),
               "other_auditor": str(other.auditor_id)}  # fmt: skip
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
    r = _client(app, llm).post(f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["session"], "auditor_id": ids["auditor"], "raw_text": TEXT}, headers=SCRIBE)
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
    r = _client(app, llm).post(f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["session"], "auditor_id": ids["auditor"], "raw_text": TEXT}, headers=SCRIBE)
    items = r.json()["action_items"]
    assert [i["evidence_type_codes"] for i in items] == [["VALIDATION"], ["DEVIATION"]]
    assert all(i["lot_code"] is None for i in items)
    assert r.json()["extraction"]["corrections"]


def test_extraction_failure_keeps_the_request(setup):
    app, engine, ids = setup
    llm = FakeLLM(error=ExtractionError("LLM이 응답을 거부했습니다"))
    r = _client(app, llm).post(f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["session"], "auditor_id": ids["auditor"], "raw_text": TEXT}, headers=SCRIBE)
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
        f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["session"], "auditor_id": ids["auditor"], "raw_text": TEXT}, headers=SCRIBE)
    assert (r.status_code, r.json()["extraction"]["status"]) == (201, "FAILED")


def test_non_document_request_gives_zero_items(setup):
    app, _, ids = setup
    r = _client(app, FakeLLM(LlmExtraction(items=[]))).post(
        f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["session"], "auditor_id": ids["auditor"], "raw_text": "점심은 12시에 하겠습니다"}, headers=SCRIBE)
    assert (r.status_code, r.json()["action_items"], r.json()["extraction"]["status"]) == (201, [], "OK")


def test_extracted_draft_can_be_confirmed_and_assigned(setup):
    """요청 등록 → 추출(DRAFT) → 확정 → 담당자·책임자 배정까지 실제 API로 이어지는지."""
    app, _, ids = setup
    llm = FakeLLM(LlmExtraction(items=[_llm_item("Validation Report", ["VALIDATION"], product_code="P-01", change_number="CHG-2507")]))
    client = _client(app, llm)
    [item] = client.post(f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["session"], "auditor_id": ids["auditor"], "raw_text": TEXT}, headers=SCRIBE).json()["action_items"]
    r = client.post(f"{API_PREFIX}/action-items/{item['id']}/confirm", json={"unrestricted_scope_fields": ["lot_code"]}, headers=SCRIBE)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["assignee_id"], r.json()["reviewer_id"]) == ("ASSIGNED", "val-1", "qa-1")


@pytest.mark.parametrize(
    ("body", "status", "reason"),
    [({"raw_text": TEXT, "auditor_id": None}, 422, None),  # 세션 없음
     ({"audit_session_id": None, "raw_text": TEXT}, 422, None),  # 감사관 없음 (contracts §3.1 필수)
     ({"audit_session_id": None, "auditor_id": None, "raw_text": "   "}, 422, None),  # 공백만
     ({"audit_session_id": None, "auditor_id": None, "raw_text": TEXT, "relevance_score": 1}, 422, None),  # 모르는 필드
     ({"audit_session_id": None, "auditor_id": str(uuid.uuid4()), "raw_text": TEXT}, 422, "UNKNOWN_AUDITOR"),  # 없는 감사관
     ({"audit_session_id": None, "auditor_id": "other", "raw_text": TEXT}, 422, "UNKNOWN_AUDITOR"),  # 다른 세션의 감사관
     ({"audit_session_id": str(uuid.uuid4()), "auditor_id": None, "raw_text": TEXT}, 404, None)],
)  # fmt: skip
def test_input_rules(setup, body, status, reason):
    """None = 이 테스트 세션·감사관으로 채움, "other" = 다른 세션의 감사관."""
    app, engine, ids = setup
    fill = {"audit_session_id": ids["session"], "auditor_id": ids["auditor"]}
    body = {k: (fill[k] if v is None else ids["other_auditor"] if v == "other" else v) for k, v in body.items()}
    llm = FakeLLM(LlmExtraction(items=[]))
    r = _client(app, llm).post(f"{API_PREFIX}/audit-requests", json=body, headers=SCRIBE)
    assert r.status_code == status
    if reason:
        assert r.json()["error"]["details"]["reason"] == reason
    assert llm.calls == 0  # 입력이 잘못되면 LLM을 부르지 않음
    with Session(engine) as s:
        assert s.scalar(select(AuditRequest)) is None  # 아무것도 저장 안 됨


def test_numbers_items_per_auditor(setup):
    """contracts §3.1: 서버가 감사관별 번호를 붙임. 추출 순서대로, 요청이 아니라 Action Item 단위, 감사관마다 따로."""
    app, engine, ids = setup
    llm = FakeLLM(LlmExtraction(items=[_llm_item("Validation Report", ["VALIDATION"]), _llm_item("Deviation 기록", ["DEVIATION"])]))
    client = _client(app, llm)
    post = lambda auditor: client.post(f"{API_PREFIX}/audit-requests", headers=SCRIBE,
                                       json={"audit_session_id": ids["session"], "auditor_id": ids[auditor], "raw_text": TEXT})  # fmt: skip
    first, by_b, second = post("auditor").json(), post("auditor_b").json(), post("auditor").json()
    assert [i["display_no"] for i in first["action_items"]] == ["A-01", "A-02"]
    assert [i["display_no"] for i in by_b["action_items"]] == ["B-01", "B-02"]
    assert [i["display_no"] for i in second["action_items"]] == ["A-03", "A-04"]
    manual = client.post(f"{API_PREFIX}/action-items", json={"audit_request_id": first["audit_request_id"]}, headers=SCRIBE)
    assert manual.json()["display_no"] == "A-05"  # 직접 추가도 그 요청 감사관의 다음 번호
    with Session(engine) as s:
        assert str(s.get(AuditRequest, uuid.UUID(first["audit_request_id"])).auditor_id) == ids["auditor"]
    created = _events(engine, "AUDIT_REQUEST_CREATED")
    assert [(e["auditor_id"], e["auditor_code"]) for e in created] == [(ids["auditor"], "A"), (ids["auditor_b"], "B"), (ids["auditor"], "A")]


def test_failed_extraction_uses_no_number(setup):
    app, engine, ids = setup
    client = _client(app, FakeLLM(error=ExtractionError("x")))
    body = client.post(f"{API_PREFIX}/audit-requests", headers=SCRIBE,
                       json={"audit_session_id": ids["session"], "auditor_id": ids["auditor"], "raw_text": TEXT}).json()  # fmt: skip
    manual = client.post(f"{API_PREFIX}/action-items", json={"audit_request_id": body["audit_request_id"]}, headers=SCRIBE)
    assert manual.json()["display_no"] == "A-01"


def test_list_auditors(setup):
    app, _, ids = setup
    client = _client(app, FakeLLM(LlmExtraction(items=[])))
    r = client.get(f"{API_PREFIX}/audit-sessions/{ids['session']}/auditors", headers=SCRIBE)
    assert r.status_code == 200, r.text
    assert [(a["code"], a["name"], a["auditor_id"]) for a in r.json()["items"]] == [
        ("A", "감사관 A", ids["auditor"]), ("B", "감사관 B", ids["auditor_b"])]  # 다른 세션 감사관은 안 나옴
    assert client.get(f"{API_PREFIX}/audit-sessions/{uuid.uuid4()}/auditors", headers=SCRIBE).status_code == 404
    assert client.get(f"{API_PREFIX}/audit-sessions/{ids['session']}/auditors").status_code == 403  # 요청 주체 확인


def test_closed_session_and_missing_actor(setup):
    app, _, ids = setup
    llm = FakeLLM(LlmExtraction(items=[]))
    client = _client(app, llm)
    closed = client.post(f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["closed"], "auditor_id": ids["other_auditor"], "raw_text": TEXT}, headers=SCRIBE)
    assert (closed.status_code, closed.json()["error"]["code"]) == (409, "INVALID_STATE_TRANSITION")
    assert closed.json()["error"]["details"] == {"reason": "AUDIT_SESSION_CLOSED"}  # 다른 변경 API와 같음 (contracts §3.5)
    no_actor = client.post(f"{API_PREFIX}/audit-requests", json={"audit_session_id": ids["session"], "auditor_id": ids["auditor"], "raw_text": TEXT})
    assert no_actor.status_code == 403
    assert llm.calls == 0


def test_list_registered_requests_in_received_order(setup):
    """등록한 요청은 서버에 남아 새로고침해도 Front Room 대화에 다시 보임. 다른 세션 요청은 안 나옴."""
    app, engine, ids = setup
    llm = FakeLLM(LlmExtraction(items=[_llm_item("Validation Report", ["VALIDATION"]), _llm_item("Deviation 기록", ["DEVIATION"])]))
    client = _client(app, llm)
    post = lambda auditor, text: client.post(f"{API_PREFIX}/audit-requests", headers=SCRIBE,
                                             json={"audit_session_id": ids["session"], "auditor_id": ids[auditor], "raw_text": text})  # fmt: skip
    first, second = post("auditor", "첫 요청 " + TEXT).json(), post("auditor_b", "두 번째 요청").json()
    r = client.get(f"{API_PREFIX}/audit-requests", params={"audit_session_id": ids["session"]}, headers=SCRIBE)
    assert r.status_code == 200, r.text
    got = r.json()["items"]
    assert [(x["audit_request_id"], x["auditor_code"], x["raw_text"], x["action_item_count"], x["received_by"]) for x in got] == [
        (first["audit_request_id"], "A", "첫 요청 " + TEXT, 2, "scribe-1"), (second["audit_request_id"], "B", "두 번째 요청", 2, "scribe-1")]
    assert got[0]["received_at"].endswith("+00:00")
    other = client.get(f"{API_PREFIX}/audit-requests", params={"audit_session_id": ids["closed"]}, headers=SCRIBE)
    assert other.json()["items"] == []
    assert client.get(f"{API_PREFIX}/audit-requests", params={"audit_session_id": str(uuid.uuid4())}, headers=SCRIBE).status_code == 404


def test_list_counts_zero_when_extraction_failed(setup):
    app, _, ids = setup
    client = _client(app, FakeLLM(error=ExtractionError("x")))
    client.post(f"{API_PREFIX}/audit-requests", headers=SCRIBE,
                json={"audit_session_id": ids["session"], "auditor_id": ids["auditor"], "raw_text": TEXT})  # fmt: skip
    [row] = client.get(f"{API_PREFIX}/audit-requests", params={"audit_session_id": ids["session"]}, headers=SCRIBE).json()["items"]
    assert row["action_item_count"] == 0


def test_admin_cannot_register_audit_request(setup):
    """contracts §1: ADMIN은 업무 행동 금지 → 403, LLM을 부르지 않고 아무것도 저장하지 않음 (2026-11-10 최윤지 통합 검증 결함)."""
    app, engine, ids = setup
    with Session(engine) as s, s.begin():  # 등록된 활성 ADMIN (미등록이면 NOT_REGISTERED로 막혀 역할 검사를 확인 못 함)
        s.add(Person(person_id="admin-1", name="테스트 관리자", department_code="QA", roles=["ADMIN"]))
    llm = FakeLLM(LlmExtraction(items=[_llm_item("Validation Report", ["VALIDATION"])]))
    r = _client(app, llm).post(f"{API_PREFIX}/audit-requests", headers={"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"},
                               json={"audit_session_id": ids["session"], "auditor_id": ids["auditor"], "raw_text": TEXT})  # fmt: skip
    assert r.status_code == 403, r.text
    assert r.json()["error"]["details"]["reason"] == "ROLE_NOT_ALLOWED"
    assert llm.calls == 0
    with Session(engine) as s:
        assert s.scalar(select(AuditRequest)) is None
        assert s.scalar(select(ActionItem)) is None
