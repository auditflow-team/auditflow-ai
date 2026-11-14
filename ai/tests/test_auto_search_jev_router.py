"""/auto-search 경로의 실제 Jev 라우터(rag_service.router.JevRouter) 입력 확인 — httpx2.MockTransport만 사용 (실제 네트워크·API 키 없음).

EvidenceService(자동 검색) → AnswerService → JevRouter.route(질문) 순서에서, Jev HTTP 요청의 질문(state)이 저장된 request_text인지,
SDK 없음·전송 정책 거부·API 실패 때 DOCUMENT_SEARCH로 떨어지는지 확인합니다. 검색(B0)·DB는 대역 — DB 경로는
tests/backend/search/test_auto_search_jev_with_db.py가 확인합니다. 필요 의존성: typesafe-sdk (ai/requirements-routing.txt, CI python-ai).
"""

import json
import sys
import uuid
from types import SimpleNamespace

import httpx2
import pytest

from app.governance.audit_trail import ActorContext
from app.search.answer_service import AnswerService
from app.search.evidence_service import AutoSearchBlocked, EvidenceService
from app.search.service import SearchContext, SearchResult
from rag_service import router as RT
from rag_service.external_policy import ExternalTransferPolicy
from rag_step2.scope import Scope

KEY = "jev-test-key-not-real"
ALLOW = ExternalTransferPolicy("synthetic_only")
REQUEST_TEXT = "CHG-2507 변경 승인일을 알려주세요."
RAW_TITLE = "변경 승인 기록"  # 화면 제목 — Jev로 가면 안 됨
ACTOR = ActorContext("demo-user", "ASSIGNEE", "QA")


def jev(label="EVIDENCE_ANSWER"):
    return {"model": "jev-1.14.0", "usage": {"input_tokens": 880, "output_tokens": 40},
            "answers": {"route": {"type": "choice", "choice": label, "confidence": 0.93, "probabilities": {label: 0.93}}}}


class StubSearch:
    """[TEST ONLY] SearchService 대역: 접근 확인은 통과시키고, 검색 질의를 기록하고, Top 5 없음."""

    def __init__(self, item):
        self.item, self.queries = item, []
        self.runtime = SimpleNamespace(corpus_cache=SimpleNamespace(get=lambda: (None, None)), page_source=None)

    def check_access(self, session, actor, action_item_id, audit_session_id):
        return self.item

    def search_with_context(self, session, actor, query):
        self.queries.append(query.query_text)
        return SearchContext(SearchResult(self.item.id, []), Scope(None, None, "CHG-2507"), frozenset(), None)


def _item(request_text=REQUEST_TEXT):
    return SimpleNamespace(id=uuid.uuid4(), title=RAW_TITLE, description="", status="ASSIGNED", evidence_type_codes=["CHANGE_CONTROL"],
                           product_code=None, lot_code=None, change_number="CHG-2507", request_text=request_text)


def _run(handler, policy=ALLOW, key=KEY, item=None):
    calls = []

    def h(request):
        calls.append(json.loads(request.content))
        return handler(request)

    router = RT.JevRouter(key, policy, transport=httpx2.MockTransport(h))
    search = StubSearch(item or _item())
    answers = AnswerService(search, router, None, True, recorder=lambda *a, **k: None)
    result = EvidenceService(answers).run(None, ACTOR, search.item.id, uuid.uuid4())
    return result, calls, search


@pytest.mark.parametrize("label", ["EVIDENCE_ANSWER", "DOCUMENT_SEARCH"])
def test_jev_http_request_carries_the_stored_request_text(label):
    result, calls, search = _run(lambda r: httpx2.Response(200, json=jev(label)))
    assert len(calls) == 1 and calls[0]["state"] == REQUEST_TEXT  # Jev 질문 = request_text (제목·원문 아님)
    assert RAW_TITLE not in json.dumps(calls[0], ensure_ascii=False)
    assert search.queries == [REQUEST_TEXT] and result.request_text == REQUEST_TEXT  # B0 질의도 같은 문장
    decision, answer = result.answer.route, result.answer.answer
    assert (decision.route, decision.source) == (label, "jev")
    # EA: Top 5가 없으므로 근거 없음 / DS: 답변 요청 안 함
    assert answer.status == ("NO_EVIDENCE" if label == "EVIDENCE_ANSWER" else "NOT_REQUESTED")


@pytest.mark.parametrize("handler, reason", [
    (lambda r: httpx2.Response(500, json={"error": "boom"}), "API_ERROR:500"),
    (lambda r: httpx2.Response(429, json={"error": "rate"}), "API_ERROR:429"),
    (lambda r: (_ for _ in ()).throw(httpx2.ReadTimeout("slow")), "TIMEOUT"),
    (lambda r: (_ for _ in ()).throw(httpx2.ConnectError("down")), "CONNECTION_ERROR"),
])
def test_jev_api_failure_falls_back_to_document_search(handler, reason):
    result, calls, search = _run(handler)
    assert len(calls) == 1 and calls[0]["state"] == REQUEST_TEXT
    decision = result.answer.route
    assert (decision.route, decision.source) == ("DOCUMENT_SEARCH", "fallback") and decision.reason.startswith(reason)
    assert result.answer.answer.status == "NOT_REQUESTED" and search.queries == [REQUEST_TEXT]  # 검색 결과는 그대로


@pytest.mark.parametrize("policy, key, reason", [
    (ExternalTransferPolicy("deny"), KEY, "TRANSFER_NOT_ALLOWED"),
    (ALLOW, None, "NOT_CONFIGURED"),
])
def test_disabled_router_never_calls_jev(policy, key, reason):
    result, calls, _ = _run(lambda r: httpx2.Response(200, json=jev()), policy=policy, key=key)
    assert calls == [] and (result.answer.route.source, result.answer.route.reason) == ("disabled", reason)


def test_missing_sdk_disables_jev_without_a_call(monkeypatch):
    monkeypatch.setitem(sys.modules, "typesafe_sdk", None)  # import typesafe_sdk → ImportError
    result, calls, search = _run(lambda r: httpx2.Response(200, json=jev()))
    assert calls == [] and (result.answer.route.route, result.answer.route.source, result.answer.route.reason) == (
        "DOCUMENT_SEARCH", "disabled", "SDK_NOT_INSTALLED")
    assert search.queries == [REQUEST_TEXT]  # Top 5 검색은 그대로


def test_missing_request_text_is_blocked_before_jev():
    with pytest.raises(AutoSearchBlocked):
        _run(lambda r: httpx2.Response(200, json=jev()), item=_item(None))
