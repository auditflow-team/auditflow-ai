"""Chunk-level rankers: Okapi BM25, dense inner product, and Reciprocal Rank Fusion.

Every ranker returns ``[(chunk_position, score), ...]`` best first, ties broken by position so
results are deterministic. ``allowed`` is a boolean mask applied *before* ranking (scope filter).
"""

from collections import Counter
from math import log

import numpy as np

BM25_K1 = 1.2
BM25_B = 0.75
RRF_K = 60


def _top(scores: np.ndarray, allowed: np.ndarray, n: int, require_positive: bool) -> list[tuple[int, float]]:
    if n < 1:
        raise ValueError("depth must be positive")
    keep = allowed & (scores > 0) if require_positive else allowed.copy()
    positions = np.flatnonzero(keep)
    order = np.lexsort((positions, -scores[positions]))[:n]  # score desc, then position asc
    return [(int(positions[i]), float(scores[positions[i]])) for i in order]


class Bm25Index:
    def __init__(self, documents: list[list[str]], k1: float = BM25_K1, b: float = BM25_B):
        if not documents:
            raise ValueError("Empty BM25 corpus")
        self.k1, self.b = k1, b
        self.size = len(documents)
        self.lengths = np.array([len(d) for d in documents], dtype=np.float64)
        self.average_length = float(self.lengths.mean()) or 1.0
        self.postings: dict[str, list[tuple[int, int]]] = {}
        for position, tokens in enumerate(documents):
            for term, count in Counter(tokens).items():
                self.postings.setdefault(term, []).append((position, count))
        # Non-negative (Lucene) idf: log(1 + (N - df + 0.5) / (df + 0.5)).
        self.idf = {t: log(1 + (self.size - len(p) + .5) / (len(p) + .5)) for t, p in self.postings.items()}

    def scores(self, query_tokens: list[str]) -> np.ndarray:
        scores = np.zeros(self.size)
        norm = self.k1 * (1 - self.b + self.b * self.lengths / self.average_length)
        for term in set(query_tokens):  # each distinct query term counts once
            for position, tf in self.postings.get(term, ()):
                scores[position] += self.idf[term] * tf * (self.k1 + 1) / (tf + norm[position])
        return scores

    def search(self, query_tokens: list[str], n: int, allowed: np.ndarray) -> list[tuple[int, float]]:
        return _top(self.scores(query_tokens), allowed, n, require_positive=True)


def dense_search(vectors: np.ndarray, query_vector: np.ndarray, n: int, allowed: np.ndarray) -> list[tuple[int, float]]:
    query = np.asarray(query_vector, dtype=np.float32).reshape(-1)
    if query.shape != (vectors.shape[1],) or not np.isfinite(query).all():
        raise ValueError("Query vector must be a finite vector of the corpus dimension")
    return _top(vectors @ query, allowed, n, require_positive=False)  # both sides L2-normalized: cosine


def rrf(rankings: list[list[tuple[int, float]]], k: int = RRF_K) -> list[tuple[int, float]]:
    fused: dict[int, float] = {}
    for ranking in rankings:
        for rank, (position, _) in enumerate(ranking, 1):
            fused[position] = fused.get(position, 0.0) + 1 / (k + rank)
    return sorted(fused.items(), key=lambda item: (-item[1], item[0]))
