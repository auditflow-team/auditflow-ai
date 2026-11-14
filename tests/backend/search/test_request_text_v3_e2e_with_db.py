"""v3 통합 연결 확인 (ADR-017, PROPOSED): 요청 등록 API → Action Item 추출 v3 → request_text v3 → 확정·배정 → 자동 검색(B0 경로).

실제: 마이그레이션 DB, 요청 등록·확정·자동 검색 API, 검증 게이트, 배정 규칙(resolve_assignment), 검색 ACL, Audit Trail.
대역: LLM(가짜 — 추출 출력과 검색어 분리 출력을 정해 둠), 코퍼스·인코더(world fixture의 메모리 코퍼스). 실제 API 호출 없음.
Needs TEST_DATABASE_URL.
"""

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.action_items.assignment import resolve_assignment
from app.action_items.extraction import PROMPT_VERSION, LlmActionItem, LlmExtraction
from app.action_items.request_text_v3 import METHOD_VERSION, PROMPT_VERSION as RT_PROMPT_VERSION, SplitOutput
from app.api.audit_requests import get_llm
from app.api.search import get_answer_service
from app.db.models import AuditEvent, Auditor
from app.governance.acl import search_allowed_document_ids
from app.main import API_PREFIX, create_app
from app.search.answer_service import AnswerService
from app.search.service import SearchService
from test_search_acl_with_db import world  # noqa: F401 — 같은 DB·메모리 코퍼스 fixture

SCRIBE = {"X-Actor-Id": "scribe-1", "X-Actor-Role": "SCRIBE", "X-Actor-Department": "QA"}
STAFF = {"X-Actor-Id": "demo-user", "X-Actor-Role": "ASSIGNEE", "X-Actor-Department": "VALIDATION"}
ADMIN = {"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN", "X-Actor-Department": "QA"}
RAW = "CHG-2507 밸리데이션 보고서와 안정성 시험 자료를 보여주세요."
SPLIT = {"A1": "CHG-2507 밸리데이션 보고서를 보여주세요.", "A2": "CHG-2507 안정성 시험 자료를 보여주세요."}


class TwoStepLLM:
    """[TEST ONLY] 추출(LlmExtraction)과 검색어 분리(SplitOutput)에 정해 둔 출력을 돌려줌."""

    model = "fake-llm"

    def __init__(self, split=SPLIT):
        self.split, self.schemas, self.user_messages = split, [], []

    def parse(self, system, user, schema):
        self.schemas.append(schema.__name__)
        self.user_messages.append(user)
        if schema is LlmExtraction:
            return LlmExtraction(items=[
                LlmActionItem(title="밸리데이션 보고서", description="CHG-2507 밸리데이션 보고서", evidence_type_codes=["VALIDATION"],
                              product_code=None, lot_code=None, change_number="CHG-2507"),
                LlmActionItem(title="안정성 시험 자료", description="안정성 시험 자료", evidence_type_codes=["STABILITY"],
                              product_code=None, lot_code=None, change_number="CHG-2507")])  # fmt: skip
        targets = json.loads(user)["target_items"]
        return SplitOutput.model_validate({"items": [{"item_id": t["item_id"], "request_text": self.split[t["item_id"]]} for t in targets]})


@pytest.fixture
def flow(world, api_people):  # noqa: F811
    engine, _, session_id, docs, runtime = world
    with Session(engine) as s:
        auditor_id = s.scalar(select(Auditor.auditor_id).where(Auditor.audit_session_id == session_id))
    app = create_app()
    llm = TwoStepLLM()
    app.dependency_overrides[get_llm] = lambda: llm
    # 자동 검색: 실제 SearchService·ACL + 메모리 코퍼스, 답변 생성 끔 (DOCUMENT_SEARCH 경로 = B0 Top5만)
    app.dependency_overrides[get_answer_service] = lambda: AnswerService(
        SearchService(acl=search_allowed_document_ids, runtime=runtime), None, None, enabled=False)
    client = TestClient(app, raise_server_exceptions=False)
    r = client.post(f"{API_PREFIX}/audit-requests", headers=SCRIBE,
                    json={"audit_session_id": str(session_id), "auditor_id": str(auditor_id), "raw_text": RAW})
    assert r.status_code == 201, r.text
    return client, engine, session_id, llm, r.json()


def _events(engine, kind):
    with Session(engine) as s:
        return [e.payload for e in s.scalars(select(AuditEvent).where(AuditEvent.event_type == kind).order_by(AuditEvent.id))]


def test_register_response_shape_is_unchanged_and_items_get_split_request_texts(flow):
    client, engine, _, llm, body = flow
    assert set(body) == {"audit_request_id", "action_items", "extraction"}
    assert set(body["extraction"]) == {"status", "message", "model", "prompt_version", "corrections"}  # 프론트 타입과 같음
    assert body["extraction"]["prompt_version"] == PROMPT_VERSION
    items = body["action_items"]
    one = client.get(f"{API_PREFIX}/action-items/{items[0]['id']}", headers=SCRIBE).json()
    assert set(items[0]) == set(one)  # 등록 응답의 항목 칸 = 단건 조회 칸 (기존 items_out 그대로)
    assert [(i["evidence_type_codes"], i["change_number"], i["status"]) for i in items] == [
        (["VALIDATION"], "CHG-2507", "DRAFT"), (["STABILITY"], "CHG-2507", "DRAFT")]
    assert [i["request_text"] for i in items] == [SPLIT["A1"], SPLIT["A2"]]
    assert llm.schemas == ["LlmExtraction", "SplitOutput"]  # 추출 1회 + 검색어 분리 1회
    sent = json.loads(llm.user_messages[1])
    assert sent["request_text_source"] == RAW and "description" not in json.dumps(sent["target_items"], ensure_ascii=False)


def test_extracted_event_records_request_text_method_and_new_keys(flow):
    _, engine, _, _, body = flow
    [ev] = _events(engine, "ACTION_ITEMS_EXTRACTED")
    assert ev["prompt_version"] == PROMPT_VERSION and ev["request_text_method"] == METHOD_VERSION
    assert ev["request_text_reasons"] == ["GPT_SPLIT", "GPT_SPLIT"]
    assert (ev["request_text_model"], ev["request_text_prompt_version"], ev["request_text_gpt_calls"], ev["request_text_fallbacks"]) == (
        "fake-llm", RT_PROMPT_VERSION, 1, [])
    assert ev["action_item_ids"] == [i["id"] for i in body["action_items"]]


def test_confirm_assigns_with_unchanged_rules_and_auto_search_uses_the_stored_request_text(flow):
    client, engine, session_id, _, body = flow
    item = body["action_items"][0]
    r = client.post(f"{API_PREFIX}/action-items/{item['id']}/confirm", headers=SCRIBE,
                    json={"unrestricted_scope_fields": ["product_code", "lot_code"]})
    assert r.status_code == 200, r.text
    with Session(engine) as s:
        expected = resolve_assignment(s, ["VALIDATION"])
    got = r.json()
    assert (got["status"], got["department_codes"], got["assignee_id"], got["reviewer_id"]) == (
        "ASSIGNED", [expected["department_code"]], expected["assignee_id"], expected["reviewer_id"])

    r = client.post(f"{API_PREFIX}/action-items/{item['id']}/auto-search", headers=STAFF, json={"audit_session_id": str(session_id)})
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["query_source"], out["request_text"], out["route"]) == ("REQUEST_TEXT", SPLIT["A1"], "DOCUMENT_SEARCH")
    assert out["scope"] == {"product_code": None, "lot_code": None, "change_number": "CHG-2507"}
    assert out["hits"] and out["answer_status"] == "NOT_REQUESTED"
    [searched] = _events(engine, "SEARCH_EXECUTED")
    assert searched["query_text"] == SPLIT["A1"]  # B0 검색 입력 = 저장된 v3 request_text


def test_draft_item_and_admin_cannot_auto_search(flow):
    client, engine, session_id, _, body = flow
    draft = body["action_items"][1]
    r = client.post(f"{API_PREFIX}/action-items/{draft['id']}/auto-search", headers=STAFF, json={"audit_session_id": str(session_id)})
    assert r.status_code == 409  # 확정 전(DRAFT)은 검색하지 않음
    r = client.post(f"{API_PREFIX}/action-items/{draft['id']}/auto-search", headers=ADMIN, json={"audit_session_id": str(session_id)})
    assert r.status_code == 403
    assert _events(engine, "SEARCH_EXECUTED") == []


def test_split_failure_keeps_registration_and_blocks_auto_search(world, api_people):  # noqa: F811
    """검색어 분리 실패(검증 2회 실패) → C0처럼 None, 등록은 201, 자동 검색은 게이트가 막음 (fail-closed)."""
    engine, _, session_id, _, runtime = world
    with Session(engine) as s:
        auditor_id = s.scalar(select(Auditor.auditor_id).where(Auditor.audit_session_id == session_id))
    app = create_app()
    llm = TwoStepLLM(split={"A1": "CHG-2601 최종 보고서", "A2": "CHG-2601 최종 자료"})  # 원문에 없는 식별자·단어
    app.dependency_overrides[get_llm] = lambda: llm
    app.dependency_overrides[get_answer_service] = lambda: AnswerService(
        SearchService(acl=search_allowed_document_ids, runtime=runtime), None, None, enabled=False)
    client = TestClient(app, raise_server_exceptions=False)
    r = client.post(f"{API_PREFIX}/audit-requests", headers=SCRIBE,
                    json={"audit_session_id": str(session_id), "auditor_id": str(auditor_id), "raw_text": RAW})
    assert r.status_code == 201
    body = r.json()
    assert [i["request_text"] for i in body["action_items"]] == [None, None]
    assert sum("(GPT_FALLBACK_NONE)" in c for c in body["extraction"]["corrections"]) == 2
    [ev] = _events(engine, "ACTION_ITEMS_EXTRACTED")
    assert ev["request_text_gpt_calls"] == 2 and ev["request_text_fallbacks"][0]["items"] == [1, 2]
    assert ev["request_text_fallbacks"][0]["outcome"] == ["GPT_FALLBACK_NONE"] and ev["request_text_fallbacks"][0]["causes"]
    item = body["action_items"][0]
    r = client.post(f"{API_PREFIX}/action-items/{item['id']}/confirm", headers=SCRIBE,
                    json={"unrestricted_scope_fields": ["product_code", "lot_code"]})
    assert r.status_code == 200  # 확정은 가능 (request_text는 검색 게이트에서만 필수)
    r = client.post(f"{API_PREFIX}/action-items/{item['id']}/auto-search", headers=STAFF, json={"audit_session_id": str(session_id)})
    assert r.status_code == 409 and r.json()["error"]["details"]["reason"] == "AUTO_SEARCH_BLOCKED"
    assert "REQUEST_TEXT_MISSING" in [f["code"] for f in r.json()["error"]["details"]["findings"]]
