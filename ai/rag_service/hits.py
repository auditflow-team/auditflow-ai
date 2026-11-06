"""Document Top-k hits for the search API (contracts §5-A) and their consistency checks.

- Ranking: the STEP 2 provisional default ``hybrid_doc`` (BM25 + dense, document-level RRF k=60, N=50).
- ACL: an allowed-document mask is ANDed with the contract scope **before** ranking, so documents outside
  the ACL never influence the result or appear in it. ``AclRetriever`` subclasses the STEP 2 retriever
  without modifying it; a per-request shallow copy carries the mask (the BM25 index is shared, read-only).
- ``page`` / ``snippet``: the best chunk of each document is located inside the parser's page texts
  (contracts §5-F ``get_document_pages``). ``page`` is the first page where the chunk has non-blank text,
  ``snippet`` is a verbatim excerpt of that page's extracted text (no generation, no rewriting).
- Every response is validated (DocRef, page range, snippet ⊂ page text, ranks, scores, Top-k); any
  inconsistency raises ``HitInconsistency`` instead of returning a wrong hit.
"""

import copy
from dataclasses import dataclass

import numpy as np

from rag_step2.corpus import Corpus, DocRef
from rag_step2.retriever import MAX_TOP_K, Retriever
from rag_step2.scope import Scope

MODE, DEPTH = "hybrid_doc", 50
SNIPPET_CHARS = 200


class HitInconsistency(RuntimeError):
    """Stored chunks, parsed pages and DocRefs disagree; the API reports SEARCH_UNAVAILABLE."""


@dataclass(frozen=True)
class SearchHit:
    document: DocRef
    title: str
    snippet: str
    page: int
    relevance_score: float
    rank: int


class AclRetriever(Retriever):
    acl_mask: np.ndarray | None = None

    def allowed(self, scope: Scope) -> np.ndarray:
        mask = super().allowed(scope)
        if self.acl_mask is None:
            raise HitInconsistency("ACL mask missing: refusing to rank without an ACL decision")
        return mask & self.acl_mask

    def with_acl(self, allowed_document_ids) -> "AclRetriever":
        clone = copy.copy(self)
        allowed = set(allowed_document_ids)
        clone.acl_mask = np.array([c.document.ref.document_id in allowed for c in self.corpus.chunks], dtype=bool)
        return clone


def locate_page_snippet(chunk, pages) -> tuple[int, str]:
    """Return (page, verbatim snippet) for ``chunk`` using the parser's page texts."""
    by_page = {p.page: p for p in pages}
    span = [by_page.get(n) for n in range(chunk.page_start, chunk.page_end + 1)]
    if any(p is None for p in span):
        raise HitInconsistency(f"{chunk.document.doc_key}: parsed pages do not cover the chunk page range")
    joined = "".join(p.text for p in span)
    offset = joined.find(chunk.text)
    if offset < 0:
        raise HitInconsistency(f"{chunk.document.doc_key}#{chunk.chunk_index}: chunk text not found in parsed pages")
    start, end, cursor = offset, offset + len(chunk.text), 0
    for p in span:
        lo, hi = max(start, cursor), min(end, cursor + len(p.text))
        if lo < hi:
            segment = p.text[lo - cursor:hi - cursor].strip()
            if segment:
                return p.page, segment[:SNIPPET_CHARS].rstrip()
        cursor += len(p.text)
    raise HitInconsistency(f"{chunk.document.doc_key}#{chunk.chunk_index}: chunk has no visible text")


def search_hits(retriever: AclRetriever, query: str, scope: Scope, allowed_document_ids, top_k: int,
                page_source) -> list[SearchHit]:
    if not 1 <= top_k <= MAX_TOP_K:
        raise ValueError("top_k must be between 1 and 5")
    scoped = retriever.with_acl(allowed_document_ids)
    ranked = scoped.rank_chunks(query, MODE, scope, DEPTH)
    hits, seen = [], set()
    for position, score in ranked:  # hybrid_doc already yields one best chunk per document
        chunk = scoped.corpus.chunks[position]
        ref = chunk.document.ref
        if ref in seen:
            continue
        seen.add(ref)
        page, snippet = locate_page_snippet(chunk, page_source(ref))
        hits.append(SearchHit(ref, chunk.document.title, snippet, page, round(float(score), 6), len(hits) + 1))
        if len(hits) == top_k:
            break
    validate_hits(hits, scoped.corpus, allowed_document_ids, scope, top_k, page_source)
    return hits


def validate_hits(hits, corpus: Corpus, allowed_document_ids, scope: Scope, top_k: int, page_source) -> None:
    current = {c.document.ref.document_id: c.document for c in corpus.chunks}
    allowed = set(allowed_document_ids)
    if len(hits) > top_k:
        raise HitInconsistency("more hits than top_k")
    if [h.rank for h in hits] != list(range(1, len(hits) + 1)):
        raise HitInconsistency("ranks must be 1..n")
    if len({h.document for h in hits}) != len(hits):
        raise HitInconsistency("duplicate DocRef in hits")
    if any(a.relevance_score < b.relevance_score for a, b in zip(hits, hits[1:])):
        raise HitInconsistency("relevance_score must not increase with rank")
    for h in hits:
        doc = current.get(h.document.document_id)
        if doc is None or doc.ref != h.document or not h.document.version or len(h.document.sha256) != 64:
            raise HitInconsistency("hit DocRef does not match the current document (id, version, sha256)")
        if h.document.document_id not in allowed or not scope.allows(doc):
            raise HitInconsistency("hit outside ACL or contract scope")
        if h.title != doc.title or not h.snippet:
            raise HitInconsistency("title/snippet mismatch")
        page = next((p for p in page_source(h.document) if p.page == h.page), None)
        if page is None or h.snippet not in page.text:
            raise HitInconsistency("snippet is not a verbatim excerpt of the reported page")
