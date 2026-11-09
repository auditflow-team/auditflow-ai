"""Search service + the real search ACL (app.governance.acl, 신예림) + a real migrated test DB.

Needs TEST_DATABASE_URL (CI: throwaway pgvector service). Action Item, documents (disclosure classes) and the
SEARCH_EXECUTED Audit Trail records are real rows; only the corpus (chunks / vectors), the query encoder and the
page source are in-memory doubles because no document_chunks are loaded and BGE-M3 is not run here.
"""

from functools import partial
from types import SimpleNamespace
import uuid
from datetime import date

import numpy as np
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Document
from app.governance.acl import search_allowed_document_ids
from app.governance.audit_trail import ActorContext
from app.search.service import (SearchForbidden, SearchNotFound, SearchQuery, SearchRuntime, SearchService,
                                SearchValidationError)
from rag_service.hits import AclRetriever
from rag_step2.corpus import Corpus, CorpusChunk, CorpusDocument, DocRef
from support_people import test_assignment, test_auditor  # ASSIGNED부터 담당자·책임자 필수, 감사 요청은 감사관 필수 (신예림, contracts §3.1)

CLASSES = ("AUDIT_DISCLOSABLE", "RESTRICTED", "INTERNAL_ONLY")
TEXT = {c: f"밸리데이션 보고서 {c} 원문\n" for c in CLASSES}


@pytest.fixture
def world(migrated_db):
    with Session(migrated_db) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-06")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="VR", source="LLM",
                          status="ASSIGNED", **test_assignment(s))
        s.add(item)
        docs = {}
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
    pages = {docs[c].ref: [SimpleNamespace(page=1, text=TEXT[c])] for c in CLASSES}
    cache = SimpleNamespace(get=lambda: (retriever, None))
    return migrated_db, item_id, session_id, docs, SearchRuntime(cache, pages.get)


def _search(world, actor_id, acl=search_allowed_document_ids, item_id=None, session_id=None):
    engine, real_item_id, real_session_id, _, runtime = world
    query = SearchQuery(session_id or real_session_id, item_id or real_item_id, "밸리데이션 보고서")
    with Session(engine) as s, s.begin():
        result = SearchService(acl=acl, runtime=runtime).search(s, ActorContext(actor_id, "ASSIGNEE", "VALIDATION"),
                                                                query)
    return result


def _search_events(engine):
    with Session(engine) as s:
        return list(s.scalars(select(AuditEvent).where(AuditEvent.event_type == "SEARCH_EXECUTED")))


def _ids(hits):
    return {h.document.document_id for h in hits}


def test_full_user_sees_every_granted_class(world):
    engine, _, _, docs, _ = world
    assert _ids(_search(world, "demo-user").hits) == {d.ref.document_id for d in docs.values()}


def test_limited_user_sees_only_audit_disclosable_and_the_audit_record_matches(world):
    engine, _, _, docs, _ = world
    hits = _search(world, "demo-limited").hits
    assert [h.document for h in hits] == [docs["AUDIT_DISCLOSABLE"].ref]
    assert {h.title for h in hits} == {"보고서 AUDIT_DISCLOSABLE"}
    (event,) = _search_events(engine)
    assert event.actor_id == "demo-limited"
    assert [h["document_id"] for h in event.payload["hits"]] == [str(docs["AUDIT_DISCLOSABLE"].ref.document_id)]


@pytest.mark.parametrize("actor_id", ["tester", "", "DEMO-USER"])
def test_unregistered_actor_is_forbidden_and_nothing_is_recorded(world, actor_id):
    engine = world[0]
    with pytest.raises(SearchForbidden):
        _search(world, actor_id)
    assert _search_events(engine) == []


def test_registered_actor_with_no_allowed_class_gets_empty_hits(world):
    engine = world[0]
    acl = partial(search_allowed_document_ids, grants={"demo-user": frozenset()})
    assert _search(world, "demo-user", acl=acl).hits == []
    (event,) = _search_events(engine)
    assert event.payload["hits"] == []


@pytest.mark.parametrize("target", ["existing", "missing", "other_session"])
def test_unregistered_actor_cannot_tell_whether_the_action_item_exists(world, target):
    kw = {"missing": {"item_id": uuid.uuid4()}, "other_session": {"session_id": uuid.uuid4()}}.get(target, {})
    with pytest.raises(SearchForbidden) as denied:
        _search(world, "tester", **kw)
    with pytest.raises(SearchForbidden) as reference:
        _search(world, "tester")
    assert str(denied.value) == str(reference.value)
    assert _search_events(world[0]) == []


def test_registered_actor_still_gets_404_and_422_and_the_placeholder_is_never_added_to_the_session(world):
    engine, item_id, session_id, _, runtime = world
    service = SearchService(acl=search_allowed_document_ids, runtime=runtime)
    actor = ActorContext("demo-limited", "ASSIGNEE", "VALIDATION")
    with Session(engine) as s:  # no rollback-on-error block: anything added would still be pending here
        with pytest.raises(SearchNotFound):
            service.search(s, actor, SearchQuery(session_id, uuid.uuid4(), "밸리데이션 보고서"))
        assert not s.new and not s.dirty
        with pytest.raises(SearchValidationError):
            service.search(s, actor, SearchQuery(uuid.uuid4(), item_id, "밸리데이션 보고서"))
        assert not s.new and not s.dirty
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(ActionItem)) == 1
    assert _search_events(engine) == []
