"""rag_cpu_compat helpers: no model, no DB."""

import json

import numpy as np
import pytest

from rag_cpu_compat.__main__ import (STORED_ENVIRONMENT_FIELDS, STORED_TAG, _pct, _same_top5, _stats, compare,
                                     main)
from rag_step1.embedding import EmbeddingSpec

# embedding_spec recorded by the STEP 1 structure indexing run (storage/rag/structure-first.json)
RECORDED_SPEC = {"revision": "5617a9f61b028005a4858fdac845db406aefb181", "device": "cuda", "batch_size": 8,
                 "max_tokens": 8192, "normalize": True, "dtype": "float32", "model_id": "BAAI/bge-m3",
                 "dimension": 1024, "sentence_transformers_version": "5.7.0", "transformers_version": "5.22.1",
                 "torch_version": "2.11.0+cu128"}


def test_stored_tag_is_reproduced_from_the_recorded_step1_spec():
    assert EmbeddingSpec(**RECORDED_SPEC).model_tag == STORED_TAG


def test_only_device_and_torch_build_make_the_cpu_tag_differ():
    cpu = EmbeddingSpec(**(RECORDED_SPEC | {"device": "cpu", "torch_version": "2.11.0+cpu"}))
    assert cpu.model_tag != STORED_TAG
    assert EmbeddingSpec(**(RECORDED_SPEC | {"device": "cpu", "torch_version": "2.11.0+cpu"}
                            | STORED_ENVIRONMENT_FIELDS)).model_tag == STORED_TAG


def test_nearest_rank_percentiles():
    values = list(range(1, 101))
    assert (_pct(values, 50), _pct(values, 95), _pct(values, 1)) == (50, 95, 1)
    s = _stats([0.5, 1.0, 1.0])
    assert s["min"] == 0.5 and s["max"] == 1.0 and s["n"] == 3


def _cond(returned_by_query, mode="hybrid_doc", depth=50, scope="on", recall=1.0):
    return {"mode": mode, "depth": depth, "scope": scope,
            "metrics": {"Recall@5": recall, "MRR@5": recall, "nDCG@5": recall},
            "queries": [{"query_id": q, "returned": r} for q, r in returned_by_query]}


def test_same_top5_counts_identical_lists_and_requires_aligned_queries():
    a = _cond([("G1", ["D1", "D2"]), ("G2", ["D3"])])
    b = _cond([("G1", ["D1", "D2"]), ("G2", ["D4"])])
    assert _same_top5(a, b) == "1/2"
    with pytest.raises(ValueError):
        _same_top5(a, _cond([("G2", ["D3"]), ("G1", ["D1", "D2"])]))


def test_compare_reports_query_cosine_metrics_and_headline(tmp_path):
    for side, vec, returned in (("cpu", [[1.0, 0.0]], ["D1"]), ("gpu", [[1.0, 0.0]], ["D1"])):
        d = tmp_path / side
        d.mkdir()
        np.save(d / "query_vectors.npy", np.array(vec, dtype=np.float32))
        (d / "query_ids.json").write_text(json.dumps(["G1"]), encoding="utf-8")
        (d / "e2-structure.json").write_text(json.dumps({"conditions": [_cond([("G1", returned)])]}),
                                             encoding="utf-8")
    out = tmp_path / "compare.json"
    main(["compare", "--cpu", str(tmp_path / "cpu"), "--gpu", str(tmp_path / "gpu"), "--out", str(out)])
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["query_vector_cosine_cpu_vs_gpu"]["min"] == pytest.approx(1.0)
    assert result["headline e2-structure.json"]["identical_top5_queries"] == "1/1"


def test_compare_refuses_different_query_sets(tmp_path):
    for side, ids in (("cpu", ["G1"]), ("gpu", ["G2"])):
        (tmp_path / side).mkdir()
        (tmp_path / side / "query_ids.json").write_text(json.dumps(ids), encoding="utf-8")
    with pytest.raises(ValueError):
        main(["compare", "--cpu", str(tmp_path / "cpu"), "--gpu", str(tmp_path / "gpu"),
              "--out", str(tmp_path / "x.json")])
    assert compare  # imported for the public surface
