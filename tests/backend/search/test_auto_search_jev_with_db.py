"""/auto-search → Jev 라우팅 입력·후속 경로 (contracts §5-J·§5-K PROPOSED) — 실제 마이그레이션 DB + HTTP.

확인: Jev(라우터)가 받는 질문 = 저장된 request_text, DOCUMENT_SEARCH·EVIDENCE_ANSWER별 후속 실행과 Audit Trail,
기능 꺼짐·라우터 실패(fallback) 시 Top 5만, request_text가 비면 라우터·검색 모두 호출하지 않음.
실제: 검색 ACL·게이트·B0 검색 코드·Audit Trail·API. 대역: 라우터(받은 질문을 기록), 로컬 답변 모델, 메모리 코퍼스 (world fixture).
실제 Jev SDK·HTTP 요청 내용은 ai/tests/test_auto_search_jev_router.py(MockTransport)에서 확인합니다. Needs TEST_DATABASE_URL.
"""

import json
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.search import get_answer_service
from app.db.models import ActionItem, AuditEvent
from app.governance.acl import search_allowed_document_ids
from app.main import API_PREFIX, create_app
from app.search.answer_service import AnswerService
from app.search.service import SearchService
from rag_service.answer import Completion, LocalAnswerGenerator
from rag_service.router import RouteDecision
from test_search_acl_with_db import world  # noqa: F401 — 같은 DB·메모리 코퍼스 fixture

STAFF = {"X-Actor-Id": "demo-user", "X-Actor-Role": "ASSIGNEE", "X-Actor-Department": "VALIDATION"}
SCRIBE = {"X-Actor-Id": "scribe-1", "X-Actor-Role": "SCRIBE", "X-Actor-Department": "QA"}
REQUEST_TEXT = "밸리데이션 보고서를 보여주세요."  # 메모리 코퍼스 페이지('밸리데이션 보고서 … 원문')와 맞는 문장
QUOTE = "밸리데이션 보고서 AUDIT_DISCLOSABLE 원문"


class RecordingRouter:
    """[TEST ONLY] Jev 대역: 받은 질문을 기록하고 정해 둔 결정을 돌려줌."""

    def __init__(self, decision: RouteDecision):
        self.decision, self.queries = decision, []

    def route(self, query):
        self.queries.append(query)
        return self.decision


class Backend:
    """[TEST ONLY] 로컬 답변 모델 대역: 받은 user 메시지를 기록하고 AUDIT_DISCLOSABLE 페이지를 인용."""
    runs_locally, model = True, "qwen3:8b"

    def __init__(self):
        self.users = []

    def complete(self, system, user, schema):
        self.users.append(user)
        blocks = dict(re.findall(r"\[(E\d+)\] (.*?)(?=\n\[E\d+\] |\Z)", user, re.S))
        eid = next(i for i, b in blocks.items() if "AUDIT_DISCLOSABLE" in b)
        raw = {"answer_status": "ANSWERED", "claims": [{"statement": "밸리데이션 보고서 원문이 있습니다.", "evidence_id": eid, "quote": QUOTE}]}
        return Completion(json.dumps(raw, ensure_ascii=False), "stop", None, self.model)


EA = RouteDecision("EVIDENCE_ANSWER", "jev", None, 0.93, {"EVIDENCE_ANSWER": 0.93}, "jev-1.14.0", 10.0, 100)
DS = RouteDecision("DOCUMENT_SEARCH", "jev", None, 0.91, {"DOCUMENT_SEARCH": 0.91}, "jev-1.14.0", 10.0, 100)
FAILED = RouteDecision("DOCUMENT_SEARCH", "fallback", "API_ERROR:500")


@pytest.fixture
def client_for(world, api_people):  # noqa: F811
    engine, item_id, session_id, _, runtime = world
    with Session(engine) as s, s.begin():
        it = s.get(ActionItem, item_id)
        it.evidence_type_codes, it.request_text = ["VALIDATION"], REQUEST_TEXT

    def make(router, enabled=True):
        backend = Backend()
        app = create_app()
        app.dependency_overrides[get_answer_service] = lambda: AnswerService(
            SearchService(acl=search_allowed_document_ids, runtime=runtime), router, LocalAnswerGenerator(backend), enabled)
        return TestClient(app, raise_server_exceptions=False), backend

    return make, engine, item_id, session_id


def _post(client, item_id, session_id, headers=STAFF):
    return client.post(f"{API_PREFIX}/action-items/{item_id}/auto-search", headers=headers, json={"audit_session_id": str(session_id)})


def _events(engine):
    with Session(engine) as s:
        return {e.event_type: e.payload for e in s.scalars(select(AuditEvent).where(
            AuditEvent.event_type.in_(["SEARCH_EXECUTED", "EVIDENCE_ANSWER_GENERATED"])))}


def test_jev_receives_the_stored_request_text_and_evidence_answer_runs(client_for):
    make, engine, item_id, session_id = client_for
    router = RecordingRouter(EA)
    client, backend = make(router)
    r = _post(client, item_id, session_id)
    assert r.status_code == 200, r.text
    out = r.json()
    assert router.queries == [REQUEST_TEXT]  # Jev 입력 = 저장된 request_text (원문·제목 아님)
    assert (out["route"], out["route_source"], out["answer_status"], out["request_text"]) == (
        "EVIDENCE_ANSWER", "jev", "ANSWERED", REQUEST_TEXT)
    assert len(backend.users) == 1 and REQUEST_TEXT in backend.users[0]  # 로컬 답변 모델 질문도 같은 문장
    events = _events(engine)
    assert events["SEARCH_EXECUTED"]["query_text"] == REQUEST_TEXT  # B0 검색 질의 = request_text
    assert set(events) == {"SEARCH_EXECUTED", "EVIDENCE_ANSWER_GENERATED"}
    assert REQUEST_TEXT not in json.dumps(events["EVIDENCE_ANSWER_GENERATED"], ensure_ascii=False)  # 답변 기록에 질문 원문 없음


def test_document_search_route_returns_top5_only(client_for):
    make, engine, item_id, session_id = client_for
    router = RecordingRouter(DS)
    client, backend = make(router)
    out = _post(client, item_id, session_id).json()
    assert router.queries == [REQUEST_TEXT]
    assert (out["route"], out["route_source"], out["answer_status"]) == ("DOCUMENT_SEARCH", "jev", "NOT_REQUESTED")
    assert out["hits"] and backend.users == []  # 답변 생성 안 함
    assert set(_events(engine)) == {"SEARCH_EXECUTED"}


@pytest.mark.parametrize("router, enabled, source", [
    (RecordingRouter(EA), False, "disabled"),  # 서버 기능 꺼짐(EVIDENCE_ANSWER_ENABLED 아님) → 라우터 호출 안 함
    (None, True, "disabled"),  # 라우터 미구성
    (RecordingRouter(FAILED), True, "fallback"),  # Jev API 실패 → DOCUMENT_SEARCH fallback
])
def test_disabled_or_failed_router_still_returns_top5(client_for, router, enabled, source):
    make, engine, item_id, session_id = client_for
    client, backend = make(router, enabled)
    r = _post(client, item_id, session_id)
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["route"], out["route_source"], out["answer_status"]) == ("DOCUMENT_SEARCH", source, "NOT_REQUESTED")
    assert out["hits"] and backend.users == []
    if router is not None:
        assert router.queries == ([] if not enabled else [REQUEST_TEXT])
    assert _events(engine)["SEARCH_EXECUTED"]["query_text"] == REQUEST_TEXT


def test_missing_request_text_blocks_before_jev_and_search(client_for):
    """현재 동작: request_text가 비면(예: 제목·설명 수정으로 비워짐) 게이트가 409로 막고 Jev·검색을 부르지 않음."""
    make, engine, item_id, session_id = client_for
    with Session(engine) as s, s.begin():
        s.get(ActionItem, item_id).request_text = None
    router = RecordingRouter(EA)
    client, _ = make(router)
    r = _post(client, item_id, session_id)
    assert r.status_code == 409 and r.json()["error"]["details"]["reason"] == "AUTO_SEARCH_BLOCKED"
    assert "REQUEST_TEXT_MISSING" in [f["code"] for f in r.json()["error"]["details"]["findings"]]
    assert router.queries == [] and _events(engine) == {}
