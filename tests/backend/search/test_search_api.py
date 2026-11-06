"""Search API in isolation: fail-closed default, contract errors, contract-only response fields.

The router is mounted on a private FastAPI app (it is NOT registered in app.main). DB session, Action Item
reader, ACL provider, corpus, page source and Audit Trail recorder are replaced by test doubles; no DB is used.
"""

from types import SimpleNamespace
import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
import pytest

from app.api import errors
from app.api.deps import get_db
from app.api import search as search_api
from app.search.service import SearchRuntime, SearchService
from rag_service.corpus import CorpusUnavailable
from rag_service.hits import AclRetriever
from rag_step2.corpus import Corpus, CorpusChunk, CorpusDocument, DocRef

SESSION = uuid.uuid4()
HEADERS = {"X-Actor-Id": "tester", "X-Actor-Role": "ASSIGNEE"}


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
    def __init__(self, error=None):
        self.error = error

    def get(self):
        if self.error:
            raise self.error
        return RETRIEVER, None


def item(status="ASSIGNED", session=SESSION, change="CHG-2507"):
    return SimpleNamespace(id=uuid.uuid4(), audit_session_id=session, status=status,
                           product_code=None, lot_code=None, change_number=change)


def client(service=None):
    app = FastAPI()
    errors.install(app)
    app.include_router(search_api.router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: object()  # no DB in these tests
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

def test_default_service_blocks_with_explicit_503_not_empty_results():
    it = item()
    r = client().post("/api/v1/search", json=body(it), headers=HEADERS)
    assert r.status_code == 503
    err = r.json()["error"]
    assert err["code"] == "SEARCH_UNAVAILABLE" and err["details"] == {"reason": "ACL_NOT_CONFIGURED"}
    assert "hits" not in r.json()


def test_fail_closed_happens_before_any_action_item_read():
    reads = []
    svc = SearchService(acl=None, runtime=None, reader=lambda s, i: reads.append(i))
    r = client(svc).post("/api/v1/search", json=body(item()), headers=HEADERS)
    assert r.status_code == 503 and reads == []


def test_missing_runtime_is_a_separate_explicit_503():
    it = item()
    svc = SearchService(acl=lambda s, a, i: set(), runtime=None, reader=lambda s, i: it)
    r = client(svc).post("/api/v1/search", json=body(it), headers=HEADERS)
    assert r.status_code == 503 and r.json()["error"]["details"]["reason"] == "SEARCH_NOT_CONFIGURED"


def test_router_is_not_registered_in_the_app():
    from app.main import ROUTERS
    assert search_api.router not in ROUTERS


# ---------- request validation ----------

@pytest.mark.parametrize("extra", [{"top_k": 0}, {"top_k": 6}, {"product_code": "P-01"},
                                   {"relevance_score": 1}, {"query_text": "   "}])
def test_invalid_requests_are_422(extra):
    it = item()
    r = client(service(it)).post("/api/v1/search", json=body(it, **extra), headers=HEADERS)
    assert r.status_code == 422


def test_missing_actor_headers_are_rejected():
    it = item()
    assert client(service(it)).post("/api/v1/search", json=body(it)).status_code == 403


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
