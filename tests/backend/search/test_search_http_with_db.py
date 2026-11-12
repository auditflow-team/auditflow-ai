"""POST /api/v1/search through the REAL app (app.main.create_app) and a migrated test DB (TEST_DATABASE_URL).

Real: routers, get_db, the common get_actor (people registry, #88), the search ACL, the Action Item read and the
SEARCH_EXECUTED Audit Trail record (committed by TransactionalRoute). Only the search runtime is replaced by an
in-memory corpus/page source (no BGE-M3 here; the real runtime is covered by test_search_runtime*.py).
"""

from datetime import date
from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient
import numpy as np
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import search as search_api
from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Document
from app.governance.acl import search_allowed_document_ids
from app.main import create_app
from app.search.service import SearchRuntime, SearchService
from rag_service.hits import AclRetriever
from rag_step2.corpus import Corpus, CorpusChunk, CorpusDocument, DocRef
from support_people import test_assignment, test_auditor  # ASSIGNED부터 담당자·책임자 필수, 감사 요청은 감사관 필수 (신예림, contracts §3.1)

CLASSES = ("AUDIT_DISCLOSABLE", "RESTRICTED", "INTERNAL_ONLY")
TEXT = {c: f"밸리데이션 보고서 {c} 원문\n" for c in CLASSES}


@pytest.fixture
def world(api_people):
    engine = api_people  # migrated test DB with the demo people + demo-user / demo-limited / admin-1
    docs = {}
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-06")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="VR", source="LLM", status="ASSIGNED",
                          **test_assignment(s))
        s.add(item)
        for c in CLASSES:
            doc_id = uuid.uuid4()
            s.add(Document(
                id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"VR-{doc_id.hex[:6]}", version="v1.0",
                sha256=doc_id.hex * 2, title=f"보고서 {c}", document_type="Validation", approval_status="APPROVED",
                effective_from=date(2025, 8, 1), owner_department="QA", disclosure_class=c, raw_metadata={},
            ))  # fmt: skip
            docs[c] = CorpusDocument(DocRef(doc_id, "v1.0", doc_id.hex * 2), f"DOC-{doc_id.hex[:6]}", f"보고서 {c}",
                                     None, None, None)
        s.flush()
        item_id, session_id = item.id, sess.id
    chunks = tuple(CorpusChunk(docs[c], 0, 1, 1, None, TEXT[c], TEXT[c]) for c in CLASSES)
    corpus = Corpus("operational", "structure-v1-800", "tag", chunks, np.eye(3, dtype=np.float32))
    retriever = AclRetriever(corpus, lambda q: np.array([.6, .7, .38], dtype=np.float32))
    calls = []
    cache = SimpleNamespace(get=lambda: calls.append("corpus") or (retriever, None))
    pages = {docs[c].ref: [SimpleNamespace(page=1, text=TEXT[c])] for c in CLASSES}
    app = create_app()  # a fresh instance of the real app: overrides never touch app.main.app
    app.dependency_overrides[search_api.get_search_service] = lambda: SearchService(
        acl=search_allowed_document_ids, runtime=SearchRuntime(cache, pages.get))
    return SimpleNamespace(engine=engine, client=TestClient(app), item_id=item_id, session_id=session_id, docs=docs,
                           calls=calls)


def post(w, actor_id=None, role="ASSIGNEE", **body):
    headers = {"X-Actor-Id": actor_id, "X-Actor-Role": role} if actor_id else {}
    return w.client.post("/api/v1/search", headers=headers, json={
        "audit_session_id": str(w.session_id), "action_item_id": str(w.item_id), "query_text": "밸리데이션 보고서"} | body)


def events(engine, event_type):
    with Session(engine) as s:
        return list(s.scalars(select(AuditEvent).where(AuditEvent.event_type == event_type)))


def test_registered_person_gets_top_hits_with_docref_page_snippet_and_the_search_is_recorded(world):
    r = post(world, "val-1")
    assert r.status_code == 200
    hits = r.json()["hits"]
    assert {h["document"]["document_id"] for h in hits} == {str(d.ref.document_id) for d in world.docs.values()}
    for h in hits:
        assert set(h) == {"document", "title", "snippet", "page", "relevance_score", "rank"}
        assert h["document"]["version"] == "v1.0" and len(h["document"]["sha256"]) == 64 and h["page"] == 1 and h["snippet"]
    (event,) = events(world.engine, "SEARCH_EXECUTED")
    assert event.actor_id == "val-1" and event.entity_id == str(world.item_id)


def test_former_restricted_person_now_searches_every_document(world):
    """2026-11-12: 사람별 열람 권한표 삭제 — 사내 직원은 제한·내부 문서까지 검색 (외부 공개는 Release Gate가 따로)."""
    r = post(world, "demo-limited")
    assert r.status_code == 200
    assert {h["document"]["document_id"] for h in r.json()["hits"]} == {str(d.ref.document_id) for d in world.docs.values()}


def test_admin_cannot_search(world):
    r = post(world, "admin-1", "ADMIN")
    assert r.status_code == 403


@pytest.mark.parametrize("actor_id,role,reason", [("nobody", "ASSIGNEE", "NOT_REGISTERED"),
                                                  ("val-1", "QA", "ROLE_NOT_REGISTERED")])
def test_the_common_actor_check_rejects_before_any_search(world, actor_id, role, reason):
    r = post(world, actor_id, role)
    assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": reason}
    assert world.calls == [] and events(world.engine, "SEARCH_EXECUTED") == []
    assert [e.payload["reason"] for e in events(world.engine, "ACCESS_DENIED")] == [reason]


def test_missing_actor_headers_are_403_no_actor(world):
    r = post(world)
    assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "NO_ACTOR"} and world.calls == []


def test_a_registered_person_without_a_search_grant_is_403_not_empty(world):
    r = post(world, "admin-1", "ADMIN")  # registered (passes get_actor) but has no search grant
    assert r.status_code == 403 and r.json()["error"]["code"] == "ACCESS_DENIED" and "hits" not in r.json()
    assert world.calls == [] and events(world.engine, "SEARCH_EXECUTED") == []


def test_unknown_action_item_is_404_for_a_registered_person(world):
    r = post(world, "val-1", action_item_id=str(uuid.uuid4()))
    assert r.status_code == 404 and world.calls == []


def test_without_a_runtime_the_real_app_answers_503_search_not_configured(world, monkeypatch):
    world.client.app.dependency_overrides.clear()  # the real get_search_service; no SEARCH_* settings in tests
    monkeypatch.delenv("SEARCH_CORPUS_MODEL_TAG", raising=False)
    from app.search import runtime as rt
    rt.reset_search_runtime()
    try:
        r = post(world, "val-1")
        assert r.status_code == 503 and r.json()["error"]["details"] == {"reason": "SEARCH_NOT_CONFIGURED"}
    finally:
        rt.reset_search_runtime()
