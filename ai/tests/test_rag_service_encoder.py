"""rag_service.encoder: CPU BGE-M3 query encoder wrapper (model replaced by a test double; no torch)."""

from dataclasses import asdict

import numpy as np
import pytest

from rag_step1.embedding import PINNED_REVISION, EmbeddingSpec
from rag_service.encoder import BgeM3QueryEncoder, EncoderError, checked_vectors

CPU_SPEC = EmbeddingSpec(revision=PINNED_REVISION, device="cpu", sentence_transformers_version="5.7.0",
                         transformers_version="5.22.1", torch_version="2.11.0+cpu")


def unit(seed: int, dim: int = 1024) -> np.ndarray:
    v = np.random.default_rng(seed).standard_normal(dim).astype(np.float32)
    return v / np.linalg.norm(v)


class Model:
    """Stands in for rag_step1.embedding.BgeM3 (same constructor shape, same encode contract)."""

    def __init__(self, revision, device, cache_folder=None, spec=None, output=None, error=None):
        self.args = (revision, device, cache_folder)
        self.spec = spec or EmbeddingSpec(**(asdict(CPU_SPEC) | {"revision": revision, "device": device}))
        self.output, self.error = output, error

    def encode(self, texts):
        if self.error:
            raise self.error
        return self.output if self.output is not None else np.stack([unit(len(t)) for t in texts])


def encoder(**model_kw):
    made = []

    def factory(revision, device, cache_folder=None):
        made.append(Model(revision, device, cache_folder, **model_kw))
        return made[-1]
    return BgeM3QueryEncoder(model_factory=factory, cache_folder="hf_cache"), made


def test_default_is_the_pinned_revision_on_cpu():
    enc, made = encoder()
    assert made[0].args == (PINNED_REVISION, "cpu", "hf_cache")
    assert enc.spec.revision == PINNED_REVISION and enc.spec.device == "cpu"


@pytest.mark.parametrize("revision", ["main", "5617a9f", "", None, "G" * 40])
def test_moving_or_short_revisions_are_rejected(revision):
    with pytest.raises(ValueError):
        BgeM3QueryEncoder(revision, model_factory=lambda *a, **k: pytest.fail("model must not load"))


def test_query_vector_is_checked_and_returned():
    enc, _ = encoder()
    v = enc.encode_query("밸리데이션 보고서")
    assert v.shape == (1024,) and np.isclose(np.linalg.norm(v), 1.0)


def test_model_load_failure_is_an_encoder_error():
    def boom(*a, **k):
        raise OSError("model files missing")
    with pytest.raises(EncoderError, match="could not be loaded"):
        BgeM3QueryEncoder(model_factory=boom)


def test_a_model_that_did_not_load_on_cpu_or_at_the_requested_revision_is_refused():
    with pytest.raises(EncoderError, match="expected cpu"):
        encoder(spec=EmbeddingSpec(revision=PINNED_REVISION, device="cuda"))
    with pytest.raises(EncoderError, match="expected cpu"):
        encoder(spec=EmbeddingSpec(revision="a" * 40, device="cpu"))
    with pytest.raises(EncoderError, match="no EmbeddingSpec"):
        BgeM3QueryEncoder(model_factory=lambda *a, **k: type("M", (), {"spec": None})())


def test_encode_failure_is_an_encoder_error_not_a_guess():
    enc, _ = encoder(error=RuntimeError("oom"))
    with pytest.raises(EncoderError, match="encode failed"):
        enc.encode_query("q")


@pytest.mark.parametrize("output", [np.zeros((1, 1024)), np.full((1, 1024), np.nan), np.ones((1, 512)),
                                    np.ones((1, 1024)), np.ones((2, 1024)) / 32])
def test_bad_model_output_is_an_encoder_error(output):
    enc, _ = encoder(output=output)
    with pytest.raises(EncoderError):
        enc.encode_query("q")


@pytest.mark.parametrize("texts", [[], [""], ["  "], [None]])
def test_blank_input_is_a_value_error(texts):
    enc, _ = encoder()
    with pytest.raises(ValueError):
        enc.encode_texts(texts)


def test_checked_vectors_accepts_normalized_rows_only():
    rows = np.stack([unit(1), unit(2)])
    assert checked_vectors(rows, 2).shape == (2, 1024)
    with pytest.raises(EncoderError):
        checked_vectors(rows * 2, 2)
