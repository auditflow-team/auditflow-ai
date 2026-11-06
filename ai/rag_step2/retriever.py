"""Offline baseline retriever: chunk ranking -> document-version grouping -> Top-k hits.

No ACL is applied here (search ACL format is TBD, contracts §5-A/§9). This module is for offline
Gold dev evaluation only and is not a search API. Hits carry candidate information only:
no eligibility, approval or recommendation fields (§5-A "금지").
"""

from collections.abc import Callable
from dataclasses import dataclass
import re

import numpy as np

from rag_step2.corpus import Corpus, DocRef
from rag_step2.ranking import RRF_K, Bm25Index, dense_search, rrf
from rag_step2.scope import Scope
from rag_step2.tokenizer import tokenize

# hybrid     : RRF over chunk rankings, then group by document (planned baseline).
# hybrid_doc : group each ranking by document first, then RRF over document rankings. Added after the
#              first dev run showed chunk-level fusion splitting one document's evidence across chunks.
MODES = ("bm25", "dense", "hybrid", "hybrid_doc")
MAX_TOP_K = 5  # contracts §5-A: 1-5, default 5
SNIPPET_CHARS = 200


@dataclass(frozen=True)
class Hit:
    document: DocRef
    doc_key: str
    title: str
    page: int
    snippet: str  # excerpt of the unmodified chunk text, never generated
    relevance_score: float  # display only; comparable within one response
    rank: int


class Retriever:
    def __init__(self, corpus: Corpus, encode_query: Callable[[str], np.ndarray],
                 bm25_texts: list[str] | None = None, vectors: np.ndarray | None = None):
        """``bm25_texts`` / ``vectors`` replace the search-side representation only (E4); default is
        the stored ``index_text`` and stored embeddings. Snippets always come from the source ``text``."""
        self.corpus = corpus
        self.encode_query = encode_query
        texts = [c.index_text for c in corpus.chunks] if bm25_texts is None else list(bm25_texts)
        if len(texts) != len(corpus.chunks):
            raise ValueError("bm25_texts must align with corpus chunks")
        self.vectors = corpus.vectors if vectors is None else vectors
        if self.vectors.shape != corpus.vectors.shape:
            raise ValueError("vectors must align with corpus chunks")
        self.bm25 = Bm25Index([tokenize(t) for t in texts])
        self._documents = [c.document for c in corpus.chunks]

    def allowed(self, scope: Scope) -> np.ndarray:
        return np.array([scope.allows(d) for d in self._documents], dtype=bool)

    def rank_chunks(self, query: str, mode: str, scope: Scope, depth: int) -> list[tuple[int, float]]:
        if mode not in MODES:
            raise ValueError(f"Unknown mode {mode!r}")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query_text must not be blank")
        allowed = self.allowed(scope)
        bm25 = self.bm25.search(tokenize(query), depth, allowed) if mode != "dense" else None
        dense = (dense_search(self.vectors, self.encode_query(query), depth, allowed)
                 if mode != "bm25" else None)
        if mode == "bm25":
            return bm25
        if mode == "dense":
            return dense
        if mode == "hybrid":
            return rrf([bm25, dense], k=RRF_K)
        return self._document_rrf([bm25, dense])

    def _document_rrf(self, rankings) -> list[tuple[int, float]]:
        """RRF over per-list document rankings; each document is represented by its best-ranked chunk."""
        fused: dict[DocRef, float] = {}
        best: dict[DocRef, tuple[int, int]] = {}  # ref -> (best rank in any list, chunk position)
        for ranking in rankings:
            seen = set()
            for position, _ in ranking:
                ref = self._documents[position].ref
                if ref in seen:
                    continue
                seen.add(ref)
                rank = len(seen)
                fused[ref] = fused.get(ref, 0.0) + 1 / (RRF_K + rank)
                if ref not in best or (rank, position) < best[ref]:
                    best[ref] = (rank, position)
        order = sorted(fused, key=lambda ref: (-fused[ref], best[ref]))
        return [(best[ref][1], fused[ref]) for ref in order]

    def search(self, query: str, mode: str, scope: Scope, top_k: int = MAX_TOP_K, depth: int = 50) -> list[Hit]:
        if not 1 <= top_k <= MAX_TOP_K:
            raise ValueError("top_k must be between 1 and 5")
        if depth < top_k:
            raise ValueError("depth must be at least top_k")
        hits, seen = [], set()
        for position, score in self.rank_chunks(query, mode, scope, depth):
            chunk = self.corpus.chunks[position]
            ref = chunk.document.ref
            if ref in seen:  # one hit per document version; best chunk represents it
                continue
            seen.add(ref)
            snippet = re.sub(r"\s+", " ", chunk.text).strip()[:SNIPPET_CHARS]
            hits.append(Hit(ref, chunk.document.doc_key, chunk.document.title, chunk.page_start,
                            snippet, round(score, 6), len(hits) + 1))
            if len(hits) == top_k:
                break
        return hits
