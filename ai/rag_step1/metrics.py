"""Document-level binary relevance metrics; duplicates occupy one document rank."""

from dataclasses import dataclass
from math import log2
from collections.abc import Iterable, Mapping


@dataclass(frozen=True)
class Scores:
    recall: float
    mrr: float
    ndcg: float


def document_ranking(hits: Iterable[str], k: int = 5) -> list[str]:
    if k < 1:
        raise ValueError("k must be positive")
    return list(dict.fromkeys(hits))[:k]


def score_query(relevant: Iterable[str], hits: Iterable[str], k: int = 5) -> Scores | None:
    ranked = document_ranking(hits, k)
    truth = set(relevant)
    if not truth:
        return None  # no-answer queries have no defined recall / ideal DCG
    ranks = [i for i, doc in enumerate(ranked, 1) if doc in truth]
    ideal = sum(1 / log2(i + 1) for i in range(1, min(k, len(truth)) + 1))
    return Scores(len(ranks) / len(truth), 1 / ranks[0] if ranks else 0.0,
                  sum(1 / log2(i + 1) for i in ranks) / ideal)


def evaluate_dev(queries, predictions: Mapping[str, list[str]], k: int = 5) -> dict:
    queries = list(queries)
    if any(q.split != "dev" for q in queries):
        raise ValueError("STEP 1 does not evaluate holdout")
    ids = [q.query_id for q in queries]
    if len(ids) != len(set(ids)) or set(predictions) != set(ids):
        raise ValueError("Exactly one prediction list per dev query is required (empty list is valid)")
    scores, no_answer = [], []
    for q in queries:
        score = score_query(q.relevant_documents, predictions[q.query_id], k)
        if score is None:
            no_answer.append(not document_ranking(predictions[q.query_id], k))
        else:
            scores.append(score)
    return {
        "split": "dev", "k": k, "queries": len(queries), "answerable_queries": len(scores),
        "no_answer_queries": len(no_answer), "no_answer_empty_results": sum(no_answer),
        "no_answer_returned_results": len(no_answer) - sum(no_answer),
        "no_answer_empty_rate": sum(no_answer) / len(no_answer) if no_answer else None,
        **{f"{name}@{k}": sum(getattr(s, field) for s in scores) / len(scores) if scores else None
           for name, field in (("Recall", "recall"), ("MRR", "mrr"), ("nDCG", "ndcg"))},
    }
