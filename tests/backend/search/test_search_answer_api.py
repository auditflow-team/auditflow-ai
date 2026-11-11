"""POST /api/v1/search/answer (PROPOSED, contracts §5-J) in isolation — no DB, no network, no API key.

The search part is the real ``SearchService`` with the same test doubles as test_search_api.py (ACL, reader,
recorder, in-memory corpus/pages). The router is a fake; the answer generator is the real ``AnswerGenerator`` over an
``httpx.MockTransport`` (OpenAI wire format). Checks: same Top5 as /search, ACL/state errors stop before any
external call, scope/Top5 limits on evidence and citations, fallbacks, response schema, /search unchanged.
"""

import json
import re
from types import SimpleNamespace
import uuid

from fastapi import FastAPI, Header
from fastapi.testclient import TestClient
import httpx
import numpy as np
import pytest

from app.api import errors
from app.api import search as search_api
from app.api.deps import get_actor, get_db
from app.api.errors import ApiError
from app.governance.acl import AclDenied
from app.governance.audit_trail import ActorContext
from app.search.answer_service import AnswerService
from app.search.service import SearchRuntime, SearchService
from rag_service.answer import AnswerGenerator, GroundedAnswer, Citation, Claim
from rag_service.external_policy import ExternalTransferPolicy
from rag_service.hits import AclRetriever
from rag_service.router import RouteDecision
from rag_step2.corpus import Corpus, CorpusChunk, CorpusDocument, DocRef

SESSION = uuid.uuid4()
HEADERS = {"X-Actor-Id": "tester", "X-Actor-Role": "ASSIGNEE"}
FACT = "변경 승인일 2025-07-18 적용 가능일 2025-08-04"


def doc(key, change):
    return CorpusDocument(DocRef(uuid.uuid5(uuid.NAMESPACE_URL, key), "v1.0", key[-1] * 64), key, f"제목 {key}",
                          None, None, change)


A, B, C = doc("DOC-00a", "CHG-2507"), doc("DOC-00b", "CHG-2508"), doc("DOC-00c", "CHG-2507")
PAGES = {A.ref: [SimpleNamespace(page=1, text="1. 개요\n\nCHG-2507 변경 승인 기록\n"),
                 SimpleNamespace(page=2, text=f"2. 일정\n\n{FACT}\n")],
         B.ref: [SimpleNamespace(page=1, text="CHG-2508 변경 승인일 2025-09-01\n")],
         C.ref: [SimpleNamespace(page=1, text="CHG-2507 비공개 변경 승인 메모 2025-07-01\n")]}
CORPUS = Corpus("operational", "structure-v1-800", "tag", (
    CorpusChunk(A, 0, 1, 1, "1. 개요", PAGES[A.ref][0].text, "CHG-2507 변경 승인 기록"),
    CorpusChunk(A, 1, 2, 2, "2. 일정", PAGES[A.ref][1].text, "변경 승인일 적용 가능일"),
    CorpusChunk(B, 0, 1, 1, None, PAGES[B.ref][0].text, "CHG-2508 변경 승인일"),
    CorpusChunk(C, 0, 1, 1, None, PAGES[C.ref][0].text, "CHG-2507 비공개 변경 승인 메모")), np.eye(4, dtype=np.float32))
RETRIEVER = AclRetriever(CORPUS, lambda q: np.ones(4, dtype=np.float32) / 2)
ALLOW_AB = lambda s, a, i: {A.ref.document_id, B.ref.document_id}  # noqa: E731  (C hidden by ACL)
POLICY = ExternalTransferPolicy("synthetic_only")


class Cache:
    def get(self):
        return RETRIEVER, None


class FakeRouter:
    def __init__(self, route="EVIDENCE_ANSWER", source="jev", reason=None):
        self.decision, self.calls = RouteDecision(route, source, reason, 0.9, None, "jev-1.14.0", 1.0), []

    def route(self, query):
        self.calls.append(query)
        return self.decision


def item(status="ASSIGNED", change="CHG-2507"):
    return SimpleNamespace(id=uuid.uuid4(), audit_session_id=SESSION, status=status, product_code=None, lot_code=None,
                           change_number=change)


def header_actor(x_actor_id: str | None = Header(default=None), x_actor_role: str | None = Header(default=None)):
    """[TEST ONLY] same stand-in as test_search_api.header_actor (no DB people registry)."""
    if not x_actor_id or not x_actor_role:
        raise ApiError(403, "ACCESS_DENIED", "요청 주체가 없습니다")
    return ActorContext(x_actor_id, x_actor_role, None)


def search_service(it, acl=ALLOW_AB, recorded=None):
    rec = recorded if recorded is not None else []
    return SearchService(acl=acl, runtime=SearchRuntime(Cache(), PAGES.get),
                         reader=lambda s, i: it if i == it.id else None,
                         recorder=lambda s, actor, i, q, scope, hits: rec.append((q.query_text, scope, hits)))


def openai_generator(content=None, calls=None):
    def handler(request):
        body = json.loads(request.content)
        if calls is not None:
            calls.append(body)
        ids = body["response_format"]["json_schema"]["schema"]["properties"]["claims"]["items"]["properties"][
            "evidence_id"]["enum"]
        blocks = dict(re.findall(r"\[(E\d+)\] (.*?)(?=\n\[E\d+\] |\Z)", body["messages"][1]["content"], re.S))
        eid = next((i for i in ids if "적용 가능일" in blocks.get(i, "")), ids[0])
        raw = content if content is not None else {"answer_status": "ANSWERED", "claims": [
            {"statement": "변경 승인일은 2025-07-18이고 적용 가능일은 2025-08-04입니다.", "evidence_id": eid,
             "quote": FACT}]}
        return httpx.Response(200, json={
            "id": "c", "object": "chat.completion", "created": 0, "model": "gpt-4o-mini-2024-07-18",
            "choices": [{"index": 0, "finish_reason": "stop", "logprobs": None,
                         "message": {"role": "assistant", "content": json.dumps(raw, ensure_ascii=False),
                                     "refusal": None}}],
            "usage": {"prompt_tokens": 500, "completion_tokens": 60, "total_tokens": 560}})
    return AnswerGenerator("sk-test", POLICY, http_client=httpx.Client(transport=httpx.MockTransport(handler)))


def client(search=None, answer=None):
    app = FastAPI()
    errors.install(app)
    app.include_router(search_api.router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: object()
    app.dependency_overrides[get_actor] = header_actor
    if search is not None:
        app.dependency_overrides[search_api.get_search_service] = lambda: search
    if answer is not None:
        app.dependency_overrides[search_api.get_answer_service] = lambda: answer
    return TestClient(app)


def body(it, **kw):
    return {"audit_session_id": str(it.audit_session_id), "action_item_id": str(it.id),
            "query_text": "CHG-2507 변경 승인일과 적용 가능일 알려줘"} | kw


KEYS = {"action_item_id", "route", "route_source", "hits", "answer_status", "answer_reason", "grounded_answer",
        "claims", "citations", "notice"}


def test_document_search_returns_the_same_top5_as_search_and_no_answer():
    it, rec = item(), []
    svc = search_service(it, recorded=rec)
    plain = client(search=svc).post("/api/v1/search", json=body(it), headers=HEADERS).json()
    router = FakeRouter("DOCUMENT_SEARCH")
    r = client(answer=AnswerService(svc, router, openai_generator())).post("/api/v1/search/answer", json=body(it),
                                                                         headers=HEADERS)
    assert r.status_code == 200
    data = r.json()
    assert set(data) == KEYS and data["route"] == "DOCUMENT_SEARCH" and data["answer_status"] == "NOT_REQUESTED"
    assert data["hits"] == plain["hits"] and data["grounded_answer"] is None and data["citations"] == []
    assert len(rec) == 2 and rec[0][0] == rec[1][0]  # SEARCH_EXECUTED recorded for both, same query
    assert router.calls == [body(it)["query_text"]]


def test_evidence_answer_cites_top5_document_and_page():
    it, calls = item(), []
    r = client(answer=AnswerService(search_service(it), FakeRouter(), openai_generator(calls=calls))).post(
        "/api/v1/search/answer", json=body(it), headers=HEADERS)
    data = r.json()
    assert data["route"] == "EVIDENCE_ANSWER" and data["answer_status"] == "ANSWERED" and data["answer_reason"] is None
    (c,) = data["citations"]
    assert c["document"] == {"document_id": str(A.ref.document_id), "version": "v1.0", "sha256": "a" * 64}
    assert c["page"] == 2 and c["section_path"] == "2. 일정" and c["quote"] == FACT
    assert data["claims"] == [{"statement": "변경 승인일은 2025-07-18이고 적용 가능일은 2025-08-04입니다.",
                               "citation_id": c["citation_id"]}]
    assert c["document"] in [h["document"] for h in data["hits"]]
    sent = calls[0]["messages"][1]["content"]
    assert "CHG-2508" not in sent and "비공개" not in sent  # out-of-scope B and ACL-hidden C never sent out


@pytest.mark.parametrize("acl, status, code", [
    (lambda s, a, i: (_ for _ in ()).throw(AclDenied("unknown actor")), 403, "ACCESS_DENIED"),
])
def test_acl_denied_stops_before_router_and_generator(acl, status, code):
    it, router, calls = item(), FakeRouter(), []
    r = client(answer=AnswerService(search_service(it, acl=acl), router, openai_generator(calls=calls))).post(
        "/api/v1/search/answer", json=body(it), headers=HEADERS)
    assert r.status_code == status and r.json()["error"]["code"] == code
    assert router.calls == [] and calls == []  # the question never left the server


@pytest.mark.parametrize("make, status", [
    (lambda it: body(it, action_item_id=str(uuid.uuid4())), 404),
    (lambda it: body(it, query_text="   "), 422),
])
def test_contract_errors_stop_before_router(make, status):
    it, router = item(), FakeRouter()
    r = client(answer=AnswerService(search_service(it), router, openai_generator())).post(
        "/api/v1/search/answer", json=make(it), headers=HEADERS)
    assert r.status_code == status and router.calls == []


def test_non_searchable_state_is_409_and_nothing_is_sent():
    it, router = item(status="QA_REVIEW"), FakeRouter()
    r = client(answer=AnswerService(search_service(it), router, openai_generator())).post(
        "/api/v1/search/answer", json=body(it), headers=HEADERS)
    assert r.status_code == 409 and router.calls == []


def test_acl_allowing_nothing_gives_no_evidence_without_generator_call():
    it, calls = item(), []
    r = client(answer=AnswerService(search_service(it, acl=lambda s, a, i: set()), FakeRouter(),
                                    openai_generator(calls=calls))).post("/api/v1/search/answer", json=body(it),
                                                                         headers=HEADERS)
    data = r.json()
    assert data["hits"] == [] and (data["answer_status"], data["answer_reason"]) == ("NO_EVIDENCE", "NO_SEARCH_HITS")
    assert calls == []


def test_scope_is_kept_out_of_scope_document_never_cited():
    it = item(change="CHG-2508")  # scope B only
    r = client(answer=AnswerService(search_service(it), FakeRouter(), openai_generator(content={
        "answer_status": "NO_EVIDENCE", "claims": []}))).post("/api/v1/search/answer", json=body(it), headers=HEADERS)
    data = r.json()
    assert {h["document"]["document_id"] for h in data["hits"]} == {str(B.ref.document_id)}
    assert data["answer_status"] == "NO_EVIDENCE"


def test_citation_outside_top5_is_rejected_even_if_a_generator_produced_it():
    it = item()

    class Rogue:
        def generate(self, q, ev):
            return GroundedAnswer("ANSWERED", None, (Claim("메모 2025-07-01", "C1"),),
                                  (Citation("C1", "E1", C.ref, "제목 DOC-00c", 1, None, "메모 2025-07-01"),))
    r = client(answer=AnswerService(search_service(it), FakeRouter(), Rogue())).post(
        "/api/v1/search/answer", json=body(it), headers=HEADERS)
    data = r.json()
    assert (data["answer_status"], data["answer_reason"]) == ("NO_EVIDENCE", "CITATION_OUTSIDE_TOP5")
    assert data["citations"] == [] and data["grounded_answer"] is None


def test_hallucinated_quote_is_withheld():
    it = item()
    bad = {"answer_status": "ANSWERED", "claims": [{"statement": "적용 가능일은 2025-08-05입니다.", "evidence_id": "E1",
                                                    "quote": "적용 가능일 2025-08-05"}]}
    r = client(answer=AnswerService(search_service(it), FakeRouter(), openai_generator(content=bad))).post(
        "/api/v1/search/answer", json=body(it), headers=HEADERS)
    data = r.json()
    assert data["answer_status"] == "NO_EVIDENCE" and data["answer_reason"] in ("QUOTE_NOT_IN_SOURCE",
                                                                                 "UNKNOWN_EVIDENCE_ID")
    assert data["hits"] and data["citations"] == []


@pytest.mark.parametrize("router, enabled, source, reason", [
    (FakeRouter("DOCUMENT_SEARCH", "fallback", "TIMEOUT"), True, "fallback", None),
    (FakeRouter(), False, "disabled", None),
    (None, True, "disabled", None),
])
def test_router_fallback_or_disabled_is_plain_document_search(router, enabled, source, reason):
    it, calls = item(), []
    r = client(answer=AnswerService(search_service(it), router, openai_generator(calls=calls), enabled=enabled)).post(
        "/api/v1/search/answer", json=body(it), headers=HEADERS)
    data = r.json()
    assert r.status_code == 200 and data["route"] == "DOCUMENT_SEARCH" and data["route_source"] == source
    assert data["answer_status"] == "NOT_REQUESTED" and calls == [] and data["hits"]
    if not enabled:
        assert router.calls == []


def test_answer_stage_failure_keeps_search_results():
    it = item()

    def broken(*a, **k):
        raise RuntimeError("page source down")
    r = client(answer=AnswerService(search_service(it), FakeRouter(), openai_generator(), evidence=broken)).post(
        "/api/v1/search/answer", json=body(it), headers=HEADERS)
    data = r.json()
    assert r.status_code == 200 and data["hits"] and data["answer_status"] == "UNAVAILABLE"
    assert data["answer_reason"] == "EVIDENCE_FAILED:RuntimeError"


def test_search_endpoint_contract_is_unchanged():
    it = item()
    data = client(search=search_service(it)).post("/api/v1/search", json=body(it), headers=HEADERS).json()
    assert set(data) == {"action_item_id", "hits"}
    assert set(data["hits"][0]) == {"document", "title", "snippet", "page", "relevance_score", "rank"}


def test_default_answer_service_is_disabled_without_configuration(monkeypatch):
    from app.search import answer_service as AS
    for name in ("EVIDENCE_ANSWER_ENABLED", "EXTERNAL_LLM_TRANSFER", "TYPESAFE_API_KEY", "OPENAI_API_KEY",
                 "EVIDENCE_ANSWER_OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    AS.reset_answer_parts()
    try:
        router_, generator, enabled = AS.get_answer_parts()
        assert enabled is False and router_.enabled is False
        assert router_.route("질문").source == "disabled"
    finally:
        AS.reset_answer_parts()


def test_in_scope_authorized_document_is_actually_cited():
    """Scoped Action Item (CHG-2508): the in-scope, ACL-allowed document B is the cited evidence; A (other change)
    and C (ACL-hidden) are neither cited nor sent to the answer model."""
    it, calls = item(change="CHG-2508"), []
    quote = "CHG-2508 변경 승인일 2025-09-01"
    raw = {"answer_status": "ANSWERED", "claims": [{"statement": "CHG-2508 변경 승인일은 2025-09-01입니다.",
                                                    "evidence_id": "E1", "quote": quote}]}
    r = client(answer=AnswerService(search_service(it), FakeRouter(), openai_generator(content=raw, calls=calls))).post(
        "/api/v1/search/answer", json=body(it, query_text="CHG-2508 변경 승인일 알려줘"), headers=HEADERS)
    data = r.json()
    assert data["answer_status"] == "ANSWERED", data["answer_reason"]
    (c,) = data["citations"]
    assert c["document"]["document_id"] == str(B.ref.document_id) and c["page"] == 1 and c["quote"] == quote
    assert {h["document"]["document_id"] for h in data["hits"]} == {str(B.ref.document_id)}
    sent = calls[0]["messages"][1]["content"]
    assert "CHG-2508" in sent and "CHG-2507 변경 승인 기록" not in sent and "비공개" not in sent


def test_answer_endpoint_never_changes_governance_state():
    """The answer path calls only the search reader/recorder: no evidence selection, QA, ticket or release writes."""
    it, rec = item(), []
    session_writes = []

    class Session:  # any write attempt through the DB session would be recorded here
        def __getattr__(self, name):
            session_writes.append(name)
            raise AssertionError(f"unexpected DB session use: {name}")
    app_client = client(answer=AnswerService(search_service(it, recorded=rec), FakeRouter(), openai_generator()))
    app_client.app.dependency_overrides[get_db] = lambda: Session()
    r = app_client.post("/api/v1/search/answer", json=body(it), headers=HEADERS)
    assert r.status_code == 200 and r.json()["answer_status"] == "ANSWERED"
    assert session_writes == [] and len(rec) == 1  # only SEARCH_EXECUTED (through the injected recorder)
