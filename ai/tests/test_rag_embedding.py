import inspect
from pathlib import Path

import numpy as np
import pytest

from rag_step1.__main__ import build_parser
from rag_step1.embedding import PINNED_REVISION, BgeM3, EmbeddingSpec, validate_vectors

INDEX_ARGS = ["index", "--experiment", "structure", "--url-env", "X", "--report", "r.json"]


def test_default_revision_is_pinned_commit_recorded_in_readme():
    readme = (Path(__file__).resolve().parents[1] / "rag_step1" / "README.md").read_text(encoding="utf-8")
    assert f"실행 리비전: `{PINNED_REVISION}`" in readme
    assert EmbeddingSpec(PINNED_REVISION).revision == PINNED_REVISION  # immutable 40-hex SHA
    assert build_parser().parse_args(INDEX_ARGS).revision == PINNED_REVISION
    assert inspect.signature(BgeM3).parameters["revision"].default == PINNED_REVISION


def test_explicit_revision_is_passed_through_unchanged():
    for revision in ("b" * 40, "main"):  # SHA used as-is; branch/tag still resolved to a SHA by BgeM3
        assert build_parser().parse_args([*INDEX_ARGS, "--revision", revision]).revision == revision


@pytest.mark.parametrize("vectors,count", [
    ([[1] * 1023], 1), ([[1] * 1025], 1), ([[1] * 1024], 2),
    ([[float("nan")] * 1024], 1), ([[float("inf")] * 1024], 1),
    ([[1e100] * 1024], 1), ([[0] * 1024], 1),
])
def test_bad_output_rejected(vectors, count):
    with pytest.raises(ValueError):
        validate_vectors(vectors, count)


def test_valid_output_and_config_identity():
    assert validate_vectors([[1 / 32] * 1024], 1).dtype == np.float32
    a = EmbeddingSpec("a" * 40)
    b = EmbeddingSpec("b" * 40)
    c = EmbeddingSpec("a" * 40, max_tokens=4096)
    assert len({a.model_tag, b.model_tag, c.model_tag}) == 3
    assert len(a.model_tag) <= 128
    with pytest.raises(ValueError):
        EmbeddingSpec("main")


def test_long_or_empty_text_is_not_silently_truncated():
    class Model:
        def tokenizer(self, texts, **kwargs):
            return {"input_ids": [[1] * 10 for _ in texts]}

        def encode(self, *args, **kwargs):
            raise AssertionError("Inference must not run for invalid input")

    embedder = BgeM3.__new__(BgeM3)
    embedder.spec = EmbeddingSpec("a" * 40, max_tokens=5)
    embedder.model = Model()
    with pytest.raises(ValueError, match="silent truncation"):
        embedder.encode(["long input"])
    with pytest.raises(ValueError, match="Empty"):
        embedder.encode([" "])
