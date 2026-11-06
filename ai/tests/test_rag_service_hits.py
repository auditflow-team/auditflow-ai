"""Search API hit assembly: ACL mask before ranking, verbatim page snippets, consistency checks (no DB, no model)."""

from dataclasses import replace
from types import SimpleNamespace
import uuid

import numpy as np
import pytest

from rag_step2.corpus import Corpus, CorpusChunk, CorpusDocument, DocRef
from rag_step2.scope import UNRESTRICTED, Scope
from rag_service.hits import AclRetriever, HitInconsistency, locate_page_snippet, search_hits, validate_hits


def doc(key, change="CHG-2507"):
    return CorpusDocument(DocRef(uuid.uuid5(uuid.NAMESPACE_URL, key), "v1.0", key[-1] * 64), key, f"제목 {key}",
                          "P-01", None, change)


A, B, C = doc("DOC-00a"), doc("DOC-00b", change="CHG-2508"), doc("DOC-00c", change=None)
PAGES = {
    A.ref: [SimpleNamespace(page=1, text="1. 목적\n\nCHG-2507 변경 승인 기록 원문\n"),
            SimpleNamespace(page=2, text="2. 결과\n\n함량 99.1% 적합\n")],
    B.ref: [SimpleNamespace(page=1, text="CHG-2508 변경 승인\n")],
    C.ref: [SimpleNamespace(page=1, text="공통 변경 절차\n")],
}
CHUNKS = (
    CorpusChunk(A, 0, 1, 1, None, PAGES[A.ref][0].text, "CHG-2507 변경 승인 기록"),
    CorpusChunk(A, 1, 2, 2, None, PAGES[A.ref][1].text, "결과 함량 적합"),
    CorpusChunk(B, 0, 1, 1, None, PAGES[B.ref][0].text, "CHG-2508 변경 승인"),
    CorpusChunk(C, 0, 1, 1, None, PAGES[C.ref][0].text, "공통 변경 절차"),
)
CORPUS = Corpus("operational", "structure-v1-800", "tag", CHUNKS, np.eye(4, dtype=np.float32))


def encoder(query):
    v = np.array([.9, .2, .5, .4], dtype=np.float32)
    return v / np.linalg.norm(v)


def page_source(ref):
    return PAGES[ref]


ALL = {A.ref.document_id, B.ref.document_id, C.ref.document_id}


def test_snippet_is_verbatim_page_text_and_page_is_where_it_appears():
    page, snippet = locate_page_snippet(CHUNKS[0], PAGES[A.ref])
    assert page == 1 and snippet == "1. 목적\n\nCHG-2507 변경 승인 기록 원문" and snippet in PAGES[A.ref][0].text


def test_multi_page_chunk_reports_first_page_with_visible_text():
    pages = [SimpleNamespace(page=3, text="   \n"), SimpleNamespace(page=4, text="표 행 원문\n")]
    chunk = CorpusChunk(A, 5, 3, 4, None, "   \n표 행 원문\n", "표 행 원문")
    assert locate_page_snippet(chunk, pages) == (4, "표 행 원문")


def test_missing_page_or_changed_text_is_an_error_not_a_guess():
    with pytest.raises(HitInconsistency, match="page range"):
        locate_page_snippet(CHUNKS[1], PAGES[A.ref][:1])
    with pytest.raises(HitInconsistency, match="not found"):
        locate_page_snippet(replace(CHUNKS[0], text="다른 원문"), PAGES[A.ref])


def test_ranking_refuses_to_run_without_an_acl_decision():
    with pytest.raises(HitInconsistency, match="ACL"):
        AclRetriever(CORPUS, encoder).rank_chunks("변경 승인", "hybrid_doc", UNRESTRICTED, 50)


def test_hits_follow_contract_fields_scope_and_acl():
    r = AclRetriever(CORPUS, encoder)
    hits = search_hits(r, "CHG-2507 변경 승인", Scope(change_number="CHG-2507"), ALL, 5, page_source)
    keys = [h.document for h in hits]
    assert B.ref not in keys  # outside the contract scope (CHG-2508)
    assert keys[0] == A.ref and [h.rank for h in hits] == list(range(1, len(hits) + 1))
    assert len(set(keys)) == len(keys)
    assert set(vars(hits[0])) == {"document", "title", "snippet", "page", "relevance_score", "rank"}
    only_c = search_hits(r, "CHG-2507 변경 승인", UNRESTRICTED, {C.ref.document_id}, 5, page_source)
    assert [h.document for h in only_c] == [C.ref]  # ACL applied before ranking: nothing else appears
    assert r.acl_mask is None  # the shared retriever is never mutated by a request


def test_top_k_is_enforced():
    r = AclRetriever(CORPUS, encoder)
    assert len(search_hits(r, "변경", UNRESTRICTED, ALL, 1, page_source)) == 1
    for bad in (0, 6):
        with pytest.raises(ValueError):
            search_hits(r, "변경", UNRESTRICTED, ALL, bad, page_source)


@pytest.mark.parametrize("tamper", [
    lambda h: replace(h, rank=2),
    lambda h: replace(h, document=replace(h.document, sha256="f" * 64)),
    lambda h: replace(h, document=replace(h.document, version="v9.9")),
    lambda h: replace(h, snippet="생성된 요약 문장"),
    lambda h: replace(h, page=2),
    lambda h: replace(h, title="다른 제목"),
])
def test_validation_rejects_inconsistent_hits(tamper):
    hits = search_hits(AclRetriever(CORPUS, encoder), "CHG-2507 변경 승인", UNRESTRICTED, ALL, 1, page_source)
    with pytest.raises(HitInconsistency):
        validate_hits([tamper(hits[0])], CORPUS, ALL, UNRESTRICTED, 1, page_source)


def test_validation_rejects_hits_outside_acl_or_scope():
    hits = search_hits(AclRetriever(CORPUS, encoder), "CHG-2508 변경", UNRESTRICTED, ALL, 5, page_source)
    with pytest.raises(HitInconsistency, match="ACL or contract scope"):
        validate_hits(hits, CORPUS, {A.ref.document_id}, UNRESTRICTED, 5, page_source)
    with pytest.raises(HitInconsistency, match="ACL or contract scope"):
        validate_hits(hits, CORPUS, ALL, Scope(change_number="CHG-2507"), 5, page_source)
