"""Gold is used only here / by evaluation, never during indexing."""

from math import log2
from pathlib import Path

from openpyxl import Workbook
import pytest

from rag_step1.gold import GoldQuery, load_dev_gold
from rag_step1.metrics import document_ranking, evaluate_dev, score_query


def test_known_document_metrics():
    scores = score_query(["a", "b", "c"], ["x", "b", "y", "a", "z", "c"])
    assert scores.recall == pytest.approx(2 / 3)
    assert scores.mrr == .5
    assert scores.ndcg == pytest.approx((1 / log2(3) + 1 / log2(5)) /
                                       (1 + 1 / log2(3) + 1 / log2(4)))


@pytest.mark.parametrize("hits,expected", [([], 0), (["x"] * 10, 0), (["a"], 1)])
def test_empty_missed_and_perfect(hits, expected):
    scores = score_query(["a"], hits)
    assert (scores.recall, scores.mrr, scores.ndcg) == (expected,) * 3


def test_duplicate_chunks_do_not_occupy_document_ranks():
    assert document_ranking(["a"] * 20 + ["b", "c", "d", "e", "f"]) == ["a", "b", "c", "d", "e"]
    assert score_query(["b"], ["a", "a", "b"]).mrr == .5
    # Recall denominator is all relevant docs, not min(k, relevant docs).
    assert score_query(list("abcdef"), list("abcde")).recall == pytest.approx(5 / 6)


def test_no_answer_is_separate_from_macro_metrics():
    queries = [GoldQuery("a", "query", frozenset({"d"})), GoldQuery("b", "none", frozenset()),
               GoldQuery("c", "none", frozenset())]
    result = evaluate_dev(queries, {"a": ["d"], "b": [], "c": ["wrong"]})
    assert result["Recall@5"] == result["MRR@5"] == result["nDCG@5"] == 1
    assert result["answerable_queries"] == 1
    assert result["no_answer_queries"] == 2
    assert result["no_answer_empty_rate"] == .5
    assert score_query([], []) is None


def test_no_answer_only_has_no_fabricated_metric():
    result = evaluate_dev([GoldQuery("a", "none", frozenset())], {"a": []})
    assert result["Recall@5"] is None and result["no_answer_empty_rate"] == 1


@pytest.mark.parametrize("predictions", [{}, {"unknown": []}, {"a": [], "unknown": []}])
def test_missing_and_unknown_predictions_are_rejected(predictions):
    with pytest.raises(ValueError):
        evaluate_dev([GoldQuery("a", "q", frozenset({"d"}))], predictions)


def test_holdout_and_invalid_k_are_rejected():
    with pytest.raises(ValueError, match="holdout"):
        evaluate_dev([GoldQuery("h", "secret", frozenset({"d"}), "holdout")], {"h": []})
    with pytest.raises(ValueError):
        score_query(["a"], ["a"], 0)


def test_real_gold_dev_only():
    path = next((Path(__file__).resolve().parents[2] / "backend/dummy_data").glob("*.xlsx"))
    gold = load_dev_gold(path)
    assert gold.split_counts == {"dev": 30, "holdout": 18}
    assert len(gold.queries) == 30 and all(q.split == "dev" for q in gold.queries)


def make_gold(path, rows):
    book = Workbook()
    sheet = book.active
    sheet.title = "Gold Set"
    sheet.append(["query_id", "query", "relevant_doc_ids", "split"])
    for row in rows:
        sheet.append(row)
    book.save(path)
    return path


def test_holdout_labels_are_not_parsed_and_no_answer_is_loaded(tmp_path):
    path = make_gold(tmp_path / "gold.xlsx", [("d1", "question", "DOC-001 | DOC-002", "dev"),
                                             ("d2", "no answer", None, "dev"),
                                             ("h1", "DO NOT RETURN", "not a document label", "holdout")])
    gold = load_dev_gold(path, {"dev": 2, "holdout": 1})
    assert gold.queries[0].relevant_documents == {"DOC-001", "DOC-002"}
    assert not gold.queries[1].relevant_documents
    assert "DO NOT RETURN" not in repr(gold)


@pytest.mark.parametrize("rows", [
    [("d1", "q", "not-a-doc", "dev")],
    [("d1", "q", "DOC-001", "unknown")],
    [("d1", "q", "DOC-001", "dev"), ("d1", "q", "DOC-001", "dev")],
])
def test_bad_gold_fails_closed(tmp_path, rows):
    with pytest.raises(ValueError):
        load_dev_gold(make_gold(tmp_path / "bad.xlsx", rows), {"dev": len(rows)})
