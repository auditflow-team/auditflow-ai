import numpy as np
import pytest

from rag_step1.embedding import BgeM3, EmbeddingSpec, validate_vectors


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
