"""Search API in isolation: fail-closed default, ACL handling, contract errors, contract-only response fields.

The router is mounted on a private FastAPI app (it is NOT registered in app.main). DB session, Action Item
reader, corpus, page source and Audit Trail recorder are replaced by test doubles; no DB is used. The ACL is a
test double except where the real ``search_allowed_document_ids`` denies before any DB read (unregistered actor).
The real ACL against a real DB is covered by test_search_acl_with_db.py.
"""

from types import SimpleNamespace
import uuid

from fastapi import FastAPI, Header
from fastapi.testclient import TestClient
import numpy as np
import pytest

from app.api import errors
from app.api.deps import get_actor, get_db
from app.api.errors import ApiError
from app.api import search as search_api
from app.governance.audit_trail import ActorContext
from app.governance.acl import AclDenied, search_allowed_document_ids
from app.search.service import SearchRuntime, SearchService
from rag_service.corpus import CorpusUnavailable
from rag_service.hits import AclRetriever
from rag_step2.corpus import Corpus, CorpusChunk, CorpusDocument, DocRef
from rag_step2.scope import Scope

SESSION = uuid.uuid4()
HEADERS = {"X-Actor-Id": "tester", "X-Actor-Role": "ASSIGNEE"}
# 2026-11-12 사람별 열람 권한표 삭제(ADR-014): 실제 ACL이 거부하는 사람 = ADMIN(문서 권한 없음). 미등록 사용자는 get_actor가 막음
DENIED = {"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"}


def doc(key, change):
    return CorpusDocument(DocRef(uuid.uuid5(uuid.NAMESPACE_URL, key), "v1.0", key[-1] * 64), key, f"제목 {key}",
                          None, None, change)


A, B = doc("DOC-00a", "CHG-2507"), doc("DOC-00b", "CHG-2508")
PAGES = {A.ref: [SimpleNamespace(page=1, text="CHG-2507 변경 승인 기록 원문\n")],
         B.ref: [SimpleNamespace(page=1, text="CHG-2508 변경 승인 원문\n")]}
CORPUS = Corpus("operational", "structure-v1-800", "tag", (
    CorpusChunk(A, 0, 1, 1, None, PAGES[A.ref][0].text, "CHG-2507 변경 승인 기록"),
    CorpusChunk(B, 0, 1, 1, None, PAGES[B.ref][0].text, "CHG-2508 변경 승인")), np.eye(2, dtype=np.float32))
RETRIEVER = AclRetriever(CORPUS, lambda q: np.array([.8, .6], dtype=np.float32))


class Cache:
    def __init__(self, error=None, calls=None):
        self.error, self.calls = error, calls

    def get(self):
        if self.calls is not None:
            self.calls.append("corpus")
        if self.error:
            raise self.error
        return RETRIEVER, None


def item(status="ASSIGNED", session=SESSION, change="CHG-2507"):
    return SimpleNamespace(id=uuid.uuid4(), audit_session_id=session, status=status,
                           product_code=None, lot_code=None, change_number=change)


def header_actor(x_actor_id: str | None = Header(default=None),
                 x_actor_role: str | None = Header(default=None)) -> ActorContext:
    """[TEST ONLY] Stand-in for ``get_actor``: these tests have no DB, so a people-registry ``get_actor`` cannot run.

    Reads only X-Actor-Id / X-Actor-Role (X-Actor-Department is ignored; department is None). Missing headers keep
    the existing 403 ACCESS_DENIED. Search authorization itself is still the ACL under test.
    """
    if not x_actor_id or not x_actor_role:
        raise ApiError(403, "ACCESS_DENIED", "요청 주체(X-Actor-Id, X-Actor-Role)가 없습니다")
    return ActorContext(x_actor_id, x_actor_role, None)


def client(service=None):
    """A private app per call: the overrides live on this app only and never reach ``app.main.app``."""
    app = FastAPI()
    errors.install(app)
    app.include_router(search_api.router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: object()  # no DB in these tests
    app.dependency_overrides[get_actor] = header_actor  # test-only actor (see header_actor)
    if service is not None:
        app.dependency_overrides[search_api.get_search_service] = lambda: service
    return TestClient(app)


def body(it, **kw):
    return {"audit_session_id": str(it.audit_session_id), "action_item_id": str(it.id),
            "query_text": "CHG-2507 변경 승인"} | kw


def service(it, acl=lambda s, a, i: {A.ref.document_id, B.ref.document_id}, cache=None, pages=PAGES.get,
            recorded=None):
    rec = recorded if recorded is not None else []
    return SearchService(acl=acl, runtime=SearchRuntime(cache or Cache(), pages),
                         reader=lambda s, i: it if i == it.id else None,
                         recorder=lambda s, actor, i, q, scope, hits: rec.append((q, scope, hits)))


# ---------- fail-closed ----------

def test_default_service_has_the_real_acl_but_blocks_with_explicit_503_until_runtime_is_wired():
    assert search_api.get_search_service().acl is search_allowed_document_ids
    it = item()
    r = client().post("/api/v1/search", json=body(it), headers=HEADERS)
    assert r.status_code == 503
    err = r.json()["error"]
    assert err["code"] == "SEARCH_UNAVAILABLE" and err["details"] == {"reason": "SEARCH_NOT_CONFIGURED"}
    assert "hits" not in r.json()


def test_missing_acl_blocks_before_any_action_item_read():
    reads = []
    svc = SearchService(acl=None, runtime=None, reader=lambda s, i: reads.append(i))
    r = client(svc).post("/api/v1/search", json=body(item()), headers=HEADERS)
    assert r.status_code == 503 and r.json()["error"]["details"]["reason"] == "ACL_NOT_CONFIGURED" and reads == []


def test_missing_runtime_is_a_separate_explicit_503():
    it = item()
    svc = SearchService(acl=lambda s, a, i: set(), runtime=None, reader=lambda s, i: it)
    r = client(svc).post("/api/v1/search", json=body(it), headers=HEADERS)
    assert r.status_code == 503 and r.json()["error"]["details"]["reason"] == "SEARCH_NOT_CONFIGURED"


def test_router_is_registered_in_the_app_with_the_common_actor_check():
    from app.main import ROUTERS, app as real_app
    assert search_api.router in ROUTERS
    assert set(real_app.openapi()["paths"]["/api/v1/search"]) == {"post"}  # served under the common /api/v1 prefix
    (route,) = [r for r in search_api.router.routes if r.path == "/search"]
    assert route.methods == {"POST"} and route.response_model is search_api.SearchResponseOut
    calls = {d.call for d in route.dependant.dependencies}
    assert {get_actor, get_db, search_api.get_search_service} <= calls  # common get_actor (people registry), not a copy


# ---------- request validation ----------

@pytest.mark.parametrize("extra", [{"top_k": 0}, {"top_k": 6}, {"product_code": "P-01"},
                                   {"relevance_score": 1}, {"query_text": "   "}])
def test_invalid_requests_are_422(extra):
    it = item()
    r = client(service(it)).post("/api/v1/search", json=body(it, **extra), headers=HEADERS)
    assert r.status_code == 422


def test_missing_actor_headers_are_rejected():
    it = item()
    for headers in ({}, {"X-Actor-Id": "val-1"}, {"X-Actor-Role": "ASSIGNEE"}):
        r = client(service(it)).post("/api/v1/search", json=body(it), headers=headers)
        assert r.status_code == 403 and r.json()["error"]["code"] == "ACCESS_DENIED"
    from app.main import app as real_app
    assert real_app.dependency_overrides == {}  # the test-only actor never leaks into the real app


# ---------- contract errors ----------

def test_unknown_action_item_is_404():
    it = item()
    r = client(service(it)).post("/api/v1/search", json=body(it, action_item_id=str(uuid.uuid4())), headers=HEADERS)
    assert r.status_code == 404


def test_other_audit_session_is_422():
    it = item()
    r = client(service(it)).post("/api/v1/search", json=body(it, audit_session_id=str(uuid.uuid4())), headers=HEADERS)
    assert r.status_code == 422


@pytest.mark.parametrize("status", ["DRAFT", "CONFIRMED", "SUBMITTED", "QA_REVIEW", "AUDIT_READY"])
def test_non_searchable_status_is_409(status):
    it = item(status=status)
    r = client(service(it)).post("/api/v1/search", json=body(it), headers=HEADERS)
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"


@pytest.mark.parametrize("error", [RuntimeError("encoder down"), CorpusUnavailable("empty")])
def test_search_failures_are_503_not_partial_results(error):
    it = item()
    r = client(service(it, cache=Cache(error))).post("/api/v1/search", json=body(it), headers=HEADERS)
    assert r.status_code == 503 and r.json()["error"]["details"]["reason"] == "SEARCH_FAILED"


def test_page_text_mismatch_is_503():
    it = item()
    broken = {A.ref: [SimpleNamespace(page=1, text="다시 파싱된 다른 원문\n")], B.ref: PAGES[B.ref]}
    r = client(service(it, pages=broken.get)).post("/api/v1/search", json=body(it), headers=HEADERS)
    assert r.status_code == 503 and r.json()["error"]["details"]["reason"] == "SEARCH_FAILED"


# ---------- success ----------

@pytest.mark.parametrize("status", ["ASSIGNED", "COLLECTING"])
def test_success_returns_contract_fields_only_and_records_search(status):
    it, recorded = item(status=status), []
    r = client(service(it, recorded=recorded)).post("/api/v1/search", json=body(it, top_k=5,
                                                    evidence_type_codes=["CHANGE_CONTROL"], department_codes=["QA"]),
                                                    headers=HEADERS)
    assert r.status_code == 200
    data = r.json()
    assert set(data) == {"action_item_id", "hits"} and data["action_item_id"] == str(it.id)
    assert [h["document"]["document_id"] for h in data["hits"]] == [str(A.ref.document_id)]  # B outside scope
    hit = data["hits"][0]
    assert set(hit) == {"document", "title", "snippet", "page", "relevance_score", "rank"}
    assert set(hit["document"]) == {"document_id", "version", "sha256"}
    assert hit["rank"] == 1 and hit["page"] == 1 and hit["snippet"] in PAGES[A.ref][0].text
    query, scope, hits = recorded[0]
    assert scope.change_number == "CHG-2507" and [h.document for h in hits] == [A.ref]


def test_implemented_acl_allowing_nothing_is_an_empty_result():
    it, recorded = item(), []
    r = client(service(it, acl=lambda s, a, i: set(), recorded=recorded)).post(
        "/api/v1/search", json=body(it), headers=HEADERS)
    assert r.status_code == 200 and r.json()["hits"] == [] and len(recorded) == 1


def test_acl_hides_documents_inside_scope():
    it = item(change=None)  # no scope restriction
    r = client(service(it, acl=lambda s, a, i: {B.ref.document_id})).post(
        "/api/v1/search", json=body(it), headers=HEADERS)
    assert [h["document"]["document_id"] for h in r.json()["hits"]] == [str(B.ref.document_id)]


# ---------- ACL ----------

def test_admin_is_403_with_the_real_acl_and_nothing_is_searched_or_recorded():
    it, recorded, calls = item(), [], []
    svc = service(it, acl=search_allowed_document_ids, cache=Cache(calls=calls), recorded=recorded)
    r = client(svc).post("/api/v1/search", json=body(it), headers=DENIED)  # ADMIN: no document access (contracts §1)
    assert r.status_code == 403 and r.json()["error"]["code"] == "ACCESS_DENIED"
    assert "hits" not in r.json() and calls == [] and recorded == []


def test_acl_denied_is_403_not_an_empty_result():
    def deny(s, a, i):
        raise AclDenied("검색 권한이 등록되지 않은 사용자입니다")
    it = item()
    r = client(service(it, acl=deny)).post("/api/v1/search", json=body(it), headers=HEADERS)
    assert r.status_code == 403 and r.json()["error"]["code"] == "ACCESS_DENIED" and "hits" not in r.json()


def test_registered_actor_with_no_allowed_document_gets_empty_hits_without_touching_the_corpus():
    it, recorded, calls = item(), [], []
    r = client(service(it, acl=lambda s, a, i: frozenset(), cache=Cache(calls=calls), recorded=recorded)).post(
        "/api/v1/search", json=body(it), headers=HEADERS)
    assert r.status_code == 200 and r.json() == {"action_item_id": str(it.id), "hits": []}
    assert calls == [] and len(recorded) == 1 and recorded[0][2] == []


def test_acl_is_decided_before_the_corpus_is_read():
    it, calls = item(), []

    def acl(s, a, i):
        calls.append("acl")
        return frozenset({A.ref.document_id})
    client(service(it, acl=acl, cache=Cache(calls=calls))).post("/api/v1/search", json=body(it), headers=HEADERS)
    assert calls == ["acl", "corpus"]


def test_acl_receives_the_request_actor_and_the_action_item():
    it, seen = item(), []
    acl = lambda s, a, i: seen.append((a.actor_id, a.role, a.department_code, i.id)) or frozenset()  # noqa: E731
    client(service(it, acl=acl)).post(
        "/api/v1/search", json=body(it),
        headers={"X-Actor-Id": "demo-limited", "X-Actor-Role": "ASSIGNEE", "X-Actor-Department": "QA"})
    assert seen == [("demo-limited", "ASSIGNEE", None, it.id)]  # header department is not used


def _boom(s, a, i):
    raise RuntimeError("db down")


@pytest.mark.parametrize("acl", [_boom, lambda s, a, i: [A.ref.document_id],
                                 lambda s, a, i: {str(A.ref.document_id)}, lambda s, a, i: None])
def test_acl_failure_or_wrong_shape_is_503_not_a_guessed_scope(acl):
    it, calls = item(), []
    r = client(service(it, acl=acl, cache=Cache(calls=calls))).post("/api/v1/search", json=body(it), headers=HEADERS)
    assert r.status_code == 503 and r.json()["error"]["details"]["reason"] == "ACL_FAILED" and calls == []


def test_unauthorized_best_match_leaks_no_id_title_text_or_score():
    it, recorded = item(change=None), []  # no scope restriction; A is the best match for the query
    r = client(service(it, acl=lambda s, a, i: frozenset({B.ref.document_id}), recorded=recorded)).post(
        "/api/v1/search", json=body(it, query_text="CHG-2507 변경 승인 기록"), headers=HEADERS)
    assert r.status_code == 200
    for leak in (str(A.ref.document_id), A.ref.sha256, A.title, "CHG-2507 변경 승인 기록"):
        assert leak not in r.text
    assert [h["document"]["document_id"] for h in r.json()["hits"]] == [str(B.ref.document_id)]
    assert [h.document for h in recorded[0][2]] == [B.ref]  # Audit Trail payload holds allowed DocRefs only


@pytest.mark.parametrize("mode", ["bm25", "dense"])
def test_bm25_and_dense_candidates_are_masked_before_ranking(mode):
    ranked = RETRIEVER.with_acl({B.ref.document_id}).rank_chunks("CHG-2507 변경 승인 기록", mode,
                                                                 Scope(None, None, None), 50)
    assert ranked and {CORPUS.chunks[p].document.ref for p, _ in ranked} == {B.ref}


# ---------- no Action Item existence oracle for denied actors ----------

@pytest.mark.parametrize("case", ["existing", "missing", "other_session", "not_searchable"])
def test_denied_actor_gets_the_same_403_whether_or_not_the_action_item_exists(case):
    it = item(status="DRAFT") if case == "not_searchable" else item()
    kw = {"missing": {"action_item_id": str(uuid.uuid4())},
          "other_session": {"audit_session_id": str(uuid.uuid4())}}.get(case, {})
    reference = client(service(item(), acl=search_allowed_document_ids)).post(
        "/api/v1/search", json=body(item()), headers=DENIED)
    r = client(service(it, acl=search_allowed_document_ids)).post("/api/v1/search", json=body(it, **kw),
                                                                   headers=DENIED)
    strip = lambda resp: {k: v for k, v in resp.json()["error"].items() if k != "request_id"}  # request_id is per request
    assert r.status_code == reference.status_code == 403 and set(r.json()) == {"error"}
    assert strip(r) == strip(reference)  # same code, message and details in every case


def test_acl_decides_on_a_placeholder_when_the_action_item_is_missing_then_404_for_allowed_actors():
    it, seen = item(), []
    missing = uuid.uuid4()
    r = client(service(it, acl=lambda s, a, i: seen.append(i) or frozenset())).post(
        "/api/v1/search", json=body(it, action_item_id=str(missing)), headers=HEADERS)
    assert r.status_code == 404
    (placeholder,) = seen
    assert placeholder.id == missing and placeholder.audit_session_id == it.audit_session_id
    assert placeholder.status is None  # not a real row: never passes any status check
