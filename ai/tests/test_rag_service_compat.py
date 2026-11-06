"""rag_service.compat: stored-corpus / query-encoder compatibility check (fake encoder, in-memory corpus; no DB)."""

from dataclasses import asdict, fields
from types import SimpleNamespace
import uuid

import numpy as np
import pytest

from rag_step1.embedding import EmbeddingSpec
from rag_step2.corpus import Corpus, CorpusChunk, CorpusDocument, DocRef
from rag_service.compat import (COMPARED_FIELDS, COSINE_THRESHOLD_CANDIDATE, ENV_CHUNKER_VERSION, ENV_MODEL_TAG,
                                IGNORED_FIELDS, KNOWN_CORPORA, STEP1_INDEXING_SPEC, STEP1_MODEL_TAG, CorpusConfig,
                                EncoderIncompatible, check_compatibility, probe_positions)
from rag_service.fake_encoder import FakeQueryEncoder

STORED_TAG = "BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181:a294c9f1611c0820"  # both experiment DBs
CHUNKER = "structure-v1-800"
# The CPU encoder of PR #73: same model fields, different device and torch build
CPU_SPEC = EmbeddingSpec(**(asdict(STEP1_INDEXING_SPEC) | {"device": "cpu", "torch_version": "2.11.0+cpu"}))


def unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=np.float32)
    return v / np.linalg.norm(v)


def make_corpus(n=20, tag=STORED_TAG, chunker=CHUNKER, dim=1024):
    rng = np.random.default_rng(7)
    vectors = (np.stack([unit(rng.standard_normal(dim)) for _ in range(n)]) if n
               else np.empty((0, dim), dtype=np.float32))
    chunks = []
    for i in range(n):
        doc = CorpusDocument(DocRef(uuid.uuid5(uuid.NAMESPACE_URL, f"d{i}"), "v1.0", "a" * 64), f"DOC-{i:03d}",
                             f"t{i}", None, None, None)
        chunks.append(CorpusChunk(doc, 0, 1, 1, None, f"text {i}", f"index text {i}"))
    return Corpus("structure", chunker, tag, tuple(chunks), vectors)


def stored_lookup(corpus, noise=0.0, seed=1):
    """Encoder output = stored vector (optionally rotated by ``noise``), keyed by index_text."""
    rng = np.random.default_rng(seed)
    table = {}
    for c, v in zip(corpus.chunks, corpus.vectors):
        table[c.index_text] = unit(v + noise * rng.standard_normal(v.shape)) if noise else v
    return table


CONFIG = CorpusConfig(STORED_TAG, CHUNKER)


# ---------- model_tag regression ----------

def test_stored_tag_is_still_reproduced_by_the_unchanged_model_tag_rule():
    assert STEP1_INDEXING_SPEC.model_tag == STORED_TAG == STEP1_MODEL_TAG
    assert set(KNOWN_CORPORA) == {STORED_TAG}


def test_cpu_encoder_tag_differs_only_because_of_environment_fields():
    assert CPU_SPEC.model_tag != STORED_TAG
    assert EmbeddingSpec(**(asdict(CPU_SPEC) | {"device": "cuda", "torch_version": "2.11.0+cu128"})).model_tag == STORED_TAG


def test_every_embedding_spec_field_is_classified_exactly_once():
    assert set(COMPARED_FIELDS) | set(IGNORED_FIELDS) == {f.name for f in fields(EmbeddingSpec)}
    assert not set(COMPARED_FIELDS) & set(IGNORED_FIELDS)
    assert COMPARED_FIELDS == ("model_id", "revision", "dimension", "normalize", "dtype", "max_tokens")


# ---------- compatible ----------

def test_cpu_encoder_with_matching_vectors_is_compatible_and_device_and_torch_build_do_not_fail_it():
    corpus = make_corpus()
    report = check_compatibility(CONFIG, FakeQueryEncoder(CPU_SPEC, stored_lookup(corpus, noise=1e-5)), corpus)
    assert report.model_tag == STORED_TAG and report.running_model_tag == CPU_SPEC.model_tag
    assert set(report.ignored_differences) == {"device", "torch_version"}
    assert report.min_cosine >= COSINE_THRESHOLD_CANDIDATE and report.threshold == 0.9999
    assert len(report.probe_chunks) == 8 and report.probe_chunks[0] == ("DOC-000", 0)


def test_other_library_builds_and_batch_size_alone_do_not_fail_the_check():
    spec = EmbeddingSpec(**(asdict(CPU_SPEC) | {"batch_size": 32, "transformers_version": "5.30.0",
                                                 "sentence_transformers_version": "5.9.0"}))
    corpus = make_corpus()
    check_compatibility(CONFIG, FakeQueryEncoder(spec, stored_lookup(corpus)), corpus)


def test_probe_reembeds_stored_index_text_and_uses_the_query_path():
    corpus = make_corpus()
    enc = FakeQueryEncoder(CPU_SPEC, stored_lookup(corpus))
    check_compatibility(CONFIG, enc, corpus, probe_size=3)
    batch, query = enc.calls
    assert batch == ["index text 0", "index text 10", "index text 19"] and query == ["index text 0"]


# ---------- model mismatch ----------

def test_revision_mismatch_fails():
    spec = EmbeddingSpec(**(asdict(CPU_SPEC) | {"revision": "0" * 40}))
    corpus = make_corpus()
    with pytest.raises(EncoderIncompatible) as e:
        check_compatibility(CONFIG, FakeQueryEncoder(spec, stored_lookup(corpus)), corpus)
    assert e.value.reason == "MODEL_MISMATCH" and "revision" in str(e.value)


@pytest.mark.parametrize("field,value", [("model_id", "BAAI/bge-m3-other"), ("dimension", 768), ("normalize", False),
                                         ("dtype", "float16"), ("max_tokens", 512), ("revision", "1" * 40)])
def test_each_compared_field_mismatch_fails_closed(field, value):
    # EmbeddingSpec itself refuses most of these values, so the running spec is a plain object here
    spec = SimpleNamespace(**(asdict(CPU_SPEC) | {field: value}))
    corpus = make_corpus()
    with pytest.raises(EncoderIncompatible) as e:
        check_compatibility(CONFIG, FakeQueryEncoder(spec, stored_lookup(corpus)), corpus)
    assert e.value.reason == "MODEL_MISMATCH" and field in str(e.value)


def test_spec_missing_a_compared_field_fails():
    spec = SimpleNamespace(**{k: v for k, v in asdict(CPU_SPEC).items() if k != "max_tokens"})
    corpus = make_corpus()
    with pytest.raises(EncoderIncompatible) as e:
        check_compatibility(CONFIG, FakeQueryEncoder(spec, stored_lookup(corpus)), corpus)
    assert e.value.reason == "MODEL_MISMATCH"


# ---------- probe ----------

def test_cosine_below_threshold_fails_closed():
    corpus = make_corpus()
    with pytest.raises(EncoderIncompatible) as e:
        check_compatibility(CONFIG, FakeQueryEncoder(CPU_SPEC, stored_lookup(corpus, noise=0.02)), corpus)
    assert e.value.reason == "PROBE_FAILED" and "< 0.9999" in str(e.value)


def test_one_bad_chunk_in_the_sample_is_enough_to_fail():
    corpus = make_corpus()
    table = stored_lookup(corpus)
    table["index text 19"] = unit(np.ones(1024))  # last probe chunk is unrelated
    with pytest.raises(EncoderIncompatible) as e:
        check_compatibility(CONFIG, FakeQueryEncoder(CPU_SPEC, table), corpus)
    assert e.value.reason == "PROBE_FAILED" and "DOC-019#0" in str(e.value)


def test_query_path_that_disagrees_with_the_batch_path_fails():
    corpus = make_corpus()
    table = stored_lookup(corpus)

    class SplitBrain(FakeQueryEncoder):
        def encode_query(self, text):
            return unit(np.ones(1024))
    with pytest.raises(EncoderIncompatible) as e:
        check_compatibility(CONFIG, SplitBrain(CPU_SPEC, table), corpus)
    assert e.value.reason == "PROBE_FAILED" and "encode_query" in str(e.value)


def test_a_stricter_threshold_is_respected_and_invalid_thresholds_are_rejected():
    corpus = make_corpus()
    enc = FakeQueryEncoder(CPU_SPEC, stored_lookup(corpus, noise=1e-3))
    report = check_compatibility(CONFIG, enc, corpus, threshold=0.99)
    with pytest.raises(EncoderIncompatible):
        check_compatibility(CONFIG, enc, corpus, threshold=min(1.0, report.min_cosine + 1e-6))
    for bad in (0, -1, 1.5):
        with pytest.raises(ValueError):
            check_compatibility(CONFIG, enc, corpus, threshold=bad)


# ---------- encoder errors ----------

@pytest.mark.parametrize("error", [RuntimeError("oom"), OSError("weights missing"), ValueError("too long")])
def test_encoder_exception_fails_closed(error):
    corpus = make_corpus()
    with pytest.raises(EncoderIncompatible) as e:
        check_compatibility(CONFIG, FakeQueryEncoder(CPU_SPEC, {}, error=error), corpus)
    assert e.value.reason == "ENCODER_ERROR"


@pytest.mark.parametrize("bad", [np.zeros(1024), np.full(1024, np.nan), np.ones(512) / np.sqrt(512), np.ones(1024)])
def test_invalid_encoder_output_fails_closed(bad):
    corpus = make_corpus()
    with pytest.raises(EncoderIncompatible) as e:
        check_compatibility(CONFIG, FakeQueryEncoder(CPU_SPEC, lambda t: bad), corpus)
    assert e.value.reason == "ENCODER_ERROR"


def test_encoder_without_a_spec_fails_closed():
    corpus = make_corpus()
    enc = FakeQueryEncoder(CPU_SPEC, stored_lookup(corpus))
    enc.spec = None
    with pytest.raises(EncoderIncompatible) as e:
        check_compatibility(CONFIG, enc, corpus)
    assert e.value.reason == "ENCODER_ERROR"


# ---------- settings and corpus ----------

@pytest.mark.parametrize("env", [{}, {ENV_MODEL_TAG: STORED_TAG}, {ENV_CHUNKER_VERSION: CHUNKER},
                                 {ENV_MODEL_TAG: "  ", ENV_CHUNKER_VERSION: CHUNKER}])
def test_missing_settings_fail_closed(env):
    with pytest.raises(EncoderIncompatible) as e:
        CorpusConfig.from_env(env)
    assert e.value.reason == "CONFIG_MISSING"


def test_settings_from_env():
    config = CorpusConfig.from_env({ENV_MODEL_TAG: f" {STORED_TAG} ", ENV_CHUNKER_VERSION: CHUNKER})
    assert config == CONFIG and config.stored_spec == STEP1_INDEXING_SPEC


def test_no_config_fails_closed():
    corpus = make_corpus()
    with pytest.raises(EncoderIncompatible) as e:
        check_compatibility(None, FakeQueryEncoder(CPU_SPEC, stored_lookup(corpus)), corpus)
    assert e.value.reason == "CONFIG_MISSING"


@pytest.mark.parametrize("tag,chunker", [(CPU_SPEC.model_tag, CHUNKER), ("BAAI/bge-m3@x:y", CHUNKER),
                                         (STORED_TAG, "structure-v2-800")])
def test_unknown_corpus_tag_or_chunker_is_refused(tag, chunker):
    with pytest.raises(EncoderIncompatible) as e:
        CorpusConfig(tag, chunker)
    assert e.value.reason == "UNKNOWN_CORPUS"


def test_the_running_cpu_tag_is_never_accepted_as_a_corpus_id():
    with pytest.raises(EncoderIncompatible):
        CorpusConfig(CPU_SPEC.model_tag, CHUNKER)


@pytest.mark.parametrize("corpus", [make_corpus(chunker="fixed-v1-500"), None, make_corpus(n=0),
                                    make_corpus(dim=768)])
def test_corpus_that_does_not_match_the_config_fails_closed(corpus):
    with pytest.raises(EncoderIncompatible) as e:
        check_compatibility(CONFIG, FakeQueryEncoder(CPU_SPEC, {}), corpus)
    assert e.value.reason == "CORPUS_MISMATCH"


def test_probe_positions_are_deterministic_and_spread():
    assert probe_positions(20, 8) == probe_positions(20, 8) == [0, 3, 5, 8, 11, 14, 16, 19]
    assert probe_positions(3, 8) == [0, 1, 2] and probe_positions(1, 8) == [0] and probe_positions(0, 8) == []
